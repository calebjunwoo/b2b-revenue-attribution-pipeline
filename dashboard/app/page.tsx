import { api, exportUrl } from "@/lib/api";
import type { Overview, Period } from "@/lib/types";
import { KpiTable } from "@/components/KpiTable";
import { MetaBar } from "@/components/MetaBar";
import { PeriodPicker } from "@/components/PeriodPicker";

export const dynamic = "force-dynamic";

export default async function OverviewPage({ searchParams }: { searchParams: Promise<{ period?: string }> }) {
  const { period } = await searchParams;
  const [ov, ps] = await Promise.all([api<Overview>("/api/v1/metrics/overview", { period }), api<Period[]>("/api/v1/periods")]);
  const p = ov.data.period;
  return (
    <>
      <h1>Overview — {p.period_label} <span className="muted small">({p.period_start} ~ {p.period_end}{p.is_partial ? ", partial" : ""})</span></h1>
      <PeriodPicker periods={ps.data} current={p.period_label} base="/" />
      <MetaBar meta={ov.metadata} />
      <div className="actions">
        <a href={exportUrl("csv", p.period_label)}>Export CSV</a>
        <a href={exportUrl("md", p.period_label)}>Export Markdown</a>
      </div>
      <KpiTable kpis={ov.data.kpis} period={p.period_label} />
      <p className="small muted">값을 누르면 계산에 쓰인 행과 원본 레코드까지 볼 수 있습니다. — 는 NULL(계산 불가)이며 0이 아닙니다.</p>
    </>
  );
}
