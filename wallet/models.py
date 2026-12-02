"""Immutable domain models, validated commands, and operation results."""

from dataclasses import asdict, dataclass
from typing import Any, Generic, TypeVar

from . import validation
from .errors import ApplicationError, ErrorCode


@dataclass(frozen=True, slots=True)
class Account:
    id: str
    name: str
    balance_paise: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Account":
        return cls(id=value["id"], name=value["name"], balance_paise=value["balance_paise"])


@dataclass(frozen=True, slots=True)
class TransferReceipt:
    transfer_id: str
    from_account: Account
    to_account: Account

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "TransferReceipt":
        return cls(
            transfer_id=value["transfer_id"],
            from_account=Account.from_dict(value["from_account"]),
            to_account=Account.from_dict(value["to_account"]),
        )


@dataclass(frozen=True, slots=True)
class CreateAccount:
    name: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", validation.account_name(self.name))


@dataclass(frozen=True, slots=True)
class Deposit:
    account_id: str
    amount_paise: int

    def __post_init__(self) -> None:
        validation.account_id(self.account_id)
        validation.amount_paise(self.amount_paise)


@dataclass(frozen=True, slots=True)
class Transfer:
    from_account_id: str
    to_account_id: str
    amount_paise: int

    def __post_init__(self) -> None:
        validation.account_id(self.from_account_id)
        validation.account_id(self.to_account_id)
        validation.amount_paise(self.amount_paise)
        if self.from_account_id == self.to_account_id:
            raise ApplicationError(ErrorCode.SELF_TRANSFER, "Choose two different accounts.")


ResultType = TypeVar("ResultType", Account, TransferReceipt)


@dataclass(frozen=True, slots=True)
class OperationResult(Generic[ResultType]):
    """Preserve the original successful response when replaying a receipt."""

    status_code: int
    value: ResultType
    replayed: bool = False


@dataclass(frozen=True, slots=True)
class StoredOperation:
    request_json: str
    response_status: int
    response_json: str
