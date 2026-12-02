"""HTTP transport only. Controllers translate requests into service commands."""

import json
import logging
import re
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from ..controllers.accounts import AccountController
from ..controllers.transfers import TransferController
from ..errors import ApplicationError, ErrorCode
from ..services.wallet import WalletService
from .responses import Response, error_response
from .routing import Resource, resolve

LOGGER = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
MAX_BODY_BYTES = 16_384
SOCKET_TIMEOUT_SECONDS = 10
STATIC_ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/client.mjs": ("client.mjs", "text/javascript; charset=utf-8"),
    "/money.mjs": ("money.mjs", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)


def strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def reject_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


class WalletHandler(BaseHTTPRequestHandler):
    server_version = "WalletPlayground/1.0"
    sys_version = ""

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(SOCKET_TIMEOUT_SECONDS)

    def get_service(self) -> WalletService:
        return self.server.service

    def do_GET(self) -> None:
        self.dispatch_request()

    do_POST = do_GET
    do_PUT = do_GET
    do_PATCH = do_GET
    do_DELETE = do_GET
    do_OPTIONS = do_GET
    do_HEAD = do_GET

    def dispatch_request(self) -> None:
        # Vercel wraps BaseHTTPRequestHandler.handle_request for its own runtime
        # dispatch. Keep our application dispatcher separate from that hook.
        self.request_id = str(uuid4())
        try:
            self.route()
        except ApplicationError as error:
            self.send_json(error_response(error))
        except Exception:
            LOGGER.exception(
                "request_failed request_id=%s method=%s", self.request_id, self.command
            )
            self.send_json(
                error_response(
                    ApplicationError(
                        ErrorCode.INTERNAL_ERROR, "The request could not be completed."
                    )
                )
            )

    def route(self) -> None:
        path = urlsplit(self.path).path
        if path in STATIC_ASSETS:
            if self.command != "GET":
                self.method_not_allowed(("GET",))
                return
            filename, content_type = STATIC_ASSETS[path]
            self.send_bytes(200, (STATIC_DIR / filename).read_bytes(), content_type)
            return

        route = resolve(path)
        if self.command not in route.methods:
            self.method_not_allowed(route.methods)
            return
        body = self.read_json() if self.command == "POST" else None
        key = self.idempotency_key()
        service = self.get_service()
        accounts = AccountController(service)
        if route.resource == Resource.ACCOUNTS:
            response = accounts.list() if self.command == "GET" else accounts.create(body)
        elif route.resource == Resource.ACCOUNT:
            response = accounts.get(route.account_id)
        elif route.resource == Resource.DEPOSITS:
            response = accounts.deposit(route.account_id, body, key)
        else:
            response = TransferController(service).create(body, key)
        self.send_json(response)

    def method_not_allowed(self, methods: tuple[str, ...]) -> None:
        response = error_response(
            ApplicationError(ErrorCode.METHOD_NOT_ALLOWED, "Method not allowed for this route.")
        )
        self.send_json(Response(response.status_code, response.body, {"Allow": ", ".join(methods)}))

    def idempotency_key(self) -> str | None:
        keys = self.headers.get_all("Idempotency-Key", [])
        if len(keys) > 1:
            raise ApplicationError(
                ErrorCode.INVALID_IDEMPOTENCY_KEY, "Send a single Idempotency-Key header."
            )
        return keys[0] if keys else None

    def read_json(self) -> object:
        if self.headers.get("Transfer-Encoding"):
            raise ApplicationError(ErrorCode.INVALID_BODY, "Transfer-Encoding is not supported.")
        if self.headers.get_content_type() != "application/json":
            raise ApplicationError(
                ErrorCode.UNSUPPORTED_MEDIA_TYPE, "Use Content-Type: application/json."
            )
        lengths = self.headers.get_all("Content-Length", [])
        if not lengths:
            raise ApplicationError(
                ErrorCode.LENGTH_REQUIRED, "A Content-Length header is required."
            )
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]+", lengths[0]):
            raise ApplicationError(ErrorCode.INVALID_BODY, "Invalid Content-Length header.")
        if len(lengths[0]) > 6 or int(lengths[0]) > MAX_BODY_BYTES:
            raise ApplicationError(
                ErrorCode.BODY_TOO_LARGE, f"Request bodies must be at most {MAX_BODY_BYTES} bytes."
            )
        length = int(lengths[0])
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ApplicationError(ErrorCode.INVALID_BODY, "The request body is incomplete.")
        try:
            return json.loads(
                raw.decode("utf-8"), object_pairs_hook=strict_object, parse_constant=reject_constant
            )
        except (ValueError, RecursionError):
            raise ApplicationError(
                ErrorCode.INVALID_JSON, "Provide valid UTF-8 JSON without duplicate fields."
            ) from None

    def send_json(self, response: Response) -> None:
        body = json.dumps(response.body, ensure_ascii=True, separators=(",", ":")).encode()
        self.send_bytes(
            response.status_code, body, "application/json; charset=utf-8", response.headers
        )

    def send_bytes(
        self, status: int, body: bytes, content_type: str, headers: dict[str, str] | None = None
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        self.send_header("X-Request-ID", getattr(self, "request_id", str(uuid4())))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        LOGGER.info("request_id=%s %s", getattr(self, "request_id", "-"), format % args)
