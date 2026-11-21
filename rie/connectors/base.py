"""Common adapter interface, transport, retry policy.

- Transport: Request → Response. 실제 네트워크 구현은 없다(DisabledTransport 가 항상 거부).
- RetryPolicy: 429 / 5xx 만 재시도, 지수 backoff + Retry-After 존중, 최대 시도 횟수 고정(무제한 재시도 금지).
- SourceAdapter.units(cursor): 커밋 단위(Unit)를 차례로 내놓는다. 각 Unit 은 raw 테이블 행과
  "이 Unit 까지 반영된 뒤의 커서"를 함께 가진다 → 중간 실패 후 재시작 시 마지막 커밋 지점부터 이어 간다.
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
    """MVP 기본값. 실제 Google/HubSpot 서버로 요청을 보내지 않는다."""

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
    max_attempts: int = 5          # 첫 시도 포함. 무제한 재시도 금지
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
    """한 번에 커밋할 묶음. rows: {raw_table: [row dict]}"""
    rows: dict
    cursor: dict
    fetched_at: str


class SourceAdapter(Protocol):
    source: str            # ops.sync_runs.source, 예: 'connector:google_ads'
    raw_tables: tuple      # 이 어댑터가 쓰는 raw 테이블

    def units(self, cursor: dict | None) -> Iterator[Unit]: ...

    def finalize(self, cursor: dict) -> dict:
        """모든 Unit 성공 후 다음 증분 실행용 커서."""
        ...


@dataclass
class Credentials:
    """secret 원문 대신 참조. 가짜 API 는 fake-* 토큰만 받는다."""
    secret_ref: str
    token: str = "fake-token"
