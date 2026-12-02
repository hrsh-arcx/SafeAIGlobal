"""Commands reject invalid money even when invoked outside HTTP."""

import unittest
from dataclasses import FrozenInstanceError

from wallet.errors import ApplicationError, ErrorCode
from wallet.models import CreateAccount, Deposit, Transfer


class CommandTests(unittest.TestCase):
    def test_commands_validate_money_without_a_controller(self):
        for amount in (True, False, 0, -1, 1.0, "100"):
            with self.subTest(amount=amount), self.assertRaises(ApplicationError) as caught:
                Deposit(account_id="source", amount_paise=amount)
            self.assertEqual(caught.exception.code, ErrorCode.INVALID_AMOUNT)

    def test_commands_are_immutable_after_validation(self):
        command = Deposit(account_id="source", amount_paise=100)
        with self.assertRaises(FrozenInstanceError):
            command.amount_paise = -1

    def test_names_are_normalized_before_entering_the_service(self):
        self.assertEqual(CreateAccount(name="  Asha  ").name, "Asha")

    def test_self_transfers_fail_before_opening_a_transaction(self):
        with self.assertRaises(ApplicationError) as caught:
            Transfer(from_account_id="source", to_account_id="source", amount_paise=100)
        self.assertEqual(caught.exception.code, ErrorCode.SELF_TRANSFER)
