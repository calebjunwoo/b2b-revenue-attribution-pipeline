import Link from "next/link";
import { api } from "@/lib/api";
import type { Period } from "@/lib/types";
import { MetaBar } from "@/components/MetaBar";
import { DataTable } from "@/components/DataTable";

export const dynamic = "force-dynamic";
const GROUPS = ["channel", "campaign", "confidence"] as const;

export default async function FunnelPage({ searchParams }: { searchParams: Promise<{ cohort?: string; group_by?: string }> }) {
  const sp = await searchParams;
  const group = GROUPS.includes(sp.group_by as never) ? sp.group_by! : "channel";
  const ps = await api<Period[]>("/api/v1/periods");
  const cohort = sp.cohort ?? ps.data.filter((p) => !p.is_partial).at(-1)?.period_label;
  const f = await api<Record<string, unknown>[]>("/api/v1/funnel", { cohort, group_by: group });
  return (
    <>
      <h1>Source / Campaign Funnel — lead cohort {cohort}</h1>
      <nav className="periods">
        {ps.data.map((p) => <Link key={p.period_label} prefetch={false} href={`/funnel?cohort=${p.period_label}&group_by=${group}`}
          aria-current={p.period_label === cohort ? "page" : undefined}>{p.period_label}</Link>)}
        <span className="muted">group by:</span>
        {GROUPS.map((g) => <Link key={g} prefetch={false} href={`/funnel?cohort=${cohort}&group_by=${g}`} aria-current={g === group ? "page" : undefined}>{g}</Link>)}
      </nav>
      <MetaBar meta={f.metadata} />
      <DataTable rows={f.data} columns={["group_key", "leads", "mqls", "sqls", "opportunities", "won_deals", "won_revenue_base"]}
        numeric={["leads", "mqls", "sqls", "opportunities", "won_deals", "won_revenue_base"]} />
      <p className="small muted">(none) = no evidence to settle the campaign or channel (aggregate_only, unknown, conflicted), or a non-ad channel. Stage counts are people who reached the stage by the data cutoff.</p>
    </>
  );
}
