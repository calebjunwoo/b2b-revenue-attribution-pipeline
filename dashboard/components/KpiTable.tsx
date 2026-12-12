import Link from "next/link";
import type { Kpi } from "@/lib/types";
import { formatValue, NULL_TITLE } from "@/lib/format";

/** The 20 KPIs. data-value keeps the raw API string so the SQL = API = UI test can compare it. */
export function KpiTable({ kpis, period }: { kpis: Kpi[]; period: string }) {
  return (
    <div className="scroll">
    <table className="grid kpis">
      <thead>
        <tr>
          <th>#</th><th>KPI</th><th className="num">value</th><th>date basis</th><th>source</th>
          <th className="num">completeness</th><th className="num">join coverage</th><th>warnings</th>
        </tr>
      </thead>
      <tbody>
        {kpis.map((k) => (
          <tr key={k.kpi_name} data-kpi-row={k.kpi_name}>
            <td className="muted">{k.kpi_order}</td>
            <td>
              <Link href={`/kpi/${k.kpi_name}?period=${period}`} prefetch={false}>{k.kpi_name}</Link>
              {k.model && <span className="tag">{k.model}</span>}
            </td>
            <td className="num strong" data-kpi={k.kpi_name} data-value={k.value ?? "null"}
                title={k.value === null ? NULL_TITLE : `${k.value} ${k.unit}`}>
              {formatValue(k.value, k.unit, k.currency)}
            </td>
            <td className="mono small">{k.date_basis}</td>
            <td className="small">{k.source_systems.join(", ")}</td>
            <td className={`num ${Number(k.completeness) < 1 ? "warn" : ""}`}>{k.completeness}</td>
            <td className="num">{k.join_coverage ?? "—"}</td>
            <td className="small">{k.warnings.join(" · ")}</td>
          </tr>
        ))}
      </tbody>
    </table>
    </div>
  );
}
