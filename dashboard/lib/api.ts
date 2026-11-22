import "server-only";
import { notFound } from "next/navigation";
import type { Envelope } from "./types";

// 서버에서만 실행된다. 토큰은 브라우저로 보내지 않는다(NEXT_PUBLIC_ 아님).
const API = process.env.RIE_API_URL ?? "http://127.0.0.1:8800";

function token(): string {
  const t = process.env.RIE_DASHBOARD_TOKEN;
  if (t) return t;
  if (process.env.NODE_ENV === "production") throw new Error("RIE_DASHBOARD_TOKEN is required in production");
  return "dev-analyst-tenant1"; // 합성 데이터 전용 개발 토큰
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function api<T>(path: string, params: Record<string, string | undefined> = {}): Promise<Envelope<T>> {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined) as [string, string][]).toString();
  const res = await fetch(`${API}${path}${qs ? `?${qs}` : ""}`, {
    headers: { Authorization: `Bearer ${token()}` },
    cache: "no-store",
  });
  if (res.status === 404) notFound();
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail ?? detail; } catch { /* ignore */ }
    throw new ApiError(res.status, `${res.status} ${detail}`);
  }
  return res.json() as Promise<Envelope<T>>;
}

export const exportUrl = (format: "csv" | "md", period: string) => `/export/${format}?period=${encodeURIComponent(period)}`;
