// Sends signed-out visitors to /login and refreshes Supabase cookies.
// This is a convenience only: every page and action checks the session itself.
import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

const PUBLIC = ["/login", "/forgot-password", "/reset-password", "/auth/callback", "/api/payments/webhook"];

export async function proxy(request: NextRequest) {
  if (request.nextUrl.pathname === "/shared-student" || request.nextUrl.pathname.startsWith("/shared-student/")) return NextResponse.next();
  // The real backend is the default. The old sample/Supabase modes run only when DATA_SOURCE asks for them
  // (developer and test use) and never on a Vercel production deployment.
  const legacy = ["sample", "supabase"].includes(process.env.DATA_SOURCE ?? "") && process.env.VERCEL_ENV !== "production";
  if (!legacy) {
    if (!["GET", "HEAD"].includes(request.method)) return new NextResponse(null, { status: 404 });
    const path = request.nextUrl.pathname;
    if (path.startsWith("/api/") || path.startsWith("/auth/")) return new NextResponse(null, { status: 404 });
    const mapped: Record<string, string> = {
      "/": "dashboard", "/assignments": "assignments", "/academics": "courses", "/academics/courses": "courses",
      "/academics/quizzes": "quizzes", "/academics/attendance": "attendance", "/academics/timetable": "timetable",
      "/academics/calendar": "timetable", "/academics/exams": "exams", "/academics/exams/hall-ticket": "exams",
      "/academics/results": "results", "/academics/notices": "notices", "/fees": "fees", "/notifications": "notifications",
      "/more/hostel": "logistics", "/more/transport": "logistics", "/more/requests": "leave",
      "/more/help": "support", "/more/documents": "documents", "/more/profile": "profile",
      "/more/library": "library", "/more/placements": "placements", "/more/alumni": "alumni",
      "/more/alumni/transcript": "results", "/more/messages": "chat",
    };
    const detail = path.match(/^\/(assignments|academics\/courses|more\/messages)\/([0-9a-f-]{36})$/i);
    const target = new URL("/shared-student", request.url);
    const view = detail ? (detail[1] === "assignments" ? "assignments" : detail[1] === "more/messages" ? "chat" : "courses") : mapped[path];
    if (view) target.searchParams.set("view", view);
    else if (path !== "/login") target.searchParams.set("unavailable", "1");
    if (detail) target.searchParams.set("id", detail[2]);
    const query = request.nextUrl.searchParams.get("q");
    if (view === "library" && query) target.searchParams.set("q", query.slice(0, 80));
    return NextResponse.redirect(target);
  }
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
