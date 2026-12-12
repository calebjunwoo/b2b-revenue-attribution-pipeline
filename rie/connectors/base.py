"""Common adapter interface, transport, retry policy.

- Transport: Request → Response. There is no real network implementation (DisabledTransport always refuses).
- RetryPolicy: retries only 429 / 5xx, with exponential backoff that respects Retry-After and a fixed maximum number of attempts (never unlimited).
- SourceAdapter.units(cursor): yields commit units (Unit) in order. Each Unit carries its raw table rows and
  "the cursor after this Unit is applied" → after a mid-run failure, a restart continues from the last commit.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Callable, Iterator, Protocol


@dataclass(frozen=True)
class Request:
    method: str
    url: str
    params: tuple = ()
    body: dict | None = None
    headers: tuple = ()

    def param(self, name, default=None):
        return dict(self.params).get(name, default)


@dataclass
class Response:
    status: int
    body: str = ""
    headers: dict = field(default_factory=dict)

    def json(self):
        return json.loads(self.body, parse_float=Decimal) if self.body else None


class Transport(Protocol):
    def send(self, request: Request) -> Response: ...


class TransportDisabled(RuntimeError):
    pass


class DisabledTransport:
    """MVP default. Never sends requests to the real Google/HubSpot servers."""

    def send(self, request: Request) -> Response:
        raise TransportDisabled(
            f"real HTTP is disabled in this phase (refused {request.method} {request.url}); "
            "live API access needs explicit user approval and a separate implementation")


class HttpError(RuntimeError):
    def __init__(self, status: int, body: str = ""):
        super().__init__(f"HTTP {status}: {body[:200]}")
        self.status = status


class RetryExhausted(HttpError):
    pass


@dataclass
class RetryStats:
    retries: int = 0
    http_429: int = 0
    requests: int = 0
    sleeps: list = field(default_factory=list)


@dataclass
class RetryPolicy:
    max_attempts: int = 5          # including the first attempt. Never unlimited retries
    base_delay: float = 1.0
    max_delay: float = 60.0
    retry_statuses: tuple = (429, 500, 502, 503, 504)
    sleep: Callable[[float], None] = time.sleep

    def __post_init__(self):
        if not (1 <= self.max_attempts <= 10):
            raise ValueError("max_attempts must be between 1 and 10")

    def delay(self, attempt: int, response: Response) -> float:
        ra = response.headers.get("Retry-After")
        if ra is not None:
            try:
                return min(self.max_delay, max(0.0, float(ra)))
            except ValueError:
                pass
        return min(self.max_delay, self.base_delay * (2 ** (attempt - 1)))

    def send(self, transport: Transport, request: Request, stats: RetryStats) -> Response:
        for attempt in range(1, self.max_attempts + 1):
            stats.requests += 1
            resp = transport.send(request)
            if resp.status < 400:
                return resp
            if resp.status == 429:
                stats.http_429 += 1
            if resp.status not in self.retry_statuses:
                raise HttpError(resp.status, resp.body)
            if attempt == self.max_attempts:
                raise RetryExhausted(resp.status, resp.body)
            d = self.delay(attempt, resp)
            stats.retries += 1
            stats.sleeps.append(d)
            self.sleep(d)
        raise AssertionError("unreachable")


@dataclass
class Unit:
    """A batch committed at once. rows: {raw_table: [row dict]}"""
    rows: dict
    cursor: dict
    fetched_at: str


class SourceAdapter(Protocol):
    source: str            # ops.sync_runs.source, e.g. 'connector:google_ads'
    raw_tables: tuple      # raw tables this adapter writes

    def units(self, cursor: dict | None) -> Iterator[Unit]: ...

    def finalize(self, cursor: dict) -> dict:
        """Cursor for the next incremental run, after every Unit succeeds."""
        ...


@dataclass
class Credentials:
    """A reference instead of the raw secret. The fake APIs only accept fake-* tokens."""
    secret_ref: str
    token: str = "fake-token"
