"""HTTP routing and JSON transport. Run via `python -m wallet`."""

import json
import logging
import re
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .database import Database
from .service import Wallet, WalletError


LOGGER = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).with_name("static")
MAX_BODY_BYTES = 16_384


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


class WalletServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, database_path=None, *, database=None):
        self.wallet = Wallet(database if database is not None else Database(database_path))
        super().__init__(address, WalletHandler)


class WalletHandler(BaseHTTPRequestHandler):
    server_version = "WalletPlayground/1.0"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request()

    def do_PUT(self):
        self.handle_request()

    do_PATCH = do_PUT
    do_DELETE = do_PUT
    do_OPTIONS = do_PUT
    do_HEAD = do_PUT

    def handle_request(self):
        try:
            self.route()
        except WalletError as error:
            self.send_json(error.status, {"error": {"code": error.code, "message": error.message}})
        except sqlite3.OperationalError as error:
            if "locked" in str(error).lower() or "busy" in str(error).lower():
                self.send_json(503, {"error": {"code": "database_busy", "message": "The wallet is busy. Please retry shortly."}}, {"Retry-After": "1"})
            else:
                self.internal_error()
        except Exception:
            self.internal_error()

    def internal_error(self):
        LOGGER.exception("Request failed")
        self.send_json(500, {"error": {"code": "internal_error", "message": "The request could not be completed."}})

    def get_wallet(self):
        return self.server.wallet

    def route(self):
        path = urlsplit(self.path).path
        account_match = re.fullmatch(r"/api/accounts/([^/]+)(/deposits)?", path)
        allowed = None
        if path == "/api/accounts":
            allowed = "GET, POST"
        elif path == "/api/transfers" or (account_match and account_match[2]):
            allowed = "POST"
        elif account_match:
            allowed = "GET"
        elif path in ("/", "/app.js", "/money.mjs", "/styles.css"):
            allowed = "GET"
        if allowed is None:
            raise WalletError(404, "not_found", "Route not found.")
        if self.command not in allowed.split(", "):
            self.send_json(405, {"error": {"code": "method_not_allowed", "message": "Method not allowed for this route."}}, {"Allow": allowed})
            return

        if path == "/api/accounts":
            wallet = self.get_wallet()
            if self.command == "GET":
                self.send_json(200, wallet.list_accounts())
            else:
                self.send_json(201, wallet.create_account(self.read_json()))
        elif path == "/api/transfers":
            self.send_json(*self.get_wallet().transfer(self.read_json(), self.idempotency_key()))
        elif account_match:
            wallet = self.get_wallet()
            if account_match[2]:
                self.send_json(*wallet.deposit(account_match[1], self.read_json(), self.idempotency_key()))
            else:
                self.send_json(200, wallet.account(account_match[1]))
        else:
            filename, content_type = {
                "/": ("index.html", "text/html; charset=utf-8"),
                "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                "/money.mjs": ("money.mjs", "text/javascript; charset=utf-8"),
                "/styles.css": ("styles.css", "text/css; charset=utf-8"),
            }[path]
            self.send_bytes(200, (STATIC_DIR / filename).read_bytes(), content_type)

    def idempotency_key(self):
        keys = self.headers.get_all("Idempotency-Key", [])
        if len(keys) > 1:
            raise WalletError(400, "invalid_idempotency_key", "Send a single Idempotency-Key header.")
        return keys[0] if keys else None

    def read_json(self):
        if self.headers.get("Transfer-Encoding"):
            raise WalletError(400, "invalid_body", "Transfer-Encoding is not supported.")
        if self.headers.get_content_type() != "application/json":
            raise WalletError(415, "unsupported_media_type", "Use Content-Type: application/json.")
        lengths = self.headers.get_all("Content-Length", [])
        if not lengths:
            raise WalletError(411, "length_required", "A Content-Length header is required.")
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]+", lengths[0]):
            raise WalletError(400, "invalid_body", "Invalid Content-Length header.")
        if len(lengths[0]) > 6 or int(lengths[0]) > MAX_BODY_BYTES:
            raise WalletError(413, "body_too_large", f"Request bodies must be at most {MAX_BODY_BYTES} bytes.")
        try:
            return json.loads(self.rfile.read(int(lengths[0])).decode("utf-8"), object_pairs_hook=strict_object, parse_constant=reject_constant)
        except (ValueError, RecursionError):
            raise WalletError(400, "invalid_json", "Provide valid UTF-8 JSON without duplicate fields.") from None

    def send_json(self, status, body, headers=None):
        self.send_bytes(status, json.dumps(body, ensure_ascii=True, separators=(",", ":")).encode(), "application/json; charset=utf-8", headers)

    def send_bytes(self, status, body, content_type, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def log_message(self, format, *args):
        LOGGER.info("%s %s", self.address_string(), format % args)
