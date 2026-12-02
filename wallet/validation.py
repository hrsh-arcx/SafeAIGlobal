"""Validate untrusted values once, before creating a wallet command."""

from collections.abc import Mapping

from .errors import ApplicationError, ErrorCode

MAX_BALANCE_PAISE = 2**53 - 1
MAX_NAME_LENGTH = 80
MAX_ACCOUNT_ID_LENGTH = 128
MAX_IDEMPOTENCY_KEY_LENGTH = 128


def contains_control_characters(value: str) -> bool:
    return any(
        ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in value
    )


def require_fields(body: object, fields: tuple[str, ...]) -> Mapping[str, object]:
    if not isinstance(body, dict):
        raise ApplicationError(ErrorCode.INVALID_BODY, "The JSON body must be an object.")
    if set(body) != set(fields):
        raise ApplicationError(ErrorCode.INVALID_FIELDS, f"Provide exactly: {', '.join(fields)}.")
    return body


def account_name(value: object) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value.strip()) <= MAX_NAME_LENGTH
        or contains_control_characters(value)
    ):
        raise ApplicationError(
            ErrorCode.INVALID_NAME,
            "Use a name of 1 to 80 characters without control characters.",
        )
    return value.strip()


def account_id(value: object) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= MAX_ACCOUNT_ID_LENGTH
        or contains_control_characters(value)
    ):
        raise ApplicationError(
            ErrorCode.INVALID_ACCOUNT_ID,
            "Account IDs must be nonempty strings of at most 128 characters without control characters.",
        )
    return value


def amount_paise(value: object) -> int:
    # bool subclasses int; exact type checking keeps true/false out of money.
    if type(value) is not int or not 1 <= value <= MAX_BALANCE_PAISE:
        raise ApplicationError(
            ErrorCode.INVALID_AMOUNT,
            f"amount_paise must be an integer from 1 to {MAX_BALANCE_PAISE}.",
        )
    return value


def idempotency_key(value: str | None) -> str | None:
    if value is not None and (
        not 1 <= len(value) <= MAX_IDEMPOTENCY_KEY_LENGTH
        or any(not 33 <= ord(char) <= 126 for char in value)
    ):
        raise ApplicationError(
            ErrorCode.INVALID_IDEMPOTENCY_KEY,
            "Idempotency-Key must contain 1 to 128 visible ASCII characters without spaces.",
        )
    return value
