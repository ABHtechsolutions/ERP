import { portalBackendUrl } from "@/lib/portal/client";

export const dynamic = "force-dynamic";

/** Open /api/portal/status in a browser to see whether this site can reach its backend and database.
 *  Reports only settings-present flags and HTTP status numbers: no secrets, no addresses, no credentials sent. */
export async function GET() {
  const out: Record<string, unknown> = {
    dataSource: process.env.DATA_SOURCE ?? "fastapi (default)",
    institutionSet: Boolean(process.env.PORTAL_INSTITUTION),
    backendUrlSet: Boolean(process.env.PORTAL_BACKEND_URL),
  };
  try {
    const login = portalBackendUrl("/auth/login");
    const health = new URL("../../../health", login);
    const get = await fetch(health, { cache: "no-store", redirect: "error", signal: AbortSignal.timeout(8000) });
    out.backendHealthStatus = get.status; // 200 = backend up and database reachable
    out.backendHealthBody = (await get.text()).replace(/\s+/g, " ").slice(0, 120);
    // An empty sign-in request: 422 means the sign-in route exists; 404 means the address or routing is wrong.
    const probe = await fetch(login, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
      cache: "no-store", redirect: "error", signal: AbortSignal.timeout(8000),
    });
    out.signInRouteStatus = probe.status;
  } catch (error) {
    out.backendReachable = false;
    out.error = error instanceof Error ? error.message.slice(0, 120) : "unknown";
  }
  return Response.json(out, { headers: { "Cache-Control": "no-store" } });
}
