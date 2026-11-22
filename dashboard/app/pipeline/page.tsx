import { api } from "@/lib/api";
import { MetaBar } from "@/components/MetaBar";
import { DataTable } from "@/components/DataTable";

export const dynamic = "force-dynamic";

export default async function PipelinePage() {
  const [q, a] = await Promise.all([
    api<Record<string, unknown>[]>("/api/v1/pipeline-quality"),
    api<Record<string, unknown>[]>("/api/v1/attribution", { model: "deterministic_v1" }),
  ]);
  return (
    <>
      <h1>Pipeline Quality</h1>
      <MetaBar meta={q.metadata} />
      <h2>캠페인별 (모든 리드 코호트 합계)</h2>
      <DataTable rows={q.data} columns={["campaign_id", "campaign_name", "leads", "sqls", "sql_rate", "opportunities", "attributed_deals", "won", "lost", "win_rate"]}
        numeric={["leads", "sqls", "sql_rate", "opportunities", "attributed_deals", "won", "lost", "win_rate"]} />
      <h2>신규 deal 귀속 분포 (model = {a.metadata.model})</h2>
      <DataTable rows={a.data} numeric={["deals", "won_deals", "won_revenue_base"]} />
      <p className="small muted">귀속은 인과 효과가 아닙니다. 기간 한계: 데이터 마감({a.metadata.last_refreshed_at?.slice(0, 10)}) 이후에 닫힐 deal 은 아직 open 입니다.</p>
    </>
  );
}
