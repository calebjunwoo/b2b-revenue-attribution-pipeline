import Link from "next/link";
import type { Period } from "@/lib/types";

export function PeriodPicker({ periods, current, base }: { periods: Period[]; current: string; base: string }) {
  return (
    <nav className="periods" aria-label="period">
      {periods.map((p) => (
        <Link key={p.period_label} prefetch={false} href={`${base}?period=${p.period_label}`}
              aria-current={p.period_label === current ? "page" : undefined}>
          {p.period_label}{p.is_partial ? "*" : ""}
        </Link>
      ))}
      <span className="muted small">* partial</span>
    </nav>
  );
}
