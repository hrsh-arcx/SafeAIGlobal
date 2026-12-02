"""Transfer request validation and response presentation."""

from .. import validation
from ..http.responses import Response
from ..models import Transfer
from ..services.wallet import WalletService


class TransferController:
    def __init__(self, service: WalletService) -> None:
        self.service = service

    def create(self, body: object, key: str | None) -> Response:
        fields = validation.require_fields(
            body, ("from_account_id", "to_account_id", "amount_paise")
        )
        command = Transfer(
            from_account_id=validation.account_id(fields["from_account_id"]),
            to_account_id=validation.account_id(fields["to_account_id"]),
            amount_paise=validation.amount_paise(fields["amount_paise"]),
        )
        result = self.service.transfer(command, key)
        return Response(result.status_code, result.value.to_dict())
