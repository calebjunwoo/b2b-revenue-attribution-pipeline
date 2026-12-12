import Link from "next/link";
import { api } from "@/lib/api";
import type { Kpi, Period } from "@/lib/types";
import { formatValue } from "@/lib/format";
import { MetaBar } from "@/components/MetaBar";
import { DataTable } from "@/components/DataTable";

export const dynamic = "force-dynamic";

interface Component { component: string; drilldown_kpi: string; value: string | null; row_count: number }
interface Drill {
  kpi: Kpi; period: Period; recomputed: string | null; matches_kpi_value: boolean; row_count: number; truncated?: boolean;
  sql: string | null; rows: Record<string, unknown>[]; components: Record<"numerator" | "denominator", Component> | null;
}

export default async function KpiPage({ params, searchParams }:
  { params: Promise<{ name: string }>; searchParams: Promise<{ period?: string }> }) {
  const { name } = await params;
  const { period } = await searchParams;
  const d = await api<Drill>(`/api/v1/kpis/${encodeURIComponent(name)}/drilldown`, { period, limit: "500" });
  const k = d.data.kpi;
  return (
    <>
      <p className="small"><Link href={`/?period=${k.period_label}`}>← Overview {k.period_label}</Link></p>
      <h1>{k.kpi_name} — {k.period_label}</h1>
      <MetaBar meta={d.metadata} extra={<div><dt>sql ref</dt><dd className="mono">{k.sql_ref}</dd></div>} />
      <div className="cards">
        <div className="card"><div className="label">mart.kpi_results</div>
          <div className="value" data-kpi={k.kpi_name} data-value={k.value ?? "null"}>{formatValue(k.value, k.unit, k.currency)}</div></div>
        <div className="card"><div className="label">Recomputed from rows</div>
          <div className="value" data-recomputed={d.data.recomputed ?? "null"}>{formatValue(d.data.recomputed, k.unit, k.currency)}</div></div>
        <div className="card"><div className="label">Match</div>
          <div className={`value ${d.data.matches_kpi_value ? "ok" : "bad"}`} data-match={String(d.data.matches_kpi_value)}>
            {d.data.matches_kpi_value ? "✓ Match" : "✗ Mismatch"}</div></div>
        <div className="card"><div className="label">completeness / join coverage</div>
          <div className="value">{k.completeness} / {k.join_coverage ?? "—"}</div></div>
      </div>
      {d.data.components && (
        <>
          <h2>Numerator / denominator</h2>
          <table className="grid"><thead><tr><th>role</th><th>component</th><th className="num">value</th><th className="num">rows</th></tr></thead>
            <tbody>{(["numerator", "denominator"] as const).map((role) => {
              const c = d.data.components![role];
              return <tr key={role}><td>{role}</td>
                <td><Link href={`/kpi/${c.drilldown_kpi}?period=${k.period_label}`}>{c.component}</Link></td>
                <td className="num" data-component={role} data-value={c.value ?? "null"}>{c.value ?? "—"}</td>
                <td className="num">{c.row_count}</td></tr>;
            })}</tbody></table>
        </>
      )}
      {d.data.sql && (
        <>
          <h2>{d.data.row_count} rows {d.data.truncated ? "(partial)" : ""}</h2>
          <DataTable rows={d.data.rows} rawLink />
          <h2>drilldown SQL</h2>
          <pre className="sql">{d.data.sql}</pre>
        </>
      )}
    </>
  );
}
