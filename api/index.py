"""Vercel entry point: reuse the local HTTP handler with durable Postgres."""

import os
from threading import Lock

from wallet.application import create_hosted_service
from wallet.http.handler import WalletHandler
from wallet.services.wallet import WalletService

_service: WalletService | None = None
_initialization_lock = Lock()


class handler(WalletHandler):
    def get_service(self) -> WalletService:
        global _service
        if _service is None:
            with _initialization_lock:
                if _service is None:
                    _service = create_hosted_service(os.environ.get("DATABASE_URL"))
        return _service
