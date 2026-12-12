import Link from "next/link";
export default function NotFound() {
  return <div><h1>Not found</h1><p className="muted">This KPI, period or record does not exist for this tenant.</p><Link href="/">Back to overview</Link></div>;
}
