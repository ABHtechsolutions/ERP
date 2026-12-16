import { NextResponse } from "next/server";
import { cookies } from "next/headers";
import { portalRequest } from "@/lib/portal/client";
import { secureCookies } from "@/lib/secure-cookies";

export const dynamic = "force-dynamic";

/** Swaps an expired access cookie for a fresh one using the refresh cookie, then returns to the page.
 *  This runs as a normal server route, not in middleware, because the backend address is not available in middleware on Vercel. */
function safeNext(value: string | null): string {
  if (!value || !value.startsWith("/") || value.startsWith("//") || value.includes("\\")) return "/";
  if (value.startsWith("/api/") && !(value.startsWith("/api/portal/") && !value.startsWith("/api/portal/refresh"))) return "/";
  return value;
}

export async function GET(request: Request) {
  const url = new URL(request.url);
  const back = new URL(safeNext(url.searchParams.get("next")), url);
  const refresh = (await cookies()).get("portal_student_refresh")?.value;
  const signIn = () => {
    const response = NextResponse.redirect(new URL("/login", url));
    response.cookies.delete("portal_student_access");
    response.cookies.delete("portal_student_refresh");
    return response;
  };
  if (!refresh) return signIn();
  let upstream: Response;
  try {
    upstream = await portalRequest("/auth/refresh", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: refresh }),
    });
  } catch {
    return new NextResponse("The portal is temporarily unavailable. Please try again.", { status: 503 });
  }
  if (upstream.status >= 500) return new NextResponse("The portal is temporarily unavailable. Please try again.", { status: 503 });
  if (!upstream.ok) return signIn();
  const tokens = await upstream.json().catch(() => null) as { access_token?: unknown; refresh_token?: unknown; expires_in?: unknown } | null;
  if (!tokens || typeof tokens.access_token !== "string" || typeof tokens.refresh_token !== "string" ||
      typeof tokens.expires_in !== "number" || tokens.expires_in <= 0) return signIn();
  const response = NextResponse.redirect(back);
  const options = { httpOnly: true, sameSite: "lax" as const, secure: secureCookies(), path: "/" };
  response.cookies.set("portal_student_access", tokens.access_token, { ...options, maxAge: tokens.expires_in });
  response.cookies.set("portal_student_refresh", tokens.refresh_token, { ...options, maxAge: 604800 });
  response.headers.set("Cache-Control", "no-store");
  return response;
}
