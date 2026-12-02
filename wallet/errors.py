"""Application failures expressed without any HTTP or database dependency."""

from enum import StrEnum


class ErrorCode(StrEnum):
    INVALID_BODY = "invalid_body"
    INVALID_FIELDS = "invalid_fields"
    INVALID_JSON = "invalid_json"
    INVALID_NAME = "invalid_name"
    INVALID_AMOUNT = "invalid_amount"
    INVALID_ACCOUNT_ID = "invalid_account_id"
    INVALID_IDEMPOTENCY_KEY = "invalid_idempotency_key"
    SELF_TRANSFER = "self_transfer"
    ACCOUNT_NOT_FOUND = "account_not_found"
    NOT_FOUND = "not_found"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    INSUFFICIENT_FUNDS = "insufficient_funds"
    BALANCE_LIMIT_EXCEEDED = "balance_limit_exceeded"
    IDEMPOTENCY_CONFLICT = "idempotency_conflict"
    LENGTH_REQUIRED = "length_required"
    BODY_TOO_LARGE = "body_too_large"
    UNSUPPORTED_MEDIA_TYPE = "unsupported_media_type"
    DATABASE_BUSY = "database_busy"
    DATABASE_UNAVAILABLE = "database_unavailable"
    STORAGE_NOT_CONFIGURED = "storage_not_configured"
    INTERNAL_ERROR = "internal_error"


class ApplicationError(Exception):
    """An expected failure that is safe to describe to an API consumer."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
