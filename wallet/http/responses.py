"""Map application outcomes into the public HTTP contract."""

from dataclasses import dataclass, field
from typing import Any

from ..errors import ApplicationError, ErrorCode


@dataclass(frozen=True, slots=True)
class Response:
    status_code: int
    body: dict[str, Any]
    headers: dict[str, str] = field(default_factory=dict)


ERROR_STATUSES = {
    ErrorCode.ACCOUNT_NOT_FOUND: 404,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.METHOD_NOT_ALLOWED: 405,
    ErrorCode.INSUFFICIENT_FUNDS: 409,
    ErrorCode.BALANCE_LIMIT_EXCEEDED: 409,
    ErrorCode.IDEMPOTENCY_CONFLICT: 409,
    ErrorCode.LENGTH_REQUIRED: 411,
    ErrorCode.BODY_TOO_LARGE: 413,
    ErrorCode.UNSUPPORTED_MEDIA_TYPE: 415,
    ErrorCode.INTERNAL_ERROR: 500,
    ErrorCode.DATABASE_BUSY: 503,
    ErrorCode.DATABASE_UNAVAILABLE: 503,
    ErrorCode.STORAGE_NOT_CONFIGURED: 503,
}


def error_response(error: ApplicationError) -> Response:
    status = ERROR_STATUSES.get(error.code, 400)
    headers = {"Retry-After": "1"} if status == 503 else {}
    return Response(
        status_code=status,
        body={"error": {"code": error.code.value, "message": error.message}},
        headers=headers,
    )
