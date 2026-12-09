import Link from "next/link";
import { cookies } from "next/headers";
import { notFound } from "next/navigation";
import { button, Notice } from "@/components/ui";
import { sharedSignIn, sharedSignOut } from "./actions";
import { backendRequest, enabled, sessionCookie } from "./backend";

import { StudentView, views, viewLink, type View } from "./views";

export default async function SharedStudent({ searchParams }: {
  searchParams: Promise<{ error?: string; view?: string; id?: string; lesson?: string; update?: string; unavailable?: string; q?: string }>;
}) {
  if (!enabled()) notFound();
  const { error, view: requested, id, lesson, update, unavailable: unsupported, q } = await searchParams;
  const view = typeof requested === "string" && Object.hasOwn(views, requested) ? requested as View : "assignments";
  const token = (await cookies()).get(sessionCookie)?.value;
  const response = token ? await backendRequest("/me/profile", {
    headers: { Authorization: "Bearer " + token },
  }).catch(() => null) : null;
  if (token && response?.ok) {
    return <main className="mx-auto grid min-h-dvh max-w-5xl content-start gap-4 p-6">
      <h1 className="text-3xl font-light">{views[view]}</h1>
      <nav aria-label="Student screens" className="flex flex-wrap gap-x-4">
        {Object.entries(views).map(([key, label]) => <Link key={key} className={button.text}
          aria-current={view === key ? "page" : undefined} href={viewLink(key as View)}>{label}</Link>)}
      </nav>
      <form action={sharedSignOut}><button className={button.secondary}>Sign out</button></form>
      {update === "saved" && <Notice tone="green" title="Saved" />}
      {update === "invalid" && <Notice tone="red" title="Check your entries or attached file" />}
      {update === "failed" && <Notice tone="red" title="Could not save. Check your access and try again." />}
      {unsupported === "1" && <Notice tone="neutral" title="That screen is not available yet">Choose a connected Student screen from the menu.</Notice>}
      <StudentView view={view} id={id} lessonId={lesson} token={token} query={typeof q === "string" ? q.trim().slice(0, 80) : ""} />
    </main>;
  }

  const unavailable = error === "2" || Boolean(token && response?.status !== 401 && error !== "1");
  return <main className="mx-auto grid min-h-dvh max-w-md content-center gap-5 p-6">
    <header>
      <h1 className="text-3xl font-light tracking-tight">Welcome back</h1>
      <p className="mt-2 text-muted">Sign in with your institution code and your email or roll number.</p>
    </header>
    {unavailable && <Notice tone="red" title="Backend unavailable">Try again in a few minutes.</Notice>}
    {error === "1" && <Notice tone="red" title="Sign-in failed">Check your institution code and Student credentials.</Notice>}
    <form action={sharedSignIn} className="grid w-full gap-4">
      <label>Institution code<input className="block w-full rounded border border-line p-2" name="institution" autoComplete="organization" required maxLength={64} /></label>
      <label>Email or roll number<input className="block w-full rounded border border-line p-2" name="identifier" autoComplete="username" required maxLength={254} /></label>
      <label>Password<input className="block w-full rounded border border-line p-2" name="password" type="password" autoComplete="current-password" required maxLength={256} /></label>
      <button className={button.primary}>Sign in</button>
    </form>
  </main>;
}
