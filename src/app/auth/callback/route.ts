// Supabase password reset emails land here, then continue to the new-password screen.
import { NextResponse, type NextRequest } from "next/server";
import { exchangeCode } from "@/lib/auth";
import { isSupabase } from "@/lib/data";

export async function GET(request: NextRequest) {
  const code = request.nextUrl.searchParams.get("code");
  const ok = isSupabase() && code ? await exchangeCode(code) : false;
  return NextResponse.redirect(new URL(ok ? "/reset-password" : "/forgot-password", request.url));
}
