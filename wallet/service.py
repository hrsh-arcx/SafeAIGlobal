"""Wallet rules and atomic operations, independent of HTTP."""

import json
from uuid import uuid4

from .database import MAX_BALANCE_PAISE


class WalletError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def validate_body(body, fields):
    if not isinstance(body, dict):
        raise WalletError(400, "invalid_body", "The JSON body must be an object.")
    if set(body) != set(fields):
        raise WalletError(400, "invalid_fields", f"Provide exactly: {', '.join(fields)}.")


def validate_amount(amount):
    # bool is an int subclass, so an isinstance check would accept true/false.
    if type(amount) is not int or not 1 <= amount <= MAX_BALANCE_PAISE:
        raise WalletError(
            400, "invalid_amount",
            f"amount_paise must be an integer from 1 to {MAX_BALANCE_PAISE}.",
        )


def validate_account_id(account_id):
    if (not isinstance(account_id, str) or not 1 <= len(account_id) <= 128
            or any(ord(character) < 32 or 0xD800 <= ord(character) <= 0xDFFF for character in account_id)):
        raise WalletError(400, "invalid_account_id", "Account IDs must be nonempty strings of at most 128 characters.")


def get_account(connection, account_id):
    row = connection.execute("SELECT id, name, balance_paise FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if row is None:
        raise WalletError(404, "account_not_found", "Account not found.")
    return dict(row)


class Wallet:
    def __init__(self, database):
        self.database = database

    def create_account(self, body):
        validate_body(body, ("name",))
        name = body["name"]
        if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 80
                or any(ord(character) < 32 or ord(character) == 127 or 0xD800 <= ord(character) <= 0xDFFF for character in name)):
            raise WalletError(400, "invalid_name", "Use a name of 1 to 80 characters without control characters.")
        with self.database.transaction() as connection:
            account_id = str(uuid4())
            connection.execute("INSERT INTO accounts (id, name) VALUES (?, ?)", (account_id, name.strip()))
            return get_account(connection, account_id)

    def list_accounts(self):
        with self.database.connection() as connection:
            # The order column is a constant supplied by our database adapter.
            rows = connection.execute(
                f"SELECT id, name, balance_paise FROM accounts ORDER BY {self.database.account_order}"
            )
            return {"accounts": [dict(row) for row in rows]}

    def account(self, account_id):
        with self.database.connection() as connection:
            return get_account(connection, account_id)

    def mutate(self, scope, key, parameters, status, operation):
        if key is not None and (not isinstance(key, str) or not 1 <= len(key) <= 128
                                or any(not 33 <= ord(character) <= 126 for character in key)):
            raise WalletError(400, "invalid_idempotency_key", "Idempotency-Key must contain 1 to 128 visible ASCII characters without spaces.")
        request_json = json.dumps(parameters, sort_keys=True, separators=(",", ":"))
        with self.database.transaction() as connection:
            if key is not None:
                receipt = connection.execute(
                    "SELECT * FROM operation_receipts WHERE scope = ? AND idempotency_key = ?", (scope, key),
                ).fetchone()
                if receipt is not None:
                    if receipt["request_json"] != request_json:
                        raise WalletError(409, "idempotency_conflict", "This Idempotency-Key was already used with different parameters.")
                    return receipt["response_status"], json.loads(receipt["response_json"])
            response = operation(connection)
            if key is not None:
                connection.execute(
                    "INSERT INTO operation_receipts (scope, idempotency_key, request_json, response_status, response_json) VALUES (?, ?, ?, ?, ?)",
                    (scope, key, request_json, status, json.dumps(response, separators=(",", ":"))),
                )
            return status, response

    def deposit(self, account_id, body, key=None):
        validate_body(body, ("amount_paise",))
        amount = body["amount_paise"]
        validate_amount(amount)

        def apply(connection):
            get_account(connection, account_id)
            changed = connection.execute(
                "UPDATE accounts SET balance_paise = balance_paise + ? WHERE id = ? AND balance_paise <= ?",
                (amount, account_id, MAX_BALANCE_PAISE - amount),
            ).rowcount
            if changed != 1:
                raise WalletError(409, "balance_limit_exceeded", "This deposit would exceed the maximum account balance.")
            return get_account(connection, account_id)

        return self.mutate(f"deposit:{account_id}", key, body, 200, apply)

    def transfer(self, body, key=None):
        validate_body(body, ("from_account_id", "to_account_id", "amount_paise"))
        source, destination, amount = body["from_account_id"], body["to_account_id"], body["amount_paise"]
        validate_account_id(source)
        validate_account_id(destination)
        validate_amount(amount)
        if source == destination:
            raise WalletError(400, "self_transfer", "Choose two different accounts.")

        def apply(connection):
            get_account(connection, source)
            get_account(connection, destination)
            debited = connection.execute(
                "UPDATE accounts SET balance_paise = balance_paise - ? WHERE id = ? AND balance_paise >= ?",
                (amount, source, amount),
            ).rowcount
            if debited != 1:
                raise WalletError(409, "insufficient_funds", "The source account has insufficient funds.")
            credited = connection.execute(
                "UPDATE accounts SET balance_paise = balance_paise + ? WHERE id = ? AND balance_paise <= ?",
                (amount, destination, MAX_BALANCE_PAISE - amount),
            ).rowcount
            if credited != 1:
                # Raising rolls back the earlier debit as well.
                raise WalletError(409, "balance_limit_exceeded", "This transfer would exceed the recipient's maximum balance.")
            transfer_id = str(uuid4())
            connection.execute(
                "INSERT INTO transfers (id, from_account_id, to_account_id, amount_paise) VALUES (?, ?, ?, ?)",
                (transfer_id, source, destination, amount),
            )
            return {
                "transfer_id": transfer_id,
                "from_account": get_account(connection, source),
                "to_account": get_account(connection, destination),
            }

        return self.mutate(f"transfer:{source}", key, body, 201, apply)
