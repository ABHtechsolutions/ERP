import "server-only";
import { headers } from "next/headers";
import { isIP } from "node:net";

/** The website's server calls the backend, so the backend cannot see the user's address.
 *  Pass it on in X-Forwarded-For (the backend believes it only when PORTAL_TRUSTED_PROXY_HOPS is set).
 *  Vercel sets x-vercel-forwarded-for itself; elsewhere the last X-Forwarded-For entry is the one a trusted proxy added. */
export async function forwardedClientIp(): Promise<Record<string, string>> {
  let h: Headers;
  try { h = await headers(); } catch { return {}; } // not inside a web request (tests, scripts)
  const last = h.get("x-forwarded-for")?.split(",").map((part) => part.trim()).filter(Boolean).at(-1);
  const ip = (h.get("x-vercel-forwarded-for") ?? h.get("x-real-ip") ?? last ?? "").trim();
  return isIP(ip) ? { "X-Forwarded-For": ip } : {};
}
