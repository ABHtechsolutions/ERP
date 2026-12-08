import { cookies } from "next/headers";
import { backendRequest, enabled, recordId, sessionCookie } from "../backend";

export async function GET(request: Request) {
  const headers = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" };
  if (!enabled()) return new Response(null, { status: 404, headers });
  const token = (await cookies()).get(sessionCookie)?.value;
  if (!token) return new Response(null, { status: 401, headers });
  const params = new URL(request.url).searchParams;
  const id = params.get("id") ?? undefined;
  const [kind, offering, lesson, extra] = (params.get("file") ?? "").split(":");
  const scoped = !extra && kind === "material" && recordId(id) && recordId(offering) && recordId(lesson);
  let path: string | undefined;
  if (scoped) path = `/courses/${offering}/lessons/${lesson}/materials/${id}`;
  if (!offering && recordId(id)) {
    if (kind === "hall-ticket") path = `/exams/${id}/hall-ticket`;
    if (kind === "marksheet") path = `/results/${id}/marksheet`;
    if (kind === "receipt") path = `/fees/receipts/${id}`;
    if (kind === "notice") path = `/announcements/${id}/attachment`;
    if (kind === "certificate") path = `/documents/${id}/download?issued=true`;
  }
  if (!offering && !id) {
    if (kind === "transcript") path = "/results/transcript";
    if (kind === "fee-structure") path = "/fees/structure";
  }
  if (!path) return new Response(null, { status: 404, headers });
  const upstream = await backendRequest("/me" + path, { headers: { Authorization: "Bearer " + token } }).catch(() => null);
  if (!upstream?.ok) return new Response(null, { status: upstream?.status ?? 502, headers });
  return new Response(upstream.body, { headers: {
    ...headers,
    "Content-Type": "application/octet-stream",
    "Content-Disposition": upstream.headers.get("Content-Disposition")?.startsWith("attachment")
      ? upstream.headers.get("Content-Disposition")! : "attachment",
  } });
}
