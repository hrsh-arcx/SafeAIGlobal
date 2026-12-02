"""Resolve a path without creating a database connection or reading a body."""

import re
from dataclasses import dataclass
from enum import StrEnum

from ..errors import ApplicationError, ErrorCode


class Resource(StrEnum):
    ACCOUNTS = "accounts"
    ACCOUNT = "account"
    DEPOSITS = "deposits"
    TRANSFERS = "transfers"


@dataclass(frozen=True, slots=True)
class Route:
    resource: Resource
    methods: tuple[str, ...]
    account_id: str | None = None


ACCOUNT_ROUTE = re.compile(r"/api/accounts/([^/]+)(/deposits)?")


def resolve(path: str) -> Route:
    if path == "/api/accounts":
        return Route(Resource.ACCOUNTS, ("GET", "POST"))
    if path == "/api/transfers":
        return Route(Resource.TRANSFERS, ("POST",))
    match = ACCOUNT_ROUTE.fullmatch(path)
    if match:
        return Route(
            Resource.DEPOSITS if match[2] else Resource.ACCOUNT,
            ("POST",) if match[2] else ("GET",),
            account_id=match[1],
        )
    raise ApplicationError(ErrorCode.NOT_FOUND, "Route not found.")
