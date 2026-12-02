"""Account request validation and response presentation."""

from .. import validation
from ..http.responses import Response
from ..models import CreateAccount, Deposit
from ..services.wallet import WalletService


class AccountController:
    def __init__(self, service: WalletService) -> None:
        self.service = service

    def create(self, body: object) -> Response:
        fields = validation.require_fields(body, ("name",))
        command = CreateAccount(name=validation.account_name(fields["name"]))
        return Response(201, self.service.create_account(command).to_dict())

    def list(self) -> Response:
        return Response(
            200, {"accounts": [account.to_dict() for account in self.service.list_accounts()]}
        )

    def get(self, identifier: str) -> Response:
        return Response(200, self.service.get_account(identifier).to_dict())

    def deposit(self, identifier: str, body: object, key: str | None) -> Response:
        fields = validation.require_fields(body, ("amount_paise",))
        command = Deposit(
            account_id=identifier, amount_paise=validation.amount_paise(fields["amount_paise"])
        )
        result = self.service.deposit(command, key)
        return Response(result.status_code, result.value.to_dict())
