"""SQLite setup and explicit, short-lived connection/transaction scopes."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from ..errors import ApplicationError, ErrorCode
from ..validation import MAX_BALANCE_PAISE


class SQLiteDatabase:
    account_order: Literal["rowid", "created_order"] = "rowid"

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(f"""
                CREATE TABLE IF NOT EXISTS accounts (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    balance_paise INTEGER NOT NULL DEFAULT 0
                        CHECK (typeof(balance_paise) = 'integer'
                               AND balance_paise BETWEEN 0 AND {MAX_BALANCE_PAISE})
                );
                CREATE TABLE IF NOT EXISTS transfers (
                    id TEXT PRIMARY KEY,
                    from_account_id TEXT NOT NULL REFERENCES accounts(id),
                    to_account_id TEXT NOT NULL REFERENCES accounts(id),
                    amount_paise INTEGER NOT NULL
                        CHECK (typeof(amount_paise) = 'integer'
                               AND amount_paise BETWEEN 1 AND {MAX_BALANCE_PAISE}),
                    CHECK (from_account_id != to_account_id)
                );
                CREATE TABLE IF NOT EXISTS operation_receipts (
                    scope TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    request_json TEXT NOT NULL,
                    response_status INTEGER NOT NULL,
                    response_json TEXT NOT NULL,
                    PRIMARY KEY (scope, idempotency_key)
                );
            """)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        # No connection is shared across HTTP worker threads. Autocommit reads;
        # writes use the explicit transaction scope below.
        connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
        except sqlite3.OperationalError as error:
            if "locked" in str(error).lower() or "busy" in str(error).lower():
                raise ApplicationError(
                    ErrorCode.DATABASE_BUSY, "The wallet is busy. Please retry shortly."
                ) from error
            raise
        finally:
            connection.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.connection() as connection:
            # Acquire the writer lock before reading balances. Competing writers
            # wait, then evaluate their guards against the committed balance.
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
