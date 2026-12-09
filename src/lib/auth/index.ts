import "server-only";
import { fastapiContext, fastapiSignIn, fastapiSignOut, fastapiChangePassword } from "../portal/session.ts";
import { dataMode, assertLegacyDataAccess } from "../data/mode.ts";
import { createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { createServerClient } from "@supabase/ssr";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";
import type { Row } from "../schema.ts";
import { sign, signatureMatches } from "../domain/money.ts";
import { isSupabase, sampleStudentDb, systemDb } from "../data/index.ts";
import { hashPassword, readAuth, writeAuth } from "../data/sample.ts";
import { env, supabaseDb } from "../data/supabase.ts";
import { find, type Reader } from "../data/types.ts";

export const SESSION_COOKIE = "sp_session";
const SESSION_SECONDS = 60 * 60 * 8;
const secureCookies = () => (process.env.APP_URL ?? "").startsWith("https://");

async function supabaseSession() {
  const store = await cookies();
  return createServerClient(env("SUPABASE_URL"), env("SUPABASE_PUBLISHABLE_KEY"), {
    cookies: {
      getAll: () => store.getAll(),
      setAll: (list) => {
        try { list.forEach(({ name, value, options }) => store.set(name, value, { ...options, httpOnly: true })); }
        catch { /* Server components cannot set cookies; proxy.ts refreshes them. */ }
      },
    },
  });
}

const secret = () => (isSupabase() ? env("SESSION_SECRET") : process.env.SESSION_SECRET || readAuth().secret);
// Supabase mode: proof that this browser arrived through a password reset email.
const RECOVERY_COOKIE = "sp_recovery";
// Part of the password hash is signed into the session, so changing the password ends old sessions.
const version = (hash: string) => hash.slice(-12);

function verifyPassword(password: string, stored: string) {
  const [salt] = stored.split(":");
  return timingSafeEqual(Buffer.from(hashPassword(password, salt)), Buffer.from(stored));
}

async function startSampleSession(studentId: string) {
  const body = Buffer.from(JSON.stringify({ id: studentId, v: version(readAuth().passwords[studentId]), exp: Date.now() + SESSION_SECONDS * 1000 })).toString("base64url");
  (await cookies()).set(SESSION_COOKIE, `${body}.${sign(secret(), body)}`, {
    httpOnly: true, sameSite: "lax", secure: secureCookies(), path: "/", maxAge: SESSION_SECONDS,
  });
}

async function sampleStudentId(): Promise<string | null> {
  const [body, signature] = ((await cookies()).get(SESSION_COOKIE)?.value ?? "").split(".");
  if (!body || !signature || !signatureMatches(secret(), body, signature)) return null;
  const session = JSON.parse(Buffer.from(body, "base64url").toString()) as { id: string; v: string; exp: number };
  const hash = readAuth().passwords[session.id];
  return session.exp > Date.now() && hash && version(hash) === session.v ? session.id : null;
}

export type Context = { student: Row<"students">; db: Reader; institution?:string };

/** The signed-in student and a database handle limited to their records. */
export const getContext = cache(async (): Promise<Context | null> => {
  if (dataMode() === "fastapi") return fastapiContext();
  if (dataMode() === "shared") return null;
  let id: string | null;
  let db: Reader;
  if (isSupabase()) {
    const client = await supabaseSession();
    id = (await client.auth.getUser()).data.user?.id ?? null;
    db = supabaseDb(client);
  } else {
    id = await sampleStudentId();
    db = sampleStudentDb(id ?? "");
  }
  if (!id) return null;
  const student = await find(db, "students", { id });
  return student ? { student, db } : null;
});

export async function requireStudent(): Promise<Context> {
  return (await getContext()) ?? redirect("/login");
}

const attempts = new Map<string, { count: number; until: number }>();

export async function signIn(collegeId: string, password: string): Promise<string | null> {
  if (dataMode() === "fastapi") return fastapiSignIn(collegeId, password);
  const key = collegeId.trim().toUpperCase();
  const entry = attempts.get(key);
  if (entry && entry.count >= 5 && entry.until > Date.now()) return "Too many attempts. Try again in 5 minutes.";
  const fail = () => {
    const count = entry && entry.until > Date.now() ? entry.count + 1 : 1;
    attempts.set(key, { count, until: Date.now() + 5 * 60_000 });
    return "College ID or password is incorrect.";
  };
  const student = await find(systemDb(), "students", { college_id: key });
  if (!student) return fail();
  if (isSupabase()) {
    const { error } = await (await supabaseSession()).auth.signInWithPassword({ email: student.email, password });
    if (error) return fail();
  } else {
    const stored = readAuth().passwords[student.id];
    if (!stored || !verifyPassword(password, stored)) return fail();
    await startSampleSession(student.id);
  }
  attempts.delete(key);
  return null;
}

export async function signOut() {
  if (dataMode() === "fastapi") return fastapiSignOut();
  assertLegacyDataAccess();
  if (isSupabase()) await (await supabaseSession()).auth.signOut();
  (await cookies()).delete(SESSION_COOKIE);
}

const tokenHash = (token: string) => createHash("sha256").update(token).digest("hex");
const appUrl = () => process.env.APP_URL || "http://localhost:3000";

/** Always succeeds from the caller's point of view, so it does not reveal which IDs exist. */
export async function requestPasswordReset(collegeId: string) {
  const student = await find(systemDb(), "students", { college_id: collegeId.trim().toUpperCase() });
  if (!student) return;
  if (isSupabase()) {
    await (await supabaseSession()).auth.resetPasswordForEmail(student.email, { redirectTo: `${appUrl()}/auth/callback` });
    return;
  }
  const token = randomBytes(24).toString("base64url");
  const auth = readAuth();
  auth.resets = [...auth.resets.filter((r) => r.studentId !== student.id && r.expires > Date.now()),
    { tokenHash: tokenHash(token), studentId: student.id, expires: Date.now() + 30 * 60_000 }];
  writeAuth(auth);
  // Sample mode sends no email: the link is printed in the terminal running the app.
  console.log(`\n[sample mode] Password reset link for ${student.college_id}:\n${appUrl()}/reset-password?token=${token}\n`);
}

export async function resetPassword(token: string, password: string): Promise<string | null> {
  assertLegacyDataAccess();
  if (isSupabase()) {
    // The email link has already signed the student in through /auth/callback.
    // An ordinary session is not enough: changing a password there needs the current one.
    const client = await supabaseSession();
    const user = (await client.auth.getUser()).data.user;
    const store = await cookies();
    const [id, expires, signature] = (store.get(RECOVERY_COOKIE)?.value ?? "").split(".");
    if (!user || id !== user.id || !(Number(expires) > Date.now()) || !signatureMatches(secret(), `${id}.${expires}`, signature ?? ""))
      return "This reset link has expired. Request a new one.";
    const { error } = await client.auth.updateUser({ password });
    if (error) return error.message;
    store.delete(RECOVERY_COOKIE);
    await client.auth.signOut();
    return null;
  }
  const auth = readAuth();
  const entry = auth.resets.find((r) => r.tokenHash === tokenHash(token) && r.expires > Date.now());
  if (!entry) return "This reset link has expired. Request a new one.";
  auth.passwords[entry.studentId] = hashPassword(password);
  auth.resets = auth.resets.filter((r) => r !== entry);
  writeAuth(auth);
  return null;
}

export async function changePassword(student: Row<"students">, current: string, next: string): Promise<string | null> {
  if (dataMode() === "fastapi") return fastapiChangePassword(current, next);
  assertLegacyDataAccess();
  if (isSupabase()) {
    const client = await supabaseSession();
    if ((await client.auth.signInWithPassword({ email: student.email, password: current })).error) return "Your current password is incorrect.";
    return (await client.auth.updateUser({ password: next })).error?.message ?? null;
  }
  const auth = readAuth();
  if (!verifyPassword(current, auth.passwords[student.id])) return "Your current password is incorrect.";
  auth.passwords[student.id] = hashPassword(next);
  writeAuth(auth);
  await startSampleSession(student.id);
  return null;
}

export async function exchangeCode(code: string) {
  const { data, error } = await (await supabaseSession()).auth.exchangeCodeForSession(code);
  if (error || !data.user) return false;
  const value = `${data.user.id}.${Date.now() + 15 * 60_000}`;
  (await cookies()).set(RECOVERY_COOKIE, `${value}.${sign(secret(), value)}`, { httpOnly: true, sameSite: "lax", secure: secureCookies(), path: "/", maxAge: 15 * 60 });
  return true;
}
