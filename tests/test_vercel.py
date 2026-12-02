"""Exercise the actual Vercel entry point over HTTP, without cloud credentials."""

import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from api import index
from wallet.persistence.sqlite import SQLiteDatabase
from wallet.services.wallet import WalletService


class VercelEntryTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), index.handler)
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def test_static_page_loads_without_database_credentials(self):
        with patch.object(index, "_service", None), patch.dict("os.environ", {}, clear=True):
            with urlopen(self.url + "/", timeout=5) as response:
                self.assertEqual(response.status, 200)
                self.assertIn(b"Wallet Playground", response.read())

    def test_application_dispatch_does_not_call_vercel_runtime_hook(self):
        # Vercel installs a handle_request wrapper which invokes do_GET. Calling
        # that hook again from do_GET would recurse rather than serve the route.
        with patch.object(index.handler, "handle_request", create=True) as runtime_hook:
            with urlopen(self.url + "/", timeout=5) as response:
                self.assertEqual(response.status, 200)
                self.assertIn(b"Wallet Playground", response.read())
            runtime_hook.assert_not_called()

    def test_missing_database_fails_clearly_instead_of_using_temporary_sqlite(self):
        with patch.object(index, "_service", None), patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(HTTPError) as caught:
                urlopen(self.url + "/api/accounts", timeout=5)
            with caught.exception as response:
                self.assertEqual(response.status, 503)
                self.assertEqual(json.load(response)["error"]["code"], "storage_not_configured")

    def test_entrypoint_preserves_api_path_and_request_body(self):
        with tempfile.TemporaryDirectory() as directory:
            wallet = WalletService(SQLiteDatabase(Path(directory) / "test.sqlite3"))
            with patch.object(index, "_service", wallet):
                request = Request(
                    self.url + "/api/accounts",
                    data=b'{"name":"Hosted Asha"}',
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request, timeout=5) as response:
                    self.assertEqual(response.status, 201)
                    account = json.load(response)
                with urlopen(self.url + f"/api/accounts/{account['id']}", timeout=5) as response:
                    self.assertEqual(json.load(response), account)
