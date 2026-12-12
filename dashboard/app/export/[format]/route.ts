// The browser never gets the token: the server fetches the API export and passes it on.
const API = process.env.RIE_API_URL ?? "http://127.0.0.1:8800";

export async function GET(req: Request, { params }: { params: Promise<{ format: string }> }) {
  const { format } = await params;
  if (format !== "csv" && format !== "md") return new Response("bad format", { status: 400 });
  const period = new URL(req.url).searchParams.get("period") ?? "";
  if (period && !/^\d{4}-\d{2}$/.test(period)) return new Response("bad period", { status: 400 });
  const token = process.env.RIE_DASHBOARD_TOKEN ?? (process.env.NODE_ENV === "production" ? "" : "dev-analyst-tenant1");
  const res = await fetch(`${API}/api/v1/reports/export?format=${format}${period ? `&period=${period}` : ""}`,
    { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
  return new Response(res.body, {
    status: res.status,
    headers: { "Content-Type": res.headers.get("Content-Type") ?? "text/plain",
      "Content-Disposition": res.headers.get("Content-Disposition") ?? "attachment", "Cache-Control": "no-store" },
  });
}
