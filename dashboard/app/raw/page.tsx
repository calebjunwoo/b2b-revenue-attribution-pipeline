import Link from "next/link";
import { api } from "@/lib/api";
import { MetaBar } from "@/components/MetaBar";

export const dynamic = "force-dynamic";

export default async function RawPage({ searchParams }: { searchParams: Promise<{ table?: string; id?: string }> }) {
  const { table, id } = await searchParams;
  if (!table || !id) return <p>table 과 id 가 필요합니다.</p>;
  const r = await api<unknown>("/api/v1/raw-records", { table, id });
  return (
    <>
      <p className="small"><Link href="/">← Overview</Link></p>
      <h1>원본 레코드 — raw.{table} / {id}</h1>
      <MetaBar meta={r.metadata} />
      <p className="small muted">이메일·클릭 ID 는 해시로 가려져 있습니다. 이 조회는 감사 로그(ops.audit_events)에 기록됩니다.</p>
      <pre className="sql">{JSON.stringify(r.data, null, 2)}</pre>
    </>
  );
}
