"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { backendRequest, enabled, sessionCookie, sessionPath } from "./backend";

export async function sharedSignIn(form: FormData) {
  if (!enabled()) redirect("/login");
  const data = Object.fromEntries(["institution", "identifier", "password"].map((key) => [key, form.get(key)]));
  if (Object.values(data).some((value) => typeof value !== "string" || !value)) {
    redirect(sessionPath + "?error=1");
  }
  const response = await backendRequest("/auth/login", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
  }).catch(() => null);
  if (!response) redirect(sessionPath + "?error=2");
  if (!response.ok) redirect(sessionPath + "?error=1");
  const session: { access_token: string; expires_in: number } = await response.json();
  (await cookies()).set(sessionCookie, session.access_token, {
    httpOnly: true, sameSite: "lax", path: sessionPath,
    secure: (process.env.APP_URL ?? "").startsWith("https://"),
    maxAge: session.expires_in,
  });
  redirect(sessionPath);
}

export async function sharedSignOut() {
  const store = await cookies();
  const token = store.get(sessionCookie)?.value;
  if (token && enabled()) {
    await backendRequest("/auth/logout", { method: "POST", headers: { Authorization: "Bearer " + token } })
      .catch(() => null);
  }
  store.set(sessionCookie, "", { path: sessionPath, maxAge: 0 });
  redirect(sessionPath);
}
