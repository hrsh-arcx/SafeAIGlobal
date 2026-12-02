"""Persistence operations on the caller's connection and transaction."""

from typing import Literal

from ..models import Account, StoredOperation, Transfer
from ..persistence.contracts import Connection
from ..validation import MAX_BALANCE_PAISE


class WalletRepository:
    def __init__(
        self, connection: Connection, account_order: Literal["rowid", "created_order"]
    ) -> None:
        self.connection = connection
        self.account_order = account_order

    def find_account(self, account_id: str) -> Account | None:
        row = self.connection.execute(
            "SELECT id, name, balance_paise FROM accounts WHERE id = ?", (account_id,)
        ).fetchone()
        return (
            Account(id=row["id"], name=row["name"], balance_paise=row["balance_paise"])
            if row
            else None
        )

    def list_accounts(self) -> list[Account]:
        # account_order is an adapter-owned constant, never a request parameter.
        rows = self.connection.execute(
            f"SELECT id, name, balance_paise FROM accounts ORDER BY {self.account_order}"
        )
        return [
            Account(id=row["id"], name=row["name"], balance_paise=row["balance_paise"])
            for row in rows
        ]

    def create_account(self, account: Account) -> None:
        self.connection.execute(
            "INSERT INTO accounts (id, name, balance_paise) VALUES (?, ?, ?)",
            (account.id, account.name, account.balance_paise),
        )

    def debit(self, account_id: str, amount: int) -> bool:
        cursor = self.connection.execute(
            """UPDATE accounts SET balance_paise = balance_paise - ?
               WHERE id = ? AND balance_paise >= ?""",
            (amount, account_id, amount),
        )
        return cursor.rowcount == 1

    def credit(self, account_id: str, amount: int) -> bool:
        cursor = self.connection.execute(
            """UPDATE accounts SET balance_paise = balance_paise + ?
               WHERE id = ? AND balance_paise <= ?""",
            (amount, account_id, MAX_BALANCE_PAISE - amount),
        )
        return cursor.rowcount == 1

    def record_transfer(self, transfer_id: str, command: Transfer) -> None:
        self.connection.execute(
            """INSERT INTO transfers (id, from_account_id, to_account_id, amount_paise)
               VALUES (?, ?, ?, ?)""",
            (transfer_id, command.from_account_id, command.to_account_id, command.amount_paise),
        )

    def find_operation(self, scope: str, key: str) -> StoredOperation | None:
        row = self.connection.execute(
            """SELECT request_json, response_status, response_json FROM operation_receipts
               WHERE scope = ? AND idempotency_key = ?""",
            (scope, key),
        ).fetchone()
        return StoredOperation(**dict(row)) if row else None

    def record_operation(self, scope: str, key: str, operation: StoredOperation) -> None:
        self.connection.execute(
            """INSERT INTO operation_receipts
               (scope, idempotency_key, request_json, response_status, response_json)
               VALUES (?, ?, ?, ?, ?)""",
            (
                scope,
                key,
                operation.request_json,
                operation.response_status,
                operation.response_json,
            ),
        )
