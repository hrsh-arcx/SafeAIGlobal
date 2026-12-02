"""Run the same HTTP contract against Postgres when a test URL is supplied."""

import os
import unittest
from uuid import uuid4

from tests import test_api
from wallet.server import WalletServer
from wallet.validation import MAX_BALANCE_PAISE


@unittest.skipUnless(
    os.environ.get("WALLET_TEST_POSTGRES_URL"),
    "Set WALLET_TEST_POSTGRES_URL for Postgres integration tests",
)
class PostgresAPITests(test_api.WalletAPITests):
    def setUp(self):
        import psycopg
        from psycopg import sql

        self.url = os.environ["WALLET_TEST_POSTGRES_URL"]
        self.schema = "wallet_test_" + uuid4().hex
        with psycopg.connect(self.url, autocommit=True) as connection:
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_test_schema)
        super().setUp()

    def drop_test_schema(self):
        import psycopg
        from psycopg import sql

        # Only this test's randomly named schema is ever removed.
        with psycopg.connect(self.url, autocommit=True) as connection:
            connection.execute(
                sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema))
            )

    def make_server(self):
        from wallet.persistence.postgres import PostgresDatabase

        database = PostgresDatabase(self.url, schema=self.schema)
        return WalletServer(("127.0.0.1", 0), database=database)

    def install_failing_receipt_trigger(self, connection):
        connection.execute("""
            CREATE FUNCTION fail_receipt() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'simulated write failure'; END;
            $$
        """)
        connection.execute("""
            CREATE TRIGGER fail_receipt BEFORE INSERT ON operation_receipts
            FOR EACH ROW EXECUTE FUNCTION fail_receipt()
        """)

    def test_database_constraint_rejects_invalid_balance(self):
        import psycopg

        account = self.create()
        for amount in (-1, MAX_BALANCE_PAISE + 1):
            with self.subTest(amount=amount), self.assertRaises(psycopg.errors.CheckViolation):
                with self.server.service.database.connection() as connection:
                    connection.execute(
                        "UPDATE accounts SET balance_paise = ? WHERE id = ?", (amount, account)
                    )
