import "server-only";

/** One server-only connection path for existing Student screens and shared screens. */
export function portalBackendUrl(path: string): URL {
  const configured = process.env.PORTAL_BACKEND_URL;
  if (!configured) throw new Error("The portal backend is not configured.");
  let base: URL;
  try { base = new URL(configured); }
  catch { throw new Error("The portal backend address is invalid."); }
  if (base.username || base.password || base.search || base.hash ||
      (base.protocol !== "https:" &&
       (base.protocol !== "http:" || !["127.0.0.1", "localhost", "[::1]"].includes(base.hostname)))) {
    throw new Error("The portal backend requires HTTPS or a loopback HTTP address without embedded credentials.");
  }
  if (!path.startsWith("/") || path.startsWith("//") || path.includes("\\") ||
      path.split(/[/?#]/).some(part => [".", "..", "%2e", "%2e%2e"].includes(part.toLowerCase()))) {
    throw new Error("Invalid portal API path.");
  }
  base.pathname = base.pathname.replace(/\/?$/, "/");
  return new URL("api/v1" + path, base);
}

export function portalRequest(path: string, options: RequestInit = {}): Promise<Response> {
  return fetch(portalBackendUrl(path), {
    ...options,
    redirect: "error",
    cache: "no-store",
    signal: options.signal ?? AbortSignal.timeout(["GET", "HEAD"].includes(options.method??"GET") ? 15000 : 30000),
  }).catch(() => { throw new PortalApiError(503); });
}

export class PortalApiError extends Error {
  constructor(public readonly status: number) {
    super(status === 503 ? "The portal is temporarily unavailable. Please try again." : status === 401 ? "Invalid ID or password." : status === 403 ?
      "You do not have access to this action." : "The portal could not complete this request.");
  }
}

/** API errors never fall back to sample data or reveal upstream connection details. */
export async function portalJson<T>(path: string, token: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("Authorization", "Bearer " + token);
  headers.set("Accept", "application/json");
  const response = await portalRequest(path, {...options, headers});
  if (!response.ok) throw new PortalApiError(response.status);
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}
