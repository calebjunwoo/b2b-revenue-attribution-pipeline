import type { Metadata } from "@/lib/types";
import { short } from "@/lib/format";

/** Top of every page: the basis of the numbers (date_basis), sources, currency, time zone, model, refresh time and warnings. */
export function MetaBar({ meta, extra }: { meta: Metadata; extra?: React.ReactNode }) {
  return (
    <section className="meta" aria-label="data basis">
      <dl>
        <div><dt>date basis</dt><dd data-meta="date_basis">{meta.date_basis}</dd></div>
        <div><dt>source</dt><dd data-meta="source_systems">{meta.source_systems.join(", ") || "—"}</dd></div>
        <div><dt>currency · timezone</dt><dd>{meta.currency} · {meta.timezone}</dd></div>
        <div><dt>model</dt><dd>{meta.model ?? "—"}</dd></div>
        <div><dt>join coverage</dt><dd>{meta.join_coverage ?? "—"}</dd></div>
        <div><dt>last refreshed</dt><dd data-meta="last_refreshed_at">{short(meta.last_refreshed_at)}</dd></div>
        {extra}
      </dl>
      {meta.warnings.length > 0 && (
        <ul className="warnings" aria-label="warnings">
          {meta.warnings.map((w) => <li key={w} className={w.startsWith("synthetic") ? "warn-strong" : ""}>{w}</li>)}
        </ul>
      )}
    </section>
  );
}
