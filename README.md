```sh
python -m wallet
```

# Wallet Playground

A small wallet API with a browser dashboard. Create accounts, deposit funds,
transfer between accounts, and read balances. Money is stored as **integer
paise**; transfers and retry receipts commit atomically.

The local app uses Python’s standard library and file-backed SQLite. A separate
Vercel entry point uses Postgres for durable storage across function instances.
Both entry points use the same controllers, models, services, and repositories.

**Live demo:** [safeai-wallet.vercel.app](https://safeai-wallet.vercel.app)

The hosted demo uses persistent Neon Postgres. Its demo accounts are shared
between visitors; use sample data only. Running locally creates your own
separate SQLite database.

## Run it on your device

You need **Python 3.11 or newer** and Git. No packages, Node installation, or
frontend build are needed to run the local app.

```sh
git clone https://github.com/hrsh-arcx/SafeAIGlobal.git
cd SafeAIGlobal
python --version
python -m wallet
```

Open **http://127.0.0.1:8000**. Keep the terminal running; stop with **Ctrl+C**.
Run all commands in this README from the repository root. If Windows provides
the `py` launcher instead of `python`, use `py -3 -m wallet`.

The app creates `data/wallet.sqlite3` automatically. Accounts and balances remain
after a restart. Local databases, credentials, and SQLite sidecars are ignored
by Git and excluded from Vercel uploads.

To change the port or database file:

```sh
python -m wallet --port 8080 --db data/demo.sqlite3
python -m wallet --help
```

The default bind address is `127.0.0.1`.

## Try the dashboard

1. Select **New account** and create an account named Asha. Create another named Ravi.
2. Under **Add funds**, choose Asha and enter `500.00` rupees.
3. Under **Transfer**, choose Asha as the source, Ravi as the recipient, and enter `125.00`.
4. Review the details and confirm. The balances become **₹375.00** and **₹125.00**.
5. Try transferring more than Asha has available. A visible error explains the refusal.

The dashboard includes account search, current balance summaries, transfer
confirmation, dismissible notifications, persistent inline messages, and
loading/empty/offline states. It refreshes after operations, every 15 seconds
while visible, when returning to the page, and with the Refresh button.

Rupee input is parsed from decimal digits using integer arithmetic. There is no
floating-point multiplication or rounding, including at the maximum balance.

## How the backend is organized

```text
wallet/
  controllers/       Request validation and API response presentation
  services/          Wallet use cases and transaction boundaries
  models.py          Immutable accounts, validated commands, operation results
  repositories/      Parameterized SQL for accounts, transfers, and receipts
  persistence/       SQLite/Postgres adapters and connection contracts
  http/              Routing, JSON transport, error-to-status mapping
  application.py     Dependency composition for local and hosted execution
  errors.py          Application errors with stable machine-readable codes
  validation.py      Input rules and shared money limits
  server.py          Local HTTP server composition
  static/            HTML, CSS, and native JavaScript modules
api/index.py         Thin Vercel entry point
tests/               Domain, HTTP, database, and frontend behavior tests
```

A request flows through the HTTP router, a controller, a validated command, and
the wallet service. The service opens one connection/transaction and passes it
to the repository. Controllers never execute SQL. Repositories never commit
transactions. The service receives its database through dependency injection;
its business logic is shared by both database implementations.

Expected application errors are translated into HTTP responses in one place.
Unexpected failures are logged with an `X-Request-ID`, without exposing exception
details in the response. Python modules have type annotations; Ruff and Prettier
keep formatting consistent and run in CI.

## API contract

Send `Content-Type: application/json` with JSON bodies. Provide exactly the
documented fields. Account IDs are generated UUID strings. Names are trimmed,
contain 1–80 characters, and may repeat.

| Method | Path                          | Request body                                                           | Success                        |
| ------ | ----------------------------- | ---------------------------------------------------------------------- | ------------------------------ |
| POST   | `/api/accounts`               | `{"name":"Asha"}`                                                      | 201: account with zero balance |
| GET    | `/api/accounts`               | —                                                                      | 200: `{"accounts":[...]}`      |
| GET    | `/api/accounts/{id}`          | —                                                                      | 200: account                   |
| POST   | `/api/accounts/{id}/deposits` | `{"amount_paise":50000}`                                               | 200: updated account           |
| POST   | `/api/transfers`              | `{"from_account_id":"...","to_account_id":"...","amount_paise":12500}` | 201: transfer receipt          |

An account contains `id`, `name`, and `balance_paise`. A transfer receipt contains
`transfer_id`, `from_account`, and `to_account`; both account objects contain
the resulting balances.

Amounts must be integers from **1 to 9,007,199,254,740,991 paise**. Balances may
also be zero. The maximum is safe in SQLite, Postgres `BIGINT`, and JavaScript.
Zero/negative amounts, fractions, floats such as `1.0`, booleans, strings, and
values above the limit are rejected. Transfers to the same account are rejected.

Errors use a stable code and a short message:

```json
{
  "error": {
    "code": "insufficient_funds",
    "message": "The source account has insufficient funds."
  }
}
```

| Status | Meaning / example codes                                                                                                                                             |
| ------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 400    | Invalid input: `invalid_json`, `invalid_body`, `invalid_fields`, `invalid_name`, `invalid_amount`, `invalid_account_id`, `self_transfer`, `invalid_idempotency_key` |
| 404    | `account_not_found` or `not_found`                                                                                                                                  |
| 405    | `method_not_allowed`, with an `Allow` header                                                                                                                        |
| 409    | `insufficient_funds`, `balance_limit_exceeded`, `idempotency_conflict`                                                                                              |
| 411    | `length_required`                                                                                                                                                   |
| 413    | `body_too_large` (maximum 16 KiB)                                                                                                                                   |
| 415    | `unsupported_media_type`                                                                                                                                            |
| 500    | `internal_error`; include the `X-Request-ID` when reporting it                                                                                                      |
| 503    | `database_busy`, `database_unavailable`, or `storage_not_configured`, with `Retry-After: 1`                                                                         |

Malformed UTF-8, duplicate fields, and nonstandard JSON constants are rejected.
Bodies require `Content-Length`; chunked request bodies are unsupported.

## Copy-paste curl walkthrough

Start the app, then paste this into **Bash** (Git Bash on Windows also works).
It uses only curl and Python, and creates fresh accounts on each run.

```bash
BASE=http://127.0.0.1:8000
ASHA=$(curl -sS "$BASE/api/accounts" -H 'Content-Type: application/json' \
  -d '{"name":"Asha"}' | python -c 'import json,sys; print(json.load(sys.stdin)["id"])')
RAVI=$(curl -sS "$BASE/api/accounts" -H 'Content-Type: application/json' \
  -d '{"name":"Ravi"}' | python -c 'import json,sys; print(json.load(sys.stdin)["id"])')

# Deposit ₹500.00. Expect 200 and balance_paise: 50000.
curl -sS -i "$BASE/api/accounts/$ASHA/deposits" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: demo-deposit' \
  -d '{"amount_paise":50000}'

# Transfer ₹125.00. Expect 201 and balances 37500 / 12500.
curl -sS -i "$BASE/api/transfers" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: demo-transfer' \
  -d "{\"from_account_id\":\"$ASHA\",\"to_account_id\":\"$RAVI\",\"amount_paise\":12500}"

# Refuse ₹500.00. Expect 409 and insufficient_funds; balances stay unchanged.
curl -sS -i "$BASE/api/transfers" -H 'Content-Type: application/json' \
  -d "{\"from_account_id\":\"$ASHA\",\"to_account_id\":\"$RAVI\",\"amount_paise\":50000}"
curl -sS "$BASE/api/accounts/$ASHA"
curl -sS "$BASE/api/accounts/$RAVI"
```

Repeat the keyed deposit or successful transfer unchanged to get the original
response without applying the operation again.

## Transaction and retry guarantees

- **Atomic transfers:** debit, credit, transfer record, and optional retry receipt
  commit together. An exception rolls back all of them, including a debit made
  before a recipient balance-limit failure.
- **Concurrent writes:** SQLite uses `BEGIN IMMEDIATE`. Postgres uses a
  transaction-scoped advisory lock shared by all wallet writers, including
  independent Vercel instances. Both use guarded debit/credit updates and
  database constraints to keep balances within the allowed range.
- **Connection ownership:** each operation owns a short-lived connection. There
  are no connections shared between request threads. Postgres settings are
  transaction-local so they work with transaction-pooling endpoints.
- **Safe retries:** optional `Idempotency-Key` values contain 1–128 visible ASCII
  characters without spaces. Keys are scoped to deposit + account or transfer +
  source. Validated parameters and the original successful response are saved
  under a uniqueness constraint in the same transaction as the money movement.
- **Replay behavior:** identical retries return the original status and body,
  even after later operations change balances. Different parameters in the same
  scope return 409. Refused requests do not consume a successful-operation key.
  Requests without a key apply normally every time.

The dashboard retains an unchanged deposit/transfer’s key after an ambiguous
network or server failure. Editing the account or amount starts a new operation.
Keys are held in memory; after a page reload, inspect balances before submitting
again. Account creation is not idempotent: after an uncertain response, refresh
the account list first.

## Tests and development checks

Run the local backend suite without installing anything:

```sh
python -m unittest discover -v
```

The HTTP tests use isolated temporary SQLite files and real client requests.
They verify successful/refused transfers, persisted balances, invalid input,
balance limits, simultaneous spending, duplicate keyed requests, key conflicts,
rollback when receipt storage fails, and data surviving a fresh server instance.
Optional Postgres tests run the same HTTP contract in isolated schemas. They
are clearly skipped unless `WALLET_TEST_POSTGRES_URL` is set.

For all backend checks, create a virtual environment and install development
dependencies. On Windows, activation is not required:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
```

On macOS/Linux, use `.venv/bin/python` and `.venv/bin/ruff` instead.

To test Postgres locally, start a disposable database with Docker:

```sh
docker run --name wallet-postgres --detach -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=wallet_test -p 127.0.0.1:5433:5432 postgres:17-alpine
```

Then, on Windows PowerShell:

```powershell
$env:WALLET_TEST_POSTGRES_URL = 'postgresql://postgres:postgres@127.0.0.1:5433/wallet_test'
.\.venv\Scripts\python.exe -m unittest discover -v
```

Or on macOS/Linux:

```sh
WALLET_TEST_POSTGRES_URL=postgresql://postgres:postgres@127.0.0.1:5433/wallet_test .venv/bin/python -m unittest discover -v
```

The test database URL must allow creating and dropping test schemas. Never point
this variable at a database containing real data.

Frontend checks use **Node 22+**, only for development:

```sh
npm ci
npm test
npm run format:check
```

These cover exact money conversion, retry identity, ambiguous failures, and
dashboard behavior. DOM tests do not replace visual browser inspection. CI runs
backend checks on Python 3.11 and 3.14 with Postgres 17, plus frontend tests and
formatting checks.

## Vercel deployment

The app is deployed at **https://safeai-wallet.vercel.app** with a Neon Free
database connected to the production environment. `api/index.py` reuses the HTTP
handler and lazily creates the Postgres service from Vercel’s `DATABASE_URL`
environment variable. Runtime dependencies are declared in `pyproject.toml`;
the local SQLite entry point still runs without installing them.

Vercel cannot persist the local SQLite file across function instances. Provision
a persistent Postgres database (for example, Neon’s free Marketplace plan),
connect it to the production project, then deploy:

```sh
npx vercel link --project safeai-wallet
npx vercel --prod
```

First-time Marketplace setup may require reviewing and accepting the provider’s
terms in the Vercel dashboard. Keep preview and production databases separate.
Secrets belong in Vercel environment variables, never in source control. The
hosted API returns a clear 503 if storage is missing; it never falls back to an
ephemeral `/tmp` wallet. Database tables are created on first use.

Live HTTP checks verified account creation, atomic successful/refused transfers,
concurrent keyed deposits/transfers applying once, mismatched key rejection,
competing requests preventing overdrafts, and all dashboard assets being served.

## Deliberate limits and next improvement

This is a take-home demo, with no authentication, per-user ownership, pagination,
or rate limiting. The standard-library server is for local use; Vercel supplies
the hosted HTTP runtime. Writers are serialized to keep the transaction model
simple. Retry receipts are retained indefinitely, and schema bootstrapping uses
`CREATE TABLE IF NOT EXISTS` rather than a migration framework.

**Next I would add an append-only movement ledger** for deposits and both sides
of every transfer, written in the same transaction. That would make balances
independently reconcilable and provide a complete account history. Authentication
and ownership boundaries would be required before handling real users’ money.
