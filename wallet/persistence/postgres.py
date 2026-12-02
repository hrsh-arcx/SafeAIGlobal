"""Optional durable backend for Vercel; SQLite stays the local default."""

import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any, Literal

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from ..errors import ApplicationError, ErrorCode
from ..validation import MAX_BALANCE_PAISE

# Match SQLite's one-writer semantics across independent function instances.
# Transaction-scoped locks are released on commit, rollback, or disconnection.
WALLET_WRITE_LOCK = 0x534146454149


class PostgresConnection:
    """Adapt the wallet's controlled qmark SQL to psycopg's parameter style."""

    def __init__(self, raw: psycopg.Connection) -> None:
        self.raw = raw

    def execute(self, query: str, parameters: Sequence[Any] = ()) -> psycopg.Cursor:
        return self.raw.execute(query.replace("?", "%s"), parameters)


class PostgresDatabase:
    account_order: Literal["rowid", "created_order"] = "created_order"

    def __init__(self, url: str, schema: str = "public") -> None:
        if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", schema):
            raise ValueError("Invalid database schema name")
        self.url = url
        self.schema = schema
        # Concurrent cold starts also share the transaction lock while creating
        # schema, avoiding races between CREATE TABLE IF NOT EXISTS statements.
        with self.transaction() as connection:
            connection.execute(f"""
                CREATE TABLE IF NOT EXISTS accounts (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    balance_paise BIGINT NOT NULL DEFAULT 0
                        CHECK (balance_paise BETWEEN 0 AND {MAX_BALANCE_PAISE}),
                    created_order BIGINT GENERATED ALWAYS AS IDENTITY
                )
            """)
            connection.execute(f"""
                CREATE TABLE IF NOT EXISTS transfers (
                    id TEXT PRIMARY KEY,
                    from_account_id TEXT NOT NULL REFERENCES accounts(id),
                    to_account_id TEXT NOT NULL REFERENCES accounts(id),
                    amount_paise BIGINT NOT NULL
                        CHECK (amount_paise BETWEEN 1 AND {MAX_BALANCE_PAISE}),
                    CHECK (from_account_id != to_account_id)
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS operation_receipts (
                    scope TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    request_json TEXT NOT NULL,
                    response_status INTEGER NOT NULL,
                    response_json TEXT NOT NULL,
                    PRIMARY KEY (scope, idempotency_key)
                )
            """)

    @contextmanager
    def connection(self) -> Iterator[PostgresConnection]:
        try:
            with psycopg.connect(
                self.url, autocommit=True, row_factory=dict_row, connect_timeout=5
            ) as raw:
                # Keep settings transaction-local, including with Neon/PgBouncer
                # transaction pooling. Reads also finish before connection close.
                with raw.transaction():
                    raw.execute("SET LOCAL statement_timeout = '10s'")
                    raw.execute("SET LOCAL lock_timeout = '5s'")
                    raw.execute(
                        sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(self.schema))
                    )
                    yield PostgresConnection(raw)
        except (psycopg.OperationalError, psycopg.errors.QueryCanceled) as error:
            raise ApplicationError(
                ErrorCode.DATABASE_UNAVAILABLE,
                "Wallet storage is temporarily unavailable. Please retry shortly.",
            ) from error

    @contextmanager
    def transaction(self) -> Iterator[PostgresConnection]:
        with self.connection() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(?)", (WALLET_WRITE_LOCK,))
            yield connection
