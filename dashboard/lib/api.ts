import "server-only";
import { notFound } from "next/navigation";
import type { Envelope } from "./types";

// Runs on the server only. The token is never sent to the browser (not NEXT_PUBLIC_).
const API = process.env.RIE_API_URL ?? "http://127.0.0.1:8800";

function token(): string {
  const t = process.env.RIE_DASHBOARD_TOKEN;
  if (t) return t;
  if (process.env.NODE_ENV === "production") throw new Error("RIE_DASHBOARD_TOKEN is required in production");
  return "dev-analyst-tenant1"; // development token for synthetic data only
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
