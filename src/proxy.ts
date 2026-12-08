// Sends signed-out visitors to /login and refreshes Supabase cookies.
// This is a convenience only: every page and action checks the session itself.
import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

const PUBLIC = ["/login", "/forgot-password", "/reset-password", "/auth/callback", "/api/payments/webhook"];

export async function proxy(request: NextRequest) {
  if (request.nextUrl.pathname === "/shared-student") return NextResponse.next();
  const isPublic = PUBLIC.includes(request.nextUrl.pathname);
  let response = NextResponse.next({ request });
  let signedIn: boolean;
  const { SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY } = process.env;
  if (process.env.DATA_SOURCE === "supabase" && SUPABASE_URL && SUPABASE_PUBLISHABLE_KEY) {
    const client = createServerClient(SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, {
      cookies: {
        getAll: () => request.cookies.getAll(),
        setAll: (list) => {
          list.forEach(({ name, value }) => request.cookies.set(name, value));
          response = NextResponse.next({ request });
          list.forEach(({ name, value, options }) => response.cookies.set(name, value, { ...options, httpOnly: true }));
        },
      },
    });
    signedIn = Boolean((await client.auth.getUser()).data.user);
  } else {
    signedIn = request.cookies.has("sp_session");
  }
  if (signedIn || isPublic) return response;
  return NextResponse.redirect(new URL("/login", request.url));
}

export const config = { matcher: ["/((?!_next/static|_next/image|favicon.ico|icon.svg|icons/).*)"] };
