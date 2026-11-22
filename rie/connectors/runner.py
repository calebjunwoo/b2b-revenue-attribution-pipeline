"""Run one adapter for one tenant: resume cursor → commit unit by unit → record ops.sync_runs.

- 각 Unit(페이지)은 자기 트랜잭션에서 raw 삽입 + sync_runs.cursor 갱신을 함께 커밋한다.
  → 중간에 실패해도 커밋된 페이지까지는 남고, 다음 실행은 그 커서에서 이어 간다.
- 실패(재시도 한도 초과, 권한 오류, 전송 비활성 등)는 status='failed', error_code 로 기록하고 예외를 다시 던지지 않는다.
- 앱 연결(rie_app)과 RLS tenant 설정 안에서만 쓴다.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from rie.connectors.base import HttpError, RetryExhausted, TransportDisabled
from rie.connectors.hubspot import SearchLimitExceeded
from rie.db import set_tenant
from rie.load import insert_rows


@dataclass
class SyncResult:
    run_id: int
    status: str
    pages: int
    rows_read: int
    rows_inserted: int
    error_code: str | None
    cursor: dict | None


def last_cursor(conn, tenant, source):
    with conn.transaction():
        set_tenant(conn, tenant)
        row = conn.execute(
            "SELECT cursor FROM ops.sync_runs WHERE tenant_id=%s AND source=%s AND cursor IS NOT NULL "
            "ORDER BY run_id DESC LIMIT 1", (tenant, source)).fetchone()
    return json.loads(row[0]) if row else None


def _error_code(e):
    if isinstance(e, RetryExhausted):
        return "rate_limited" if e.status == 429 else f"http_{e.status}_retries_exhausted"
    if isinstance(e, HttpError):
        msg = str(e)
        if "CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION" in msg:
            return "google_ads_project_not_approved"
        if "USER_PERMISSION_DENIED" in msg:
            return "google_ads_permission_denied"
        return f"http_{e.status}"
    if isinstance(e, TransportDisabled):
        return "transport_disabled"
    if isinstance(e, SearchLimitExceeded):
        return "search_limit_exceeded"
    return type(e).__name__


def run_sync(conn, tenant, adapter, window_start=None, window_end=None, max_units=None) -> SyncResult:
    """max_units: 이 실행에서 커밋할 최대 페이지 수 (smoke test 용). 넘으면 커서를 완료 처리하지 않고 멈춤 → 다음 실행이 이어 감."""
    prev = last_cursor(conn, tenant, adapter.source)
    with conn.transaction():
        set_tenant(conn, tenant)
        run_id = conn.execute(
            "INSERT INTO ops.sync_runs (tenant_id, source, window_start, window_end, cursor, status, rows_read, rows_inserted, "
            "pages, http_retries, http_429) VALUES (%s,%s,%s,%s,%s,'running',0,0,0,0,0) RETURNING run_id",
            (tenant, adapter.source, window_start, window_end, json.dumps(prev) if prev else None)).fetchone()[0]
    pages = read = inserted = 0
    cursor = prev
    try:
        for unit in adapter.units(prev):
            with conn.transaction():
                set_tenant(conn, tenant)
                for table, rows in unit.rows.items():
                    read += len(rows)
                    inserted += insert_rows(conn, tenant, table, rows)
                pages += 1
                cursor = unit.cursor
                conn.execute(
                    "UPDATE ops.sync_runs SET cursor=%s, pages=%s, rows_read=%s, rows_inserted=%s, http_retries=%s, http_429=%s "
                    "WHERE run_id=%s",
                    (json.dumps(cursor), pages, read, inserted, adapter.stats.retries, adapter.stats.http_429, run_id))
            if max_units is not None and pages >= max_units:
                break
        else:
            cursor = adapter.finalize(cursor or {})
            status, code = "succeeded", None
        if max_units is not None and pages >= max_units and not (cursor or {}).get("complete"):
            status, code = "succeeded", "paused_max_pages"
    except (HttpError, TransportDisabled, SearchLimitExceeded) as e:
        status, code = "failed", _error_code(e)
    with conn.transaction():
        set_tenant(conn, tenant)
        conn.execute(
            "UPDATE ops.sync_runs SET status=%s, error_code=%s, cursor=%s, http_retries=%s, http_429=%s, finished_at=now() "
            "WHERE run_id=%s",
            (status, code, json.dumps(cursor) if cursor else None, adapter.stats.retries, adapter.stats.http_429, run_id))
    return SyncResult(run_id, status, pages, read, inserted, code, cursor)
