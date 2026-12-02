"""Small structural interfaces shared by SQLite and Postgres adapters."""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from typing import Any, Literal, Protocol


class Cursor(Protocol):
    rowcount: int

    def fetchone(self) -> Mapping[str, Any] | None: ...

    def __iter__(self) -> Iterator[Mapping[str, Any]]: ...


class Connection(Protocol):
    def execute(self, query: str, parameters: Sequence[Any] = ()) -> Cursor: ...


class Database(Protocol):
    account_order: Literal["rowid", "created_order"]

    def connection(self) -> AbstractContextManager[Connection]: ...

    def transaction(self) -> AbstractContextManager[Connection]: ...
