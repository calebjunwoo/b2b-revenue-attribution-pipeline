import Link from "next/link";
import { api } from "@/lib/api";
import { MetaBar } from "@/components/MetaBar";

export const dynamic = "force-dynamic";

export default async function RawPage({ searchParams }: { searchParams: Promise<{ table?: string; id?: string }> }) {
  const { table, id } = await searchParams;
  if (!table || !id) return <p>table and id are required.</p>;
  const r = await api<unknown>("/api/v1/raw-records", { table, id });
  return (
    <>
      <p className="small"><Link href="/">← Overview</Link></p>
      <h1>Source record — raw.{table} / {id}</h1>
      <MetaBar meta={r.metadata} />
      <p className="small muted">Emails and click IDs are masked as hashes. This lookup is recorded in the audit log (ops.audit_events).</p>
      <pre className="sql">{JSON.stringify(r.data, null, 2)}</pre>
    </>
  );
}
