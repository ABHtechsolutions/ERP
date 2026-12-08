import { cookies } from "next/headers";
import { notFound } from "next/navigation";
import { button, Notice } from "@/components/ui";
import { sharedSignIn, sharedSignOut } from "./actions";
import { backendRequest, enabled, sessionCookie } from "./backend";

type Assignment = {
  id: string;
  title: string;
  course_title: string;
  status: string;
  score: number | null;
  maximum_marks: number | null;
  feedback: string | null;
};

export default async function SharedStudent({ searchParams }: { searchParams: Promise<{ error?: string }> }) {
  if (!enabled()) notFound();
  const token = (await cookies()).get(sessionCookie)?.value;
  const response = token ? await backendRequest("/me/assignments", {
    headers: { Authorization: "Bearer " + token },
  }).catch(() => null) : null;
  if (response?.ok) {
    const assignments: Assignment[] = await response.json();
    return <>
      <h1 className="text-3xl font-light">Assignments</h1>
      <form action={sharedSignOut}><button className={button.primary}>Sign out</button></form>
      {assignments.length === 0 && <p className="text-muted">No assignments have been published for you.</p>}
      {assignments.map((item) => <article key={item.id} className="w-full rounded-md border border-line p-4">
        <h2 className="font-semibold">{item.title}</h2>
        <p className="text-sm text-muted">{item.course_title} · {item.status}</p>
        {item.score !== null && <p>Score: {item.score}{item.maximum_marks === null ? "" : "/" + item.maximum_marks}</p>}
        {item.feedback && <p>Teacher feedback: {item.feedback}</p>}
      </article>)}
    </>;
  }

  const { error } = await searchParams;
  const unavailable = error === "2" || Boolean(token && response?.status !== 401 && error !== "1");
  return <>
    <h1 className="text-3xl font-light">Shared Student Portal</h1>
    {unavailable && <Notice tone="red" title="Backend unavailable">Try again when the shared backend is reachable.</Notice>}
    {error === "1" && <Notice tone="red" title="Sign-in failed">Check your institution code and Student credentials.</Notice>}
    <form action={sharedSignIn} className="grid w-full gap-4">
      <label>Institution code<input name="institution" autoComplete="organization" required maxLength={64} /></label>
      <label>Email or roll number<input name="identifier" autoComplete="username" required maxLength={254} /></label>
      <label>Password<input name="password" type="password" autoComplete="current-password" required maxLength={256} /></label>
      <button className={button.primary}>Sign in</button>
    </form>
  </>;
}
