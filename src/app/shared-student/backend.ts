import "server-only";

export const sessionPath = "/shared-student";
export const sessionCookie = "erp_student_access";
export const enabled = () => Boolean(process.env.PORTAL_BACKEND_URL);

export function backendRequest(path: string, options: RequestInit = {}) {
  const base = new URL(process.env.PORTAL_BACKEND_URL ?? "");
  if (
    base.protocol !== "https:" &&
    (base.protocol !== "http:" || !["127.0.0.1", "localhost", "[::1]"].includes(base.hostname))
  ) {
    throw new Error("The shared backend requires HTTPS or a loopback HTTP address.");
  }
  // Relative URL so a path prefix on the bound service URL is kept (an absolute "/api/v1" would drop it).
  base.pathname = base.pathname.replace(/\/?$/, "/");
  return fetch(new URL("api/v1" + path, base), {
    ...options, redirect: "error", cache: "no-store", signal: AbortSignal.timeout(5000),
  });
}

export const recordId = (id?: string) => Boolean(id && /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id));
