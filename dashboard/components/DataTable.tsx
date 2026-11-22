import Link from "next/link";

type Row = Record<string, unknown>;

function cell(v: unknown): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

/** 범용 표. rawLink 가 있으면 각 행의 raw_table/raw_id 로 원본 레코드 화면에 연결. */
export function DataTable({ rows, columns, rawLink = false, numeric = [] }:
  { rows: Row[]; columns?: string[]; rawLink?: boolean; numeric?: string[] }) {
  if (rows.length === 0) return <p className="muted">(행 없음)</p>;
  const cols = columns ?? Object.keys(rows[0]).filter((c) => !["raw_table", "raw_id", "raw_snapshot"].includes(c));
  return (
    <div className="scroll">
      <table className="grid">
        <thead><tr>{cols.map((c) => <th key={c} className={numeric.includes(c) ? "num" : ""}>{c}</th>)}{rawLink && <th>raw</th>}</tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {cols.map((c) => <td key={c} className={numeric.includes(c) ? "num" : "small"}>{cell(r[c])}</td>)}
              {rawLink && r.raw_table ? (
                <td className="small">
                  <Link prefetch={false} href={`/raw?table=${String(r.raw_table).replace("raw.", "")}&id=${encodeURIComponent(String(r.raw_id))}`}>
                    {String(r.raw_table)}
                  </Link>
                </td>
              ) : rawLink ? <td /> : null}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
