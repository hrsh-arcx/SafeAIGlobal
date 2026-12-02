"""Vercel entry point: reuse the local HTTP handler with durable Postgres."""

import os
from threading import Lock

from wallet.server import WalletHandler
from wallet.service import Wallet, WalletError


_wallet = None
_initialization_lock = Lock()


class handler(WalletHandler):
    def get_wallet(self):
        global _wallet
        if _wallet is None:
            with _initialization_lock:
                if _wallet is None:
                    database_url = os.environ.get("DATABASE_URL")
                    if not database_url:
                        raise WalletError(503, "storage_not_configured", "Persistent wallet storage is not configured.")
                    # Imported only by the hosted adapter. The local app has no
                    # third-party dependency and never falls back to /tmp storage.
                    from wallet.postgres import PostgresDatabase

                    _wallet = Wallet(PostgresDatabase(database_url))
        return _wallet
