export type Unit = "currency" | "count" | "ratio" | "currency_per_count";

export const NULL_TEXT = "—";
export const NULL_TITLE = "NULL: 계산할 수 없음 (0과 다름)";

/** API 는 금액·비율을 정밀도 손실 없이 문자열로 준다. 화면 표시만 여기서 바꾼다. */
export function formatValue(value: string | null, unit: Unit, currency: string | null): string {
  if (value === null || value === undefined) return NULL_TEXT;
  const n = Number(value);
  if (!Number.isFinite(n)) return value;
  if (unit === "currency" || unit === "currency_per_count") {
    return new Intl.NumberFormat("en-AU", { style: "currency", currency: currency ?? "AUD", minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n);
  }
  if (unit === "ratio") return n.toFixed(4);
  return new Intl.NumberFormat("en-AU", { maximumFractionDigits: 2 }).format(n);
}

export function formatRate(value: string | null): string {
  if (value === null || value === undefined) return NULL_TEXT;
  return `${(Number(value) * 100).toFixed(1)}%`;
}

export function short(ts: string | null): string {
  if (!ts) return NULL_TEXT;
  return ts.replace("T", " ").slice(0, 16);
}
