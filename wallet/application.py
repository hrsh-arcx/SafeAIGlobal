"""Composition roots: select persistence here, not inside a use case."""

from pathlib import Path

from .errors import ApplicationError, ErrorCode
from .persistence.sqlite import SQLiteDatabase
from .services.wallet import WalletService


def create_local_service(database_path: str | Path) -> WalletService:
    return WalletService(SQLiteDatabase(database_path))


def create_hosted_service(database_url: str | None) -> WalletService:
    if not database_url:
        raise ApplicationError(
            ErrorCode.STORAGE_NOT_CONFIGURED, "Persistent wallet storage is not configured."
        )
    # Local startup has no third-party runtime dependency.
    from .persistence.postgres import PostgresDatabase

    return WalletService(PostgresDatabase(database_url))
