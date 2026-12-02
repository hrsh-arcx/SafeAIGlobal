"""Command-line entry point; local only unless a host is explicitly supplied."""

import argparse
import logging
from pathlib import Path

from .server import WalletServer


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local Wallet Playground API and demo.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port (default: 8000)")
    parser.add_argument(
        "--db",
        type=Path,
        default=Path("data/wallet.sqlite3"),
        help="SQLite file (default: data/wallet.sqlite3)",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    with WalletServer((args.host, args.port), args.db) as server:
        host, port = server.server_address
        print(f"Wallet Playground: http://{host}:{port}", flush=True)
        print(f"Database: {args.db.resolve()}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nWallet stopped.", flush=True)


if __name__ == "__main__":
    main()
