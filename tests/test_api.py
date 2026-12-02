"""Real HTTP requests against an isolated, file-backed database per test."""

import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from wallet.database import MAX_BALANCE_PAISE
from wallet.server import WalletServer


class WalletAPITests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.directory.name) / "test.sqlite3"
        self.start_server()

    def start_server(self):
        self.server = WalletServer(("127.0.0.1", 0), self.database_path)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def tearDown(self):
        self.stop_server()
        self.directory.cleanup()

    def request(self, method, path, body=None, headers=None, raw=None):
        payload = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        request = Request(self.base_url + path, data=payload, method=method, headers={"Content-Type": "application/json", **(headers or {})})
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
        return self.request("POST", f"/api/accounts/{account}/deposits", {"amount_paise": amount}, **kwargs)

    def transfer(self, source, destination, amount, **kwargs):
        return self.request("POST", "/api/transfers", {"from_account_id": source, "to_account_id": destination, "amount_paise": amount}, **kwargs)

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
            for operation in (lambda: self.deposit(source, amount), lambda: self.transfer(source, destination, amount)):
                with self.subTest(amount=amount, operation=operation):
                    status, body = operation()
                    self.assertEqual(status, 400)
                    self.assertEqual(body["error"]["code"], "invalid_amount")
        self.assertEqual((self.balance(source), self.balance(destination)), (0, 0))

    def test_invalid_json_fields_and_names(self):
        for raw in (b'{', b'{"name":"A","name":"B"}', b'{"name":NaN}', b'\xff', b'[' * 1100):
            with self.subTest(raw=raw[:30]):
                status, body = self.request("POST", "/api/accounts", raw=raw)
                self.assertEqual((status, body["error"]["code"]), (400, "invalid_json"))
        for body in ([], None, {}, {"name": "A", "extra": 1}, {"name": " "}, {"name": True}, {"name": "A" * 81}, {"name": "A\nB"}):
            with self.subTest(body=body):
                self.assertEqual(self.request("POST", "/api/accounts", body=body, raw=b"null" if body is None else None)[0], 400)

    def test_missing_accounts_and_self_transfers(self):
        account = self.create()
        for result in (self.request("GET", "/api/accounts/missing"), self.deposit("missing", 1), self.transfer(account, "missing", 1), self.transfer("missing", account, 1)):
            self.assertEqual((result[0], result[1]["error"]["code"]), (404, "account_not_found"))
        status, body = self.transfer(account, account, 1)
        self.assertEqual((status, body["error"]["code"]), (400, "self_transfer"))
        self.assertEqual(self.transfer([], account, 1)[0], 400)

    def test_balance_limits_and_credit_failure_roll_back_debit(self):
        source, destination = self.create(), self.create("Ravi")
        self.assertEqual(self.deposit(source, 100)[0], 200)
        self.assertEqual(self.deposit(destination, MAX_BALANCE_PAISE)[0], 200)
        for result in (self.deposit(destination, 1), self.transfer(source, destination, 1)):
            self.assertEqual((result[0], result[1]["error"]["code"]), (409, "balance_limit_exceeded"))
        self.assertEqual((self.balance(source), self.balance(destination)), (100, MAX_BALANCE_PAISE))
        with self.server.wallet.database.connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM transfers").fetchone()[0], 0)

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
        self.assertTrue(all(body["error"]["code"] == "insufficient_funds" for status, body in results if status == 409))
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
        self.assertEqual(self.request("POST", "/api/accounts", {}, headers={"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.request("POST", "/api/accounts", raw=b" " * 16_385)[0], 413)


if __name__ == "__main__":
    unittest.main()
