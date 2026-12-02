"""Local server composition. All request handling lives in wallet.http."""

from http.server import ThreadingHTTPServer
from pathlib import Path

from .application import create_local_service
from .http.handler import WalletHandler
from .persistence.contracts import Database
from .services.wallet import WalletService


class WalletServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(
        self,
        address: tuple[str, int],
        database_path: str | Path | None = None,
        *,
        database: Database | None = None,
    ) -> None:
        if database is None:
            if database_path is None:
                raise ValueError("Provide a database path or database adapter")
            self.service = create_local_service(database_path)
        else:
            self.service = WalletService(database)
        super().__init__(address, WalletHandler)
