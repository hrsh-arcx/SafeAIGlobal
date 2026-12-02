```sh
python -m wallet
```

Open **http://127.0.0.1:8000** for Wallet Playground. Requires Python 3.11+.
There are no dependencies to install, external services, or frontend build steps.
The API and plain HTML/CSS/JavaScript demo run in one process.

```sh
python -m unittest discover -v
python -m wallet --port 8080 --db data/another-wallet.sqlite3
```

The default database is `data/wallet.sqlite3`, relative to the working directory.
It survives restarts and is ignored by Git, along with SQLite sidecars. The
default bind address is `127.0.0.1`; stop with Ctrl+C. Use `--help` for options.

### API

All request bodies are JSON objects with exactly the documented fields.
Send `Content-Type: application/json`. IDs are generated UUID strings; names
are trimmed, 1–80 characters, and may repeat. Accounts start at zero.

| Method | Path | JSON body | Success |
| --- | --- | --- | --- |
| POST | `/api/accounts` | `{"name":"Asha"}` | 201: account |
| GET | `/api/accounts` | — | 200: `{"accounts":[...]}` |
| GET | `/api/accounts/{id}` | — | 200: account |
| POST | `/api/accounts/{id}/deposits` | `{"amount_paise":50000}` | 200: updated account |
| POST | `/api/transfers` | `{"from_account_id":"...","to_account_id":"...","amount_paise":12500}` | 201: transfer receipt |

An account is `{"id":"...","name":"Asha","balance_paise":37500}`.
A transfer receipt contains `transfer_id`, `from_account`, and `to_account`;
both account objects include their updated `balance_paise`.

Amounts are **integer paise**, from 1 to **9,007,199,254,740,991**. Balances
range from zero to the same maximum (₹90,071,992,547,409.91), safely representable
in both SQLite and JavaScript. Zero, negatives, floats (including `1.0`),
booleans, strings, and larger integers are rejected. The UI accepts rupee
digits with up to two decimal places and parses them using integer arithmetic;
it never multiplies or rounds a floating-point rupee value. Totals use `BigInt`.

Errors share this shape:

```json
{"error":{"code":"insufficient_funds","message":"The source account has insufficient funds."}}
```

| Status | Meaning / stable codes |
| --- | --- |
| 400 | `invalid_body`, `invalid_fields`, `invalid_json`, `invalid_name`, `invalid_amount`, `invalid_account_id`, `self_transfer`, `invalid_idempotency_key` |
| 404 | `account_not_found`, `not_found` |
| 405 | `method_not_allowed` (includes `Allow`) |
| 409 | `insufficient_funds`, `balance_limit_exceeded`, `idempotency_conflict` |
| 411 | `length_required` |
| 413 | `body_too_large` (16 KiB maximum) |
| 415 | `unsupported_media_type` |
| 500 | `internal_error` (details logged only on the server) |
| 503 | `database_busy` (includes `Retry-After: 1`) |

Malformed UTF-8, duplicate JSON fields, and nonstandard JSON constants are
rejected. Bodies require `Content-Length`; chunked request bodies are unsupported.

### Try it with curl

Start the server, then paste into **Bash** (Git Bash on Windows works). The only
tools needed are curl and Python. These commands create fresh accounts each run.

```bash
BASE=http://127.0.0.1:8000
ASHA=$(curl -sS "$BASE/api/accounts" -H 'Content-Type: application/json' \
  -d '{"name":"Asha"}' | python -c 'import json,sys; print(json.load(sys.stdin)["id"])')
RAVI=$(curl -sS "$BASE/api/accounts" -H 'Content-Type: application/json' \
  -d '{"name":"Ravi"}' | python -c 'import json,sys; print(json.load(sys.stdin)["id"])')

# Deposit ₹500.00; expect HTTP 200 and balance_paise: 50000.
curl -sS -i "$BASE/api/accounts/$ASHA/deposits" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: demo-deposit' \
  -d '{"amount_paise":50000}'

# Transfer ₹125.00; expect HTTP 201 and balances 37500 / 12500.
curl -sS -i "$BASE/api/transfers" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: demo-transfer' \
  -d "{\"from_account_id\":\"$ASHA\",\"to_account_id\":\"$RAVI\",\"amount_paise\":12500}"

# Refuse ₹500.00; expect HTTP 409, insufficient_funds. Balances stay unchanged.
curl -sS -i "$BASE/api/transfers" -H 'Content-Type: application/json' \
  -d "{\"from_account_id\":\"$ASHA\",\"to_account_id\":\"$RAVI\",\"amount_paise\":50000}"
curl -sS "$BASE/api/accounts/$ASHA"
curl -sS "$BASE/api/accounts/$RAVI"
```

