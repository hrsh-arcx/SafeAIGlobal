"""Wallet use cases. No HTTP request parsing or SQL belongs in this layer."""

import json
from collections.abc import Callable
from dataclasses import asdict
from typing import Any
from uuid import uuid4

from ..errors import ApplicationError, ErrorCode
from ..models import (
    Account,
    CreateAccount,
    Deposit,
    OperationResult,
    ResultType,
    StoredOperation,
    Transfer,
    TransferReceipt,
)
from ..persistence.contracts import Database
from ..repositories.wallet import WalletRepository
from ..validation import account_id, idempotency_key


class WalletService:
    def __init__(self, database: Database) -> None:
        self.database = database

    def create_account(self, command: CreateAccount) -> Account:
        account = Account(id=str(uuid4()), name=command.name, balance_paise=0)
        with self.database.transaction() as connection:
            repository = WalletRepository(connection, self.database.account_order)
            repository.create_account(account)
        return account

    def list_accounts(self) -> list[Account]:
        with self.database.connection() as connection:
            return WalletRepository(connection, self.database.account_order).list_accounts()

    def get_account(self, identifier: str) -> Account:
        account_id(identifier)
        with self.database.connection() as connection:
            repository = WalletRepository(connection, self.database.account_order)
            return self._require_account(repository, identifier)

    def deposit(self, command: Deposit, key: str | None = None) -> OperationResult[Account]:
        def apply(repository: WalletRepository) -> Account:
            self._require_account(repository, command.account_id)
            if not repository.credit(command.account_id, command.amount_paise):
                raise ApplicationError(
                    ErrorCode.BALANCE_LIMIT_EXCEEDED,
                    "This deposit would exceed the maximum account balance.",
                )
            return self._require_account(repository, command.account_id)

        return self._mutate(
            scope=f"deposit:{command.account_id}",
            key=key,
            parameters={"amount_paise": command.amount_paise},
            status_code=200,
            apply=apply,
            restore=Account.from_dict,
        )

    def transfer(
        self, command: Transfer, key: str | None = None
    ) -> OperationResult[TransferReceipt]:
        def apply(repository: WalletRepository) -> TransferReceipt:
            self._require_account(repository, command.from_account_id)
            self._require_account(repository, command.to_account_id)
            if not repository.debit(command.from_account_id, command.amount_paise):
                raise ApplicationError(
                    ErrorCode.INSUFFICIENT_FUNDS, "The source account has insufficient funds."
                )
            if not repository.credit(command.to_account_id, command.amount_paise):
                # The enclosing transaction rolls back the debit as well.
                raise ApplicationError(
                    ErrorCode.BALANCE_LIMIT_EXCEEDED,
                    "This transfer would exceed the recipient's maximum balance.",
                )
            transfer_id = str(uuid4())
            repository.record_transfer(transfer_id, command)
            return TransferReceipt(
                transfer_id=transfer_id,
                from_account=self._require_account(repository, command.from_account_id),
                to_account=self._require_account(repository, command.to_account_id),
            )

        return self._mutate(
            scope=f"transfer:{command.from_account_id}",
            key=key,
            parameters=asdict(command),
            status_code=201,
            apply=apply,
            restore=TransferReceipt.from_dict,
        )

    @staticmethod
    def _require_account(repository: WalletRepository, identifier: str) -> Account:
        account = repository.find_account(identifier)
        if account is None:
            raise ApplicationError(ErrorCode.ACCOUNT_NOT_FOUND, "Account not found.")
        return account

    def _mutate(
        self,
        *,
        scope: str,
        key: str | None,
        parameters: dict[str, Any],
        status_code: int,
        apply: Callable[[WalletRepository], ResultType],
        restore: Callable[[dict[str, Any]], ResultType],
    ) -> OperationResult[ResultType]:
        key = idempotency_key(key)
        request_json = json.dumps(parameters, sort_keys=True, separators=(",", ":"))
        with self.database.transaction() as connection:
            repository = WalletRepository(connection, self.database.account_order)
            if key is not None:
                stored = repository.find_operation(scope, key)
                if stored is not None:
                    if stored.request_json != request_json:
                        raise ApplicationError(
                            ErrorCode.IDEMPOTENCY_CONFLICT,
                            "This Idempotency-Key was already used with different parameters.",
                        )
                    return OperationResult(
                        stored.response_status,
                        restore(json.loads(stored.response_json)),
                        replayed=True,
                    )
            result = apply(repository)
            if key is not None:
                repository.record_operation(
                    scope,
                    key,
                    StoredOperation(
                        request_json=request_json,
                        response_status=status_code,
                        response_json=json.dumps(result.to_dict(), separators=(",", ":")),
                    ),
                )
            return OperationResult(status_code, result)
