import { api } from "@/lib/api";
import { MetaBar } from "@/components/MetaBar";
import { DataTable } from "@/components/DataTable";

export const dynamic = "force-dynamic";

interface Health {
  checks: Record<string, unknown>[]; sync_runs: Record<string, unknown>[]; null_rates: Record<string, unknown>[];
  duplicates: { t: string; duplicates: number }[]; reconciliation: { check: string; raw_value: string; mart_value: string; matches: boolean }[];
  freshness: Record<string, unknown>[];
}

export default async function HealthPage() {
  const [h, c] = await Promise.all([api<Health>("/api/v1/data-quality"), api<Record<string, unknown>[]>("/api/v1/health/connections")]);
  const dupTotal = h.data.duplicates.reduce((s, d) => s + Number(d.duplicates), 0);
  const reconOk = h.data.reconciliation.every((r) => r.matches);
  return (
    <>
      <h1>Data Health</h1>
      <MetaBar meta={h.metadata} extra={<div><dt>freshness SLA</dt><dd>{String(h.metadata.freshness_sla_hours)}h</dd></div>} />
      <div className="cards">
        <div className="card"><div className="label">Duplicate keys (staging/mart)</div><div className={`value ${dupTotal ? "bad" : "ok"}`} data-health="duplicates">{dupTotal}</div></div>
        <div className="card"><div className="label">Source ↔ mart reconciliation</div><div className={`value ${reconOk ? "ok" : "bad"}`} data-health="reconciliation">{reconOk ? "Match" : "Differences"}</div></div>
        <div className="card"><div className="label">Quality warnings</div><div className="value" data-health="warn-checks">{h.data.checks.filter((x) => x.severity !== "info" && Number(x.failure_count) > 0).length}</div></div>
        <div className="card"><div className="label">Recent failed syncs</div><div className="value" data-health="failed-syncs">{h.data.sync_runs.filter((s) => s.status === "failed").length}</div></div>
      </div>
      <h2>Connections</h2>
      <DataTable rows={c.data} columns={["provider", "external_account_id", "status", "scope", "last_sync_status", "last_sync_finished_at", "last_error_code", "last_http_429"]} />
      <h2>Recent syncs (by source)</h2>
      <DataTable rows={h.data.sync_runs} numeric={["rows_read", "rows_inserted", "pages", "http_retries", "http_429"]} />
      <h2>Source total reconciliation</h2>
      <DataTable rows={h.data.reconciliation as never} numeric={["raw_value", "mart_value"]} />
      <h2>NULL rates</h2>
      <DataTable rows={h.data.null_rates} numeric={["n", "total"]} />
      <h2>Duplicates</h2>
      <DataTable rows={h.data.duplicates as never} numeric={["duplicates"]} />
      <h2>Freshness (last fetched)</h2>
      <DataTable rows={h.data.freshness} />
      <h2>Quality checks</h2>
      <DataTable rows={h.data.checks} columns={["check_type", "check_name", "failure_count", "severity", "sample_refs", "run_id"]} numeric={["failure_count"]} />
    </>
  );
}
