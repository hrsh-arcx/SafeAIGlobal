"""Real HTTP requests against an isolated, file-backed database per test."""

import json
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from wallet.server import WalletServer
from wallet.validation import MAX_BALANCE_PAISE


class WalletAPITests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.directory.name) / "test.sqlite3"
        self.start_server()

    def start_server(self):
        self.server = self.make_server()
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def make_server(self):
        return WalletServer(("127.0.0.1", 0), self.database_path)

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def tearDown(self):
        self.stop_server()
        self.directory.cleanup()

    def request(self, method, path, body=None, headers=None, raw=None):
        payload = (
            raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        )
        request = Request(
            self.base_url + path,
            data=payload,
            method=method,
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.loads(response.read())

    def create(self, name="Asha"):
        status, account = self.request("POST", "/api/accounts", {"name": name})
        self.assertEqual(status, 201)
        self.assertEqual(account["balance_paise"], 0)
        return account["id"]

    def deposit(self, account, amount, **kwargs):
        return self.request(
            "POST", f"/api/accounts/{account}/deposits", {"amount_paise": amount}, **kwargs
        )

    def transfer(self, source, destination, amount, **kwargs):
        return self.request(
            "POST",
            "/api/transfers",
            {"from_account_id": source, "to_account_id": destination, "amount_paise": amount},
            **kwargs,
        )

    def balance(self, account):
        status, body = self.request("GET", f"/api/accounts/{account}")
        self.assertEqual(status, 200)
        return body["balance_paise"]

    def test_successful_transfer_persists_both_balances(self):
        source, destination = self.create(), self.create("Ravi")
        self.assertEqual(self.deposit(source, 50_000)[0], 200)
        status, result = self.transfer(source, destination, 12_500)
        self.assertEqual(status, 201)
        self.assertTrue(result["transfer_id"])
        self.assertEqual(result["from_account"]["balance_paise"], 37_500)
        self.assertEqual(result["to_account"]["balance_paise"], 12_500)
        self.assertEqual((self.balance(source), self.balance(destination)), (37_500, 12_500))

    def test_refused_transfer_leaves_persisted_balances_unchanged(self):
        source, destination = self.create(), self.create("Ravi")
        self.deposit(source, 50_000)
        status, body = self.transfer(source, destination, 50_001)
        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["code"], "insufficient_funds")
        self.assertEqual((self.balance(source), self.balance(destination)), (50_000, 0))

    def test_amount_validation_for_deposits_and_transfers(self):
        source, destination = self.create(), self.create("Ravi")
        for amount in (0, -1, 1.5, True, False, "100", None, MAX_BALANCE_PAISE + 1):
            for operation in (
                lambda amount=amount: self.deposit(source, amount),
                lambda amount=amount: self.transfer(source, destination, amount),
            ):
                with self.subTest(amount=amount, operation=operation):
                    status, body = operation()
                    self.assertEqual(status, 400)
                    self.assertEqual(body["error"]["code"], "invalid_amount")
        self.assertEqual((self.balance(source), self.balance(destination)), (0, 0))

    def test_invalid_json_fields_and_names(self):
        for raw in (b"{", b'{"name":"A","name":"B"}', b'{"name":NaN}', b"\xff", b"[" * 1100):
            with self.subTest(raw=raw[:30]):
                status, body = self.request("POST", "/api/accounts", raw=raw)
                self.assertEqual((status, body["error"]["code"]), (400, "invalid_json"))
        for body in (
            [],
            None,
            {},
            {"name": "A", "extra": 1},
            {"name": " "},
            {"name": True},
            {"name": "A" * 81},
            {"name": "A\nB"},
            {"name": "\ud800"},
        ):
            with self.subTest(body=body):
                self.assertEqual(
                    self.request(
                        "POST", "/api/accounts", body=body, raw=b"null" if body is None else None
                    )[0],
                    400,
                )

    def test_missing_accounts_and_self_transfers(self):
        account = self.create()
        for result in (
            self.request("GET", "/api/accounts/missing"),
            self.deposit("missing", 1),
            self.transfer(account, "missing", 1),
            self.transfer("missing", account, 1),
        ):
            self.assertEqual((result[0], result[1]["error"]["code"]), (404, "account_not_found"))
        status, body = self.transfer(account, account, 1)
        self.assertEqual((status, body["error"]["code"]), (400, "self_transfer"))
        self.assertEqual(self.transfer([], account, 1)[0], 400)

    def test_balance_limits_and_credit_failure_roll_back_debit(self):
        source, destination = self.create(), self.create("Ravi")
        self.assertEqual(self.deposit(source, 100)[0], 200)
        self.assertEqual(self.deposit(destination, MAX_BALANCE_PAISE)[0], 200)
        for result in (self.deposit(destination, 1), self.transfer(source, destination, 1)):
            self.assertEqual(
                (result[0], result[1]["error"]["code"]), (409, "balance_limit_exceeded")
            )
        self.assertEqual(
            (self.balance(source), self.balance(destination)), (100, MAX_BALANCE_PAISE)
        )
        with self.server.service.database.connection() as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) AS count FROM transfers").fetchone()["count"], 0
            )

    def test_competing_transfers_cannot_overdraw_shared_source(self):
        source = self.create()
        recipients = [self.create(f"Recipient {index}") for index in range(8)]
        self.deposit(source, 100)
        barrier = threading.Barrier(len(recipients))

        def spend(recipient):
            barrier.wait(timeout=5)
            return self.transfer(source, recipient, 100)

        with ThreadPoolExecutor(max_workers=len(recipients)) as pool:
            results = list(pool.map(spend, recipients))
        self.assertEqual(sorted(status for status, _ in results), [201] + [409] * 7)
        self.assertTrue(
            all(
                body["error"]["code"] == "insufficient_funds"
                for status, body in results
                if status == 409
            )
        )
        self.assertEqual(self.balance(source), 0)
        self.assertEqual(sum(self.balance(recipient) for recipient in recipients), 100)

    def test_balances_survive_a_fresh_server_instance(self):
        account = self.create()
        self.deposit(account, 12_345)
        self.stop_server()
        self.start_server()
        self.assertEqual(self.balance(account), 12_345)
        self.assertEqual(len(self.request("GET", "/api/accounts")[1]["accounts"]), 1)

    def test_route_and_transport_errors(self):
        self.assertEqual(self.request("GET", "/api/missing")[0], 404)
        self.assertEqual(self.request("PUT", "/api/accounts", {})[0], 405)
        self.assertEqual(
            self.request("POST", "/api/accounts", {}, headers={"Content-Type": "text/plain"})[0],
            415,
        )
        self.assertEqual(self.request("POST", "/api/accounts", raw=b" " * 16_385)[0], 413)

    def test_deposit_replay_returns_original_response_even_after_later_changes(self):
        account = self.create()
        first = self.deposit(account, 100, headers={"Idempotency-Key": "deposit-1"})
        self.deposit(account, 50)
        retry = self.deposit(account, 100, headers={"Idempotency-Key": "deposit-1"})
        self.assertEqual(first, retry)
        self.assertEqual(self.balance(account), 150)
        status, body = self.deposit(account, 200, headers={"Idempotency-Key": "deposit-1"})
        self.assertEqual((status, body["error"]["code"]), (409, "idempotency_conflict"))
        self.assertEqual(self.balance(account), 150)

    def test_transfer_replay_and_mismatched_key_reuse(self):
        source, destination, other = self.create(), self.create("Ravi"), self.create("Nia")
        self.deposit(source, 500)
        headers = {"Idempotency-Key": "transfer-1"}
        first = self.transfer(source, destination, 100, headers=headers)
        self.assertEqual(first[0], 201)
        self.assertEqual(self.transfer(source, destination, 100, headers=headers), first)
        for recipient, amount in ((destination, 200), (other, 100)):
            status, body = self.transfer(source, recipient, amount, headers=headers)
            self.assertEqual((status, body["error"]["code"]), (409, "idempotency_conflict"))
        self.assertEqual((self.balance(source), self.balance(destination)), (400, 100))

    def test_idempotency_keys_are_scoped_to_operation_and_source_account(self):
        source, destination = self.create(), self.create("Ravi")
        headers = {"Idempotency-Key": "same-key"}
        self.assertEqual(self.deposit(source, 100, headers=headers)[0], 200)
        self.assertEqual(self.deposit(destination, 100, headers=headers)[0], 200)
        self.assertEqual(self.transfer(source, destination, 10, headers=headers)[0], 201)
        self.assertEqual(self.transfer(destination, source, 20, headers=headers)[0], 201)
        self.assertEqual((self.balance(source), self.balance(destination)), (110, 90))

    def test_refused_requests_do_not_consume_idempotency_key(self):
        source, destination = self.create(), self.create("Ravi")
        headers = {"Idempotency-Key": "try-again"}
        self.assertEqual(self.transfer(source, destination, 100, headers=headers)[0], 409)
        self.deposit(source, 100)
        self.assertEqual(self.transfer(source, destination, 100, headers=headers)[0], 201)
        self.assertEqual((self.balance(source), self.balance(destination)), (0, 100))

    def test_concurrent_duplicate_deposits_apply_once(self):
        account = self.create()
        barrier = threading.Barrier(8)

        def deposit_once(_):
            barrier.wait(timeout=5)
            return self.deposit(account, 100, headers={"Idempotency-Key": "parallel-deposit"})

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(deposit_once, range(8)))
        self.assertTrue(all(result == results[0] for result in results))
        self.assertEqual(results[0][0], 200)
        self.assertEqual(self.balance(account), 100)

    def test_concurrent_duplicate_transfers_apply_once(self):
        source, destination = self.create(), self.create("Ravi")
        self.deposit(source, 100)
        barrier = threading.Barrier(8)

        def transfer_once(_):
            barrier.wait(timeout=5)
            return self.transfer(
                source, destination, 100, headers={"Idempotency-Key": "parallel-transfer"}
            )

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(transfer_once, range(8)))
        self.assertTrue(all(result == results[0] for result in results))
        self.assertEqual(results[0][0], 201)
        self.assertEqual((self.balance(source), self.balance(destination)), (0, 100))
        with self.server.service.database.connection() as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) AS count FROM transfers").fetchone()["count"], 1
            )

    def test_competing_credits_respect_maximum_balance(self):
        source, other, destination = self.create(), self.create("Ravi"), self.create("Nia")
        self.deposit(source, 100)
        self.deposit(other, 100)
        self.deposit(destination, MAX_BALANCE_PAISE - 100)
        barrier = threading.Barrier(2)

        def credit(account):
            barrier.wait(timeout=5)
            return self.transfer(account, destination, 100)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(credit, (source, other)))
        self.assertEqual(sorted(status for status, _ in results), [201, 409])
        self.assertEqual(self.balance(destination), MAX_BALANCE_PAISE)
        self.assertEqual(self.balance(source) + self.balance(other), 100)

    def test_receipt_write_failure_rolls_back_entire_transfer(self):
        source, destination = self.create(), self.create("Ravi")
        self.deposit(source, 100)
        with self.server.service.database.connection() as connection:
            self.install_failing_receipt_trigger(connection)
        with self.assertLogs("wallet.http.handler", level="ERROR"):
            status, body = self.transfer(
                source, destination, 100, headers={"Idempotency-Key": "rollback"}
            )
        self.assertEqual((status, body["error"]["code"]), (500, "internal_error"))
        self.assertEqual((self.balance(source), self.balance(destination)), (100, 0))
        with self.server.service.database.connection() as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) AS count FROM transfers").fetchone()["count"], 0
            )
            self.assertEqual(
                connection.execute("SELECT COUNT(*) AS count FROM operation_receipts").fetchone()[
                    "count"
                ],
                0,
            )

    def install_failing_receipt_trigger(self, connection):
        connection.execute(
            "CREATE TRIGGER fail_receipt BEFORE INSERT ON operation_receipts BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END"
        )

    def test_database_constraint_rejects_invalid_balance(self):
        account = self.create()
        with self.server.service.database.connection() as connection:
            for amount in (-1, MAX_BALANCE_PAISE + 1, 1.5):
                with self.subTest(amount=amount), self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "UPDATE accounts SET balance_paise = ? WHERE id = ?", (amount, account)
                    )

    def test_invalid_idempotency_keys(self):
        account = self.create()
        for key in ("", "contains space", "x" * 129):
            status, body = self.deposit(account, 1, headers={"Idempotency-Key": key})
            self.assertEqual((status, body["error"]["code"]), (400, "invalid_idempotency_key"))

    def test_successful_receipts_survive_server_restart(self):
        account = self.create()
        headers = {"Idempotency-Key": "persistent-receipt"}
        first = self.deposit(account, 100, headers=headers)
        self.stop_server()
        self.start_server()
        self.assertEqual(self.deposit(account, 100, headers=headers), first)
        self.assertEqual(self.balance(account), 100)

    def test_competing_deposits_respect_maximum_balance(self):
        account = self.create()
        self.deposit(account, MAX_BALANCE_PAISE - 100)
        barrier = threading.Barrier(2)

        def add_funds(_):
            barrier.wait(timeout=5)
            return self.deposit(account, 100)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(add_funds, range(2)))
        self.assertEqual(sorted(status for status, _ in results), [200, 409])
        self.assertEqual(self.balance(account), MAX_BALANCE_PAISE)

    def test_demo_assets_are_served_by_the_api_process(self):
        for path, content_type, marker in (
            ("/", "text/html", b"Wallet Playground"),
            ("/styles.css", "text/css", b"@media"),
            ("/app.js", "text/javascript", b"refreshAccounts"),
            ("/client.mjs", "text/javascript", b"SubmissionTracker"),
            ("/money.mjs", "text/javascript", b"parseRupees"),
        ):
            with self.subTest(path=path), urlopen(self.base_url + path, timeout=5) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers.get_content_type(), content_type)
                self.assertIn(marker, response.read())
        self.assertEqual(self.request("GET", "/../wallet/database.py")[0], 404)


if __name__ == "__main__":
    unittest.main()
