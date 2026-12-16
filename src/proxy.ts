// Sends signed-out visitors to /login and refreshes Supabase cookies.
// This is a convenience only: every page and action checks the session itself.
import {legacyStudentDestination,studentOidcRoute} from "./lib/portal/legacy-route";
import { portalRequest } from "./lib/portal/client.ts";
import { createServerClient } from "@supabase/ssr";
import { secureCookies } from "@/lib/secure-cookies";
import { NextResponse, type NextRequest } from "next/server";

const PUBLIC = ["/login", "/forgot-password", "/reset-password", "/auth/callback", "/api/payments/webhook", "/api/portal/status"];

export async function proxy(request: NextRequest) {
  const mode=process.env.DATA_SOURCE??"fastapi";
  if(mode==="fastapi"&&request.nextUrl.pathname==="/shared-student")return NextResponse.redirect(new URL(legacyStudentDestination(request.nextUrl.searchParams.get("view"),request.nextUrl.searchParams.get("id")),request.url));
  if (request.nextUrl.pathname === "/shared-student" || request.nextUrl.pathname.startsWith("/shared-student/")) return NextResponse.next();
  // The real backend is the default. The old sample/Supabase modes run only when DATA_SOURCE asks for them
  // (developer and test use) and never on a Vercel production deployment.
  if (mode === "fastapi") {
    if(studentOidcRoute(request.nextUrl.pathname))return NextResponse.next();
    if(request.nextUrl.pathname.startsWith("/api/") && !request.nextUrl.pathname.startsWith("/api/portal/"))return new NextResponse(null,{status:404});
    if (PUBLIC.includes(request.nextUrl.pathname) || request.cookies.has("portal_student_access")) return NextResponse.next();
    const refresh=request.cookies.get("portal_student_refresh")?.value;
    if(refresh){
      try {
        const upstream=await portalRequest("/auth/refresh",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({refresh_token:refresh})});
        if(upstream.ok){
          const tokens=await upstream.json();
          if(typeof tokens.access_token === "string" && typeof tokens.refresh_token === "string" && tokens.expires_in>0){
            request.cookies.set("portal_student_access",tokens.access_token);
            request.cookies.set("portal_student_refresh",tokens.refresh_token);
            const response=NextResponse.next({request});
            const opts={httpOnly:true,sameSite:"lax" as const,secure:secureCookies(),path:"/"};
            response.cookies.set("portal_student_access",tokens.access_token,{...opts,maxAge:tokens.expires_in});
            response.cookies.set("portal_student_refresh",tokens.refresh_token,{...opts,maxAge:604800});
            return response;
          }
        }
      }catch{ return new NextResponse("The portal is temporarily unavailable. Please try again.",{status:503}); }
    }
    return NextResponse.redirect(new URL("/login", request.url));
  }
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
