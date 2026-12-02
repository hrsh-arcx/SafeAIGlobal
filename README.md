```sh
python -m wallet
```

Open http://127.0.0.1:8000. Requires Python 3.11+; no dependencies to install.
Balances are stored in `data/wallet.sqlite3`. Run `python -m unittest discover -v`
for isolated HTTP integration tests. Use `python -m wallet --help` for database,
host, and port options.

The core API uses integer paise, SQLite transactions, guarded balance updates,
and a database constraint. The browser demo and retry support are in progress.