Repeat the keyed deposit or successful transfer command unchanged to receive
the original response without changing balances again.

### Transactions and retries

Every wallet operation owns a short-lived connection. Reads use autocommit;
writes use `BEGIN IMMEDIATE` to serialize competing writers before they read
balances. The debit is guarded by `balance_paise >= amount`; credits are guarded
against the maximum. A database `CHECK` constraint also enforces the balance
range and integer storage. The debit, credit, transfer record, and optional
operation receipt commit together. Any failure rolls all of them back. SQLite
uses WAL mode and a five-second lock timeout.

Deposits and transfers accept an optional `Idempotency-Key` of 1–128 visible
ASCII characters without spaces. Keys are scoped to **deposit + account** or
**transfer + source account**. Validated parameters and the original successful
status/body are saved under a unique `(scope, key)` constraint in the same
transaction. An identical retry returns that original response, even if later
operations have changed the balances. Different parameters in the same scope
return 409. Refused requests are **not** recorded as successful operations.
Requests without keys apply normally each time.

The UI prevents pending duplicate submissions. After an ambiguous network or
server error, resubmitting the unchanged deposit/transfer form reuses its key.
Changing the submission starts a new operation. Keys remain in memory only;
after reloading, inspect balances before making another submission. Account
creation is not idempotent: after an uncertain response, refresh the account
list first. Balances refresh after mutations, on returning to the page, every
15 seconds while visible, and with the Refresh button.

### Checks and code map

`python -m unittest discover -v` runs HTTP integration tests against a fresh
temporary SQLite file per test. Coverage includes the required 50,000 →
37,500 / 12,500 transfer, refused transfers with unchanged persisted balances,
validation, both balance-limit races, competing spends, simultaneous duplicate
keyed deposits/transfers, conflicting key reuse, receipt failure rollback, and
balances/receipts surviving a fresh server instance. Demo assets are checked
over HTTP too. Concurrent tests use separate client requests.

Optional frontend arithmetic checks require Node 22+, **only for testing**:

```sh
node --test tests/money.test.mjs
node --check wallet/static/app.js
```

GitHub Actions runs the suite on Python 3.11 and 3.14, plus the JavaScript checks.

Verified locally on Python 3.14.3 and Node 22.15.1: all 22 HTTP tests and three
JavaScript tests passed, as did JavaScript syntax checking. The documented
startup command and curl walkthrough were exercised against the running app;
all four demo assets returned 200, and a process restart preserved balances.

- `wallet/server.py`: routes, JSON transport, errors, and static serving.
- `wallet/service.py`: validation, balance operations, retry semantics.
- `wallet/database.py`: schema, connection lifetime, transaction boundaries.
- `wallet/static/`: the one-page demo and exact money conversion.
- `tests/`: isolated HTTP integration and JavaScript money tests.

### Tradeoffs and next change

This is a local take-home demo with no authentication, pagination, or production
HTTP server. SQLite has one writer at a time; operation receipts are retained
indefinitely. It is not deployed. The UI is designed for mobile and keyboard use;
visual browser verification was blocked when the automation tool could not
determine the browser URL confidently enough to continue.

**Next I would add an append-only movement ledger** for deposits and both sides
of transfers, written in the same transaction. Balances plus transfer records
and retry receipts satisfy this assignment, but a ledger would make every
balance independently reconcilable and give account holders a complete history.
