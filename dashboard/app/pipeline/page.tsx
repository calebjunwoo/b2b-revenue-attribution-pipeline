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
      <h2>By campaign (all lead cohorts combined)</h2>
      <DataTable rows={q.data} columns={["campaign_id", "campaign_name", "leads", "sqls", "sql_rate", "opportunities", "attributed_deals", "won", "lost", "win_rate"]}
        numeric={["leads", "sqls", "sql_rate", "opportunities", "attributed_deals", "won", "lost", "win_rate"]} />
      <h2>New deal attribution (model = {a.metadata.model})</h2>
      <DataTable rows={a.data} numeric={["deals", "won_deals", "won_revenue_base"]} />
      <p className="small muted">Attribution is not a causal effect. Period limit: deals that close after the data cutoff ({a.metadata.last_refreshed_at?.slice(0, 10)}) are still open.</p>
    </>
  );
}
