"use server";

import { randomUUID } from "node:crypto";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { secureCookies } from "@/lib/secure-cookies";
import { forwardedClientIp } from "@/lib/portal/client-ip";
import { backendRequest, enabled, recordId, sessionCookie, sessionPath } from "./backend";

export async function sharedSignIn(form: FormData) {
  if (!enabled()) redirect("/login");
  const data = Object.fromEntries(["institution", "identifier", "password"].map((key) => [key, form.get(key)]));
  if (Object.values(data).some((value) => typeof value !== "string" || !value)) {
    redirect(sessionPath + "?error=1");
  }
  const response = await backendRequest("/auth/login", {
    method: "POST", headers: { "Content-Type": "application/json", ...await forwardedClientIp() }, body: JSON.stringify(data),
  }).catch(() => null);
  if (!response) redirect(sessionPath + "?error=2");
  if (!response.ok) redirect(sessionPath + "?error=1");
  const session: { access_token: string; expires_in: number } = await response.json();
  (await cookies()).set(sessionCookie, session.access_token, {
    httpOnly: true, sameSite: "lax", path: sessionPath,
    secure: secureCookies(),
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

function field(form: FormData, name: string) {
  const value = form.get(name);
  return typeof value === "string" ? value.trim() : "";
}

async function studentWrite(
  path: string, method: "POST" | "PUT" | "PATCH", data: object | null, view: string, id?: string,
): Promise<never> {
  const token = (await cookies()).get(sessionCookie)?.value;
  if (!enabled() || !token) redirect(sessionPath);
  const query = new URLSearchParams({ view, ...(id ? { id } : {}) });
  const response = await backendRequest("/me" + path, {
    method, headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
    ...(data ? { body: JSON.stringify(data) } : {}),
  }).catch(() => null);
  if (!response?.ok) query.set("update", response?.status === 422 ? "invalid" : "failed");
  else query.set("update", "saved");
  redirect(sessionPath + "?" + query);
}

export async function createLeave(form: FormData) {
  await studentWrite("/leave-requests", "POST", {
    submission_key: randomUUID(), starts_on: field(form, "starts_on"), ends_on: field(form, "ends_on"), reason: field(form, "reason"),
  }, "leave");
}

export async function createSupport(form: FormData) {
  await studentWrite("/support", "POST", {
    id: randomUUID(), subject: field(form, "subject"), body: field(form, "body"), category: field(form, "category"),
  }, "support");
}

export async function readNotifications() {
  await studentWrite("/notifications/read-all", "PUT", null, "notifications");
}

export async function requestDocument(form: FormData) {
  const kind = field(form, "kind");
  if (!["bonafide", "transfer", "transcript"].includes(kind)) redirect(sessionPath + "?view=documents&update=invalid");
  await studentWrite("/documents/" + randomUUID() + "?kind=" + kind, "PUT", {
    comment: field(form, "purpose"),
  }, "documents");
}

export async function submitAssignment(id: string, form: FormData) {
  if (!recordId(id)) redirect(sessionPath + "?view=assignments&update=invalid");
  const file = form.get("attachment");
  if (!(file instanceof File) || file.size === 0 || file.size > 5 * 1024 * 1024) {
    redirect(sessionPath + "?" + new URLSearchParams({ view: "assignments", id, update: "invalid" }));
  }
  await studentWrite("/assignments/" + id + "/submission", "POST", {
    comment: field(form, "comment"),
    attachment: { filename: file.name, data: Buffer.from(await file.arrayBuffer()).toString("base64") },
  }, "assignments", id);
}

export async function startQuiz(id: string) {
  if (!recordId(id)) redirect(sessionPath + "?view=quizzes&update=invalid");
  const token = (await cookies()).get(sessionCookie)?.value;
  if (!enabled() || !token) redirect(sessionPath);
  const response = await backendRequest("/me/quizzes/" + id + "/attempts", {
    method: "POST", headers: { Authorization: "Bearer " + token },
  }).catch(() => null);
  if (!response?.ok) redirect(sessionPath + "?view=quizzes&update=failed");
  const attempt = await response.json();
  redirect(sessionPath + "?" + new URLSearchParams({ view: "quizzes", id: attempt.id }));
}

export async function submitQuiz(id: string, form: FormData) {
  if (!recordId(id)) redirect(sessionPath + "?view=quizzes&update=invalid");
  const answers = Object.fromEntries(Array.from(form.entries()).flatMap(([key, value]) =>
    /^answer-[1-9][0-9]{0,2}$/.test(key) && typeof value === "string" && /^(10|[1-9])$/.test(value)
      ? [[key.slice(7), Number(value)]] : []));
  await studentWrite("/quiz-attempts/" + id, "PUT", { answers }, "quizzes", id);
}

export async function requestRevaluation(id: string, form: FormData) {
  const offering_id = field(form, "offering_id");
  if (!recordId(id) || !recordId(offering_id)) redirect(sessionPath + "?view=results&update=invalid");
  await studentWrite("/results/" + id + "/revaluations", "POST", { offering_id, reason: field(form, "reason") }, "results", id);
}

export async function updateProfile(form: FormData) {
  await studentWrite("/profile", "PATCH", {
    mobile: field(form, "mobile") || null, emergency_contact: field(form, "emergency_contact") || null,
    address: field(form, "address") || null, email_notifications: form.get("email_notifications") === "on",
    sms_notifications: form.get("sms_notifications") === "on",
  }, "profile");
}

export async function completeLesson(course: string, lesson: string) {
  if (!recordId(course) || !recordId(lesson)) redirect(sessionPath + "?view=courses&update=invalid");
  await studentWrite(`/courses/${course}/lessons/${lesson}/completion`, "PUT", null, "courses", course);
}

export async function uploadFeeProof(id: string, form: FormData) {
  const token = (await cookies()).get(sessionCookie)?.value;
  if (!enabled() || !token) redirect(sessionPath);
  const file = form.get("proof");
  if (!recordId(id) || !(file instanceof File) || file.size === 0 || file.size > 5 * 1024 * 1024) {
    redirect(sessionPath + "?view=fees&update=invalid");
  }
  const response = await backendRequest(`/me/fees/invoices/${id}/payments/${randomUUID()}?method=bank_transfer`, {
    method: "PUT", body: await file.arrayBuffer(),
    headers: { Authorization: "Bearer " + token, "Content-Type": "application/pdf" },
  }).catch(() => null);
  redirect(sessionPath + "?view=fees&update=" + (response?.ok ? "saved" : "failed"));
}

export async function updateSupport(id: string, action: string, form: FormData) {
  if (!recordId(id) || !["reply", "closed", "feedback"].includes(action)) {
    redirect(sessionPath + "?view=support&update=invalid");
  }
  await studentWrite("/support/" + id + "/actions", "POST", {
    id: randomUUID(), action, detail: field(form, "detail"),
  }, "support", id);
}

export async function libraryAction(operation: string, id: string) {
  if (!recordId(id) || !["reserve", "cancel", "renew"].includes(operation)) {
    redirect(sessionPath + "?view=library&update=invalid");
  }
  await studentWrite("/library/" + operation + "/" + id, "PUT", null, "library");
}

export async function saveCareerProfile(form: FormData) {
  await studentWrite("/career/profile", "PUT", Object.fromEntries(
    ["headline", "skills", "projects", "links"].map(key => [key, field(form, key)]),
  ), "placements");
}

export async function applyOpening(id: string) {
  if (!recordId(id)) redirect(sessionPath + "?view=placements&update=invalid");
  await studentWrite("/career/openings/" + id + "/apply", "PUT", null, "placements");
}

export async function respondCareerOffer(id: string, form: FormData) {
  if (!recordId(id)) redirect(sessionPath + "?view=placements&update=invalid");
  await studentWrite("/career/offers/" + id + "/decision", "PUT", { outcome: field(form, "outcome") }, "placements");
}

export async function requestAlumni(id: string, form: FormData) {
  if (!recordId(id)) redirect(sessionPath + "?view=alumni&update=invalid");
  await studentWrite("/alumni/" + id + "/request", "PUT", { message: field(form, "message") }, "alumni");
}

export async function sendStudentMessage(id: string, messageId: string, form: FormData) {
  if (!recordId(id) || !recordId(messageId)) redirect(sessionPath + "?view=chat&update=invalid");
  await studentWrite("/chat/" + id, "POST", { id: messageId, body: field(form, "body") }, "chat", id);
}


export async function submitTeachingRating(id: string, faculty: string | null, form: FormData) {
  const rating = Number(field(form, "rating"));
  if (!recordId(id) || (faculty !== null && !recordId(faculty)) || !Number.isInteger(rating) || rating < 1 || rating > 5) {
    redirect(sessionPath + "?view=feedback&update=invalid");
  }
  const path = faculty ? "/faculty-surveys/" + id + "/" + faculty : "/teaching-feedback/" + id;
  await studentWrite(path, "PUT", { rating }, "feedback");
}


export async function submitFacultyTemplate(id: string, form: FormData) {
  const scores = form.getAll("score").map(Number);
  if (!recordId(id) || !scores.length || scores.length > 8 ||
      scores.some(score => !Number.isInteger(score) || score < 1 || score > 5)) {
    redirect(sessionPath + "?view=feedback&update=invalid");
  }
  await studentWrite("/faculty-templates/" + id, "PUT", { scores }, "feedback");
}


export async function setFeeEmailConsent(enabled: boolean) {
  await studentWrite("/fee-email-consent", "PUT", { enabled }, "fees");
}
