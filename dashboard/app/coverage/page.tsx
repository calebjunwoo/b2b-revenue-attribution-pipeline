import Link from "next/link";
import { api } from "@/lib/api";
import { formatRate } from "@/lib/format";
import { MetaBar } from "@/components/MetaBar";
import { DataTable } from "@/components/DataTable";

export const dynamic = "force-dynamic";

interface Cov { entity_type: string; metric: string; numerator: number; denominator: number; rate: string | null }
interface Pool { entity_type: string; reason: string; n: number }
interface Match { total: number; items: Record<string, unknown>[] }

export default async function CoveragePage({ searchParams }: { searchParams: Promise<{ status?: string; entity?: string }> }) {
  const sp = await searchParams;
  const status = ["unknown", "conflicted"].includes(sp.status ?? "") ? sp.status! : "conflicted";
  const entity = ["person", "deal"].includes(sp.entity ?? "") ? sp.entity! : "person";
  const [c, m] = await Promise.all([
    api<{ coverage: Cov[]; unmatched_by_reason: Pool[] }>("/api/v1/match-coverage"),
    api<Match>("/api/v1/identity-matches", { status, entity, limit: "50" }),
  ]);
  return (
    <>
      <h1>Match Coverage</h1>
      <MetaBar meta={c.metadata} />
      <div className="cards">
        {c.data.coverage.filter((x) => x.entity_type === "person").map((x) => (
          <div className="card" key={x.metric}><div className="label">person · {x.metric}</div>
            <div className="value" data-coverage={x.metric}>{formatRate(x.rate)}</div>
            <div className="small muted">{x.numerator} / {x.denominator}</div></div>
        ))}
      </div>
      <h2>deal · contact</h2>
      <DataTable rows={c.data.coverage.filter((x) => x.entity_type !== "person") as never} numeric={["numerator", "denominator", "rate"]} />
      <h2>Unmatched pool — by reason</h2>
      <DataTable rows={c.data.unmatched_by_reason as never} numeric={["n"]} />
      <h2>Unmatched records — {entity} / {status} ({m.data.items.length} of {m.data.total})</h2>
      <nav className="periods">
        {["person", "deal"].flatMap((e) => ["conflicted", "unknown"].map((s) => (
          <Link key={e + s} prefetch={false} href={`/coverage?entity=${e}&status=${s}`}
            aria-current={e === entity && s === status ? "page" : undefined}>{e} · {s}</Link>)))}
      </nav>
      <DataTable rows={m.data.items} columns={["entity_id", "status", "confidence_level", "reason", "evidence"]} />
    </>
  );
}
