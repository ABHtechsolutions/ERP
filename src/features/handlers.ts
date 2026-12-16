// What each form and button does. Rules are enforced here, on the server.
// Look records up with ctx.db (limited to the student) before writing with ctx.write.
import { randomBytes } from "node:crypto";
import type { Row, TableName } from "../lib/schema.ts";
import { find, type Reader, type Writer } from "../lib/data/types.ts";
import { cgpa } from "../lib/domain/academics.ts";
import { submitBlock } from "../lib/domain/assignments.ts";
import { addDays, dayKey, fmtDateTime } from "../lib/domain/dates.ts";
import { REVALUATION_FEE } from "../lib/domain/money.ts";
import { checkUpload, type FileKind } from "../lib/domain/uploads.ts";
import { UserError } from "./errors.ts";
import { createOrder, simulatePayment } from "./payments.ts";
import type { FormKey } from "./forms.ts";

export type Ctx = {
  student: Row<"students">; db: Reader; write: Writer;
  saveFile: (bytes: Uint8Array, extension: string, mime: string) => Promise<string>;
};
export type Done = { message: string; redirect?: string };
// Each handler names the shape its schema in forms.ts has already validated.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Data = any;

const now = () => new Date().toISOString();
const code = () => randomBytes(4).toString("hex").toUpperCase();
const done = (message: string, redirect?: string): Done => ({ message, redirect });
const must: (condition: unknown, message: string) => asserts condition = (condition, message) => {
  if (!condition) throw new UserError(message);
};
async function visible<K extends TableName>(ctx: Ctx, table: K, id: string): Promise<Row<K>> {
  const row = await find(ctx.db, table, { id } as Partial<Row<K>>);
  must(row, "That item was not found.");
  return row;
}
const mine = (ctx: Ctx) => ({ student_id: ctx.student.id });
const notify = (ctx: Ctx, title: string, body: string, link: string) =>
  ctx.write.insert("notifications", { ...mine(ctx), title, body, link, created_at: now(), read_at: null });

async function upload(ctx: Ctx, file: File | null, allowed: FileKind[]) {
  must(file && file.size > 0, "Choose a file.");
  must(file.size <= 10 * 1024 * 1024, "That file is over the 10 MB limit.");
  const bytes = new Uint8Array(await file.arrayBuffer());
  const checked = checkUpload(file.name, bytes, allowed);
  if (!checked.ok) throw new UserError(checked.error);
  const path = await ctx.saveFile(bytes, checked.kind, checked.mime);
  return { path, name: checked.name, size: bytes.length, mime: checked.mime };
}

async function ownDocument(ctx: Ctx, id: string) {
  return id ? (await visible(ctx, "documents", id)).id : null;
}

type Handler = (ctx: Ctx, data: Data, form: FormData) => Promise<Done>;
type PublicForm = "login" | "forgot" | "reset" | "changePassword";

export const formHandlers: Record<Exclude<FormKey, PublicForm>, Handler> = {
  async portalAssignment(){throw new UserError("Use the shared backend for this action.");},
  async portalFeeProof(){throw new UserError("Use the shared backend for this action.");},
  async portalFeeConsent(){throw new UserError("Use the shared backend for this action.");},
  async portalTicketAction(){throw new UserError("Use the shared backend for this action.");},
  async portalRegistration(){throw new UserError("Use the shared backend for this action.");},
  async portalAlumniProfile(){throw new UserError("Use the shared backend for this action.");},
  async portalAlumniPost(){throw new UserError("Use the shared backend for this action.");},
  async portalScholarship(){throw new UserError("Use the shared backend for this action.");},
  async portalMentorBooking(){throw new UserError("Use the shared backend for this action.");},
  async portalSurvey(){throw new UserError("Use the shared backend for this action.");},
  async portalPreferences(){throw new UserError("Use the shared backend for this action.");},
  async portalPassword(){throw new UserError("Use the shared backend for this action.");},
  async portalRevaluation(){throw new UserError("Use the shared backend for this action.");},
  async portalDocument(){throw new UserError("Use the shared backend for this action.");},
  async portalCertificate(){throw new UserError("Use the shared backend for this action.");},
  async portalEmergency(){throw new UserError("Use the shared backend for this action.");},
  async profile(ctx, data: { phone: string; address: string }) {
    await ctx.write.update("students", ctx.student.id, { phone: data.phone, address: data.address });
    return done("Contact details saved.");
  },
  async emergencyContact(ctx, data: { name: string; relation: string; phone: string }) {
    const existing = await find(ctx.db, "emergency_contacts", mine(ctx));
    const values = { name: data.name, relation: data.relation, phone: data.phone };
    if (existing) await ctx.write.update("emergency_contacts", existing.id, values);
    else await ctx.write.insert("emergency_contacts", { ...mine(ctx), ...values });
    return done("Emergency contact saved.");
  },
  async settings(ctx, data: Omit<Row<"student_settings">, "id" | "student_id">) {
    const existing = await find(ctx.db, "student_settings", mine(ctx));
    const values = { notify_assignments: data.notify_assignments, notify_attendance: data.notify_attendance, notify_notices: data.notify_notices, notify_fees: data.notify_fees };
    if (existing) await ctx.write.update("student_settings", existing.id, values);
    else await ctx.write.insert("student_settings", { ...mine(ctx), ...values });
    return done("Settings saved.");
  },
  async submitAssignment(ctx, data: { assignmentId: string }, form) {
    const assignment = await visible(ctx, "assignments", data.assignmentId);
    const previous = await ctx.db.list("submissions", { assignment_id: assignment.id });
    const grade = await find(ctx.db, "grades", { assignment_id: assignment.id });
    const block = submitBlock(assignment, previous.length, Boolean(grade));
    must(!block, block ?? "");
    const file = await upload(ctx, form.get("file") as File | null, ["pdf"]);
    const submittedAt = now();
    const receipt = `SC-SUB-${code()}`;
    await ctx.write.insert("submissions", {
      ...mine(ctx), assignment_id: assignment.id, version: Math.max(0, ...previous.map((s) => s.version)) + 1,
      file_name: file.name, file_path: file.path, file_size: file.size, receipt_no: receipt, submitted_at: submittedAt,
      is_late: Date.parse(submittedAt) > Date.parse(assignment.due_at),
    });
    await notify(ctx, `Submitted: ${assignment.title}`, `Receipt ${receipt}, ${fmtDateTime(submittedAt)}.`, `/assignments/${assignment.id}`);
    return done(`Submitted. Your receipt number is ${receipt}.`);
  },
  async correction(ctx, data: { attendanceId: string; reason: string }) {
    const record = await visible(ctx, "attendance", data.attendanceId);
    must(record.status === "absent", "Only an absence can be corrected.");
    await ctx.write.insert("attendance_corrections", { ...mine(ctx), attendance_id: record.id, reason: data.reason, status: "pending", created_at: now() });
    return done("Correction request sent to your faculty.");
  },
  async revaluation(ctx, data: { resultId: string; reason: string }) {
    const result = await visible(ctx, "results", data.resultId);
    const latest = Math.max(...(await ctx.db.list("results")).map((r) => r.semester));
    must(result.semester === latest, "Revaluation is open only for your latest results.");
    const request = await ctx.write.insert("revaluations", { ...mine(ctx), result_id: result.id, reason: data.reason, status: "pending", created_at: now() });
    await ctx.write.insert("fee_items", { ...mine(ctx), title: `Revaluation fee: ${result.course_name}`, kind: "exam", amount: REVALUATION_FEE, due_date: addDays(dayKey(), 7), status: "due", source_id: request.id });
    return done("Revaluation requested. The fee is now under Fees.");
  },
  async semesterEnrolment(ctx) {
    const subject = `Semester ${ctx.student.semester + 1} enrolment`;
    must(!(await find(ctx.db, "enrolment_requests", { kind: "semester", subject })), "You have already requested enrolment.");
    await ctx.write.insert("enrolment_requests", { ...mine(ctx), kind: "semester", subject, ref_id: null, reason: "", status: "pending", created_at: now() });
    return done("Enrolment request sent.");
  },
  async elective(ctx, data: { electiveId: string }) {
    const elective = await visible(ctx, "electives", data.electiveId);
    must(Date.parse(elective.closes_at) > Date.now(), "Elective selection has closed.");
    const existing = (await ctx.db.list("enrolment_requests", { kind: "elective" })).find((r) => r.status !== "rejected");
    must(!existing, "You have already chosen an elective. Use a course change request to alter it.");
    const taken = (await ctx.write.list("enrolment_requests", { kind: "elective", ref_id: elective.id })).filter((r) => r.status !== "rejected").length;
    must(taken < elective.seats, "That elective is full.");
    await ctx.write.insert("enrolment_requests", { ...mine(ctx), kind: "elective", subject: elective.name, ref_id: elective.id, reason: "", status: "pending", created_at: now() });
    return done("Elective choice sent for approval.");
  },
  async courseChange(ctx, data: { kind: "add" | "drop"; subject: string; reason: string }) {
    await ctx.write.insert("enrolment_requests", { ...mine(ctx), kind: data.kind, subject: data.subject, ref_id: null, reason: data.reason, status: "pending", created_at: now() });
    return done("Course change request sent.");
  },
  async refund(ctx, data: { paymentId: string; reason: string }) {
    const payment = await visible(ctx, "payments", data.paymentId);
    must(!(await find(ctx.db, "refunds", { payment_id: payment.id })), "A refund was already requested for this payment.");
    await ctx.write.insert("refunds", { ...mine(ctx), payment_id: payment.id, amount: payment.amount, reason: data.reason, status: "pending", created_at: now() });
    return done("Refund request sent to the accounts office.");
  },
  async scholarship(ctx, data: { scholarshipId: string; documentId: string; statement: string }) {
    const scholarship = await visible(ctx, "scholarships", data.scholarshipId);
    must(Date.parse(scholarship.closes_at) > Date.now(), "Applications have closed.");
    const score = cgpa(await ctx.db.list("results"));
    must(score !== null && score >= scholarship.min_cgpa, `This needs a CGPA of ${scholarship.min_cgpa} or higher.`);
    const attendance = await ctx.db.list("attendance");
    const percent = attendance.length ? (attendance.filter((a) => a.status === "present").length * 100) / attendance.length : 0;
    must(percent >= scholarship.min_attendance, `This needs overall attendance of ${scholarship.min_attendance}% or higher.`);
    must(!(await find(ctx.db, "scholarship_applications", { scholarship_id: scholarship.id })), "You have already applied.");
    await ctx.write.insert("scholarship_applications", { ...mine(ctx), scholarship_id: scholarship.id, document_id: await ownDocument(ctx, data.documentId), statement: data.statement, status: "pending", created_at: now() });
    return done("Application sent.");
  },
  async serviceRequest(ctx, data: { kind: string; details: string; from_date: string; to_date: string }) {
    const isDate = (v: string) => /^\d{4}-\d{2}-\d{2}$/.test(v);
    if (data.kind === "Leave") must(isDate(data.from_date) && isDate(data.to_date) && data.from_date <= data.to_date, "For leave, give a start date and an end date on or after it.");
    const leave = data.kind === "Leave";
    await ctx.write.insert("requests", { ...mine(ctx), kind: data.kind, details: data.details, from_date: leave ? data.from_date : null, to_date: leave ? data.to_date : null, status: "pending", note: null, created_at: now() });
    return done("Request sent.");
  },
  async document(ctx, data: { kind: string }, form) {
    const file = await upload(ctx, form.get("file") as File | null, ["pdf", "png", "jpg"]);
    await ctx.write.insert("documents", { ...mine(ctx), kind: data.kind, file_name: file.name, file_path: file.path, file_size: file.size, mime: file.mime, status: "pending", note: null, uploaded_at: now() });
    return done("Uploaded. Waiting for verification.");
  },
  async message(ctx, data: { contactId: string; body: string }) {
    const contact = await visible(ctx, "contacts", data.contactId);
    must(contact.role !== "alumni", "Send a mentor request to contact alumni.");
    await ctx.write.insert("messages", { ...mine(ctx), contact_id: contact.id, from_student: true, body: data.body, sent_at: now() });
    return done("Message sent.");
  },
  async discussion(ctx, data: { courseId: string; title: string; body: string }) {
    const course = await visible(ctx, "courses", data.courseId);
    const post = await ctx.write.insert("discussion_posts", { course_id: course.id, parent_id: null, author_name: ctx.student.name, title: data.title, body: data.body, created_at: now() });
    return done("Question posted.", `/more/discussions/${post.id}`);
  },
  async reply(ctx, data: { postId: string; body: string }) {
    const post = await visible(ctx, "discussion_posts", data.postId);
    await ctx.write.insert("discussion_posts", { course_id: post.course_id, parent_id: post.parent_id ?? post.id, author_name: ctx.student.name, title: null, body: data.body, created_at: now() });
    return done("Reply posted.");
  },
  async booking(ctx, data: { slotId: string; topic: string }) {
    const slot = await visible(ctx, "meeting_slots", data.slotId);
    must(Date.parse(slot.starts_at) > Date.now(), "That time has passed.");
    must(!(await find(ctx.write, "bookings", { slot_id: slot.id })), "That time is already booked.");
    await ctx.write.insert("bookings", { ...mine(ctx), slot_id: slot.id, topic: data.topic, created_at: now() });
    return done(`Meeting booked for ${fmtDateTime(slot.starts_at)}.`);
  },
  async ticket(ctx, data: { category: string; subject: string; body: string }) {
    await ctx.write.insert("tickets", { ...mine(ctx), category: data.category, subject: data.subject, body: data.body, status: "open", reply: null, created_at: now() });
    return done("Ticket sent.");
  },
  async outpass(ctx, data: { leave_at: string; return_at: string; destination: string; reason: string }) {
    must(await find(ctx.db, "hostel_allocations", mine(ctx)), "Outpasses are for hostel residents.");
    const leave = Date.parse(`${data.leave_at}+05:30`), back = Date.parse(`${data.return_at}+05:30`);
    must(Number.isFinite(leave) && Number.isFinite(back), "Enter both dates and times.");
    must(leave > Date.now() && back > leave, "Leave must be in the future and return must be after it.");
    await ctx.write.insert("outpasses", { ...mine(ctx), leave_at: new Date(leave).toISOString(), return_at: new Date(back).toISOString(), destination: data.destination, reason: data.reason, status: "pending", created_at: now() });
    return done("Outpass request sent to the warden.");
  },
  async complaint(ctx, data: { category: string; description: string }) {
    await ctx.write.insert("complaints", { ...mine(ctx), category: data.category, description: data.description, status: "open", created_at: now() });
    return done("Problem reported.");
  },
  async transportPass(ctx, data: { routeStop: string }) {
    const [routeId, stop] = data.routeStop.split("|");
    const route = await visible(ctx, "routes", routeId);
    must(route.stops.some((s) => s.name === stop), "Choose a stop on that route.");
    const current = (await ctx.db.list("transport_passes")).find((p) => p.status === "pending" || (p.status === "approved" && p.valid_until >= dayKey()));
    must(!current, "You already have a pass or a pending application.");
    await ctx.write.insert("transport_passes", { ...mine(ctx), route_id: route.id, stop, valid_until: addDays(dayKey(), 180), status: "pending" });
    return done("Pass application sent.");
  },
  async careerProfile(ctx, data: { headline: string; skills: string; projects: string; links: string; resumeDocumentId: string }) {
    const values = { headline: data.headline, skills: data.skills, projects: data.projects, links: data.links, resume_document_id: await ownDocument(ctx, data.resumeDocumentId) };
    const existing = await find(ctx.db, "career_profiles", mine(ctx));
    if (existing) await ctx.write.update("career_profiles", existing.id, values);
    else await ctx.write.insert("career_profiles", { ...mine(ctx), ...values });
    return done("Career profile saved.");
  },
  async mentorRequest(ctx, data: { contactId: string; message: string }) {
    const contact = await visible(ctx, "contacts", data.contactId);
    must(contact.role === "alumni", "Choose an alumni mentor.");
    must(!(await find(ctx.db, "mentor_requests", { contact_id: contact.id })), "You have already contacted this mentor.");
    await ctx.write.insert("mentor_requests", { ...mine(ctx), contact_id: contact.id, message: data.message, status: "pending", created_at: now() });
    return done("Mentor request sent.");
  },
  async survey(ctx, data: { surveyId: string }, form) {
    const survey = await visible(ctx, "surveys", data.surveyId);
    must(Date.parse(survey.closes_at) > Date.now(), "This survey has closed.");
    const answers: Record<string, string> = {};
    for (const question of survey.questions) {
      const value = String(form.get(question.id) ?? "").trim();
      if (question.type === "rating") must(/^[1-5]$/.test(value), `Rate "${question.label}" from 1 to 5.`);
      must(value.length <= 1000, "Keep comments under 1000 characters.");
      answers[question.id] = value;
    }
    must(!(await find(ctx.db, "survey_completions", { survey_id: survey.id })), "You have already answered this.");
    await ctx.write.insert("survey_completions", { ...mine(ctx), survey_id: survey.id, completed_on: dayKey() });
    await ctx.write.insert("survey_responses", { survey_id: survey.id, answers });
    return done("Thank you. Your answers are saved without your name or ID.");
  },
};

// ---------- One-click actions: (ctx, id) ----------
export const actionHandlers = {
  async cancelMentorBooking(){throw new UserError("Use the shared backend for this action.");},
  async readNotifications(ctx: Ctx) {
    for (const n of await ctx.db.list("notifications", { read_at: null })) await ctx.write.update("notifications", n.id, { read_at: now() });
    return done("All notifications marked as read.");
  },
  async toggleMaterial(ctx: Ctx, id: string) {
    const material = await visible(ctx, "materials", id);
    const existing = await find(ctx.db, "material_progress", { material_id: material.id });
    if (existing) await ctx.write.remove("material_progress", existing.id);
    else await ctx.write.insert("material_progress", { ...mine(ctx), material_id: material.id, done_at: now() });
    return done(existing ? "Marked as not done." : "Marked as done.");
  },
  async registerExam(ctx: Ctx, id: string) {
    const exam = await visible(ctx, "exams", id);
    must(Date.parse(exam.registration_closes_at) > Date.now(), "Registration has closed.");
    const course = await visible(ctx, "courses", exam.course_id);
    if (exam.kind === "supplementary") {
      const attempts = (await ctx.db.list("results")).filter((r) => r.course_code === course.code);
      must(attempts.length && attempts.every((r) => r.grade_points === 0), "Supplementary exams are only for courses you have not passed.");
    }
    await ctx.write.insert("exam_registrations", { ...mine(ctx), exam_id: exam.id, registered_at: now() });
    await ctx.write.insert("fee_items", { ...mine(ctx), title: `Exam fee: ${course.name}`, kind: "exam", amount: exam.fee, due_date: dayKey(exam.registration_closes_at), status: "due", source_id: exam.id });
    return done("Registered. Pay the exam fee to get your hall ticket.");
  },
  async startQuiz(ctx: Ctx, id: string) {
    const quiz = await visible(ctx, "quizzes", id);
    must(Date.parse(quiz.opens_at) <= Date.now() && Date.parse(quiz.closes_at) > Date.now(), "This quiz is not open.");
    const attempts = await ctx.db.list("quiz_attempts", { quiz_id: quiz.id });
    let attempt = attempts.find((a) => !a.submitted_at);
    must(attempt || quiz.kind === "practice" || !attempts.length, "You have already taken this test.");
    attempt ??= await ctx.write.insert("quiz_attempts", { ...mine(ctx), quiz_id: quiz.id, started_at: now(), submitted_at: null, answers: null, score: null, total: null });
    return done("Quiz started.", `/academics/quizzes/${attempt.id}`);
  },
  async simulatePaymentSuccess(ctx: Ctx, id: string) {
    const payment = await simulatePayment(ctx.write, await visible(ctx, "payment_orders", id), true);
    return done("Payment successful.", `/fees/receipts/${payment.id}`);
  },
  async simulatePaymentFailure(ctx: Ctx, id: string) {
    await simulatePayment(ctx.write, await visible(ctx, "payment_orders", id), false);
    return done("");
  },
  async payAll(ctx: Ctx) {
    const order = await createOrder(ctx.write, ctx.student.id, await ctx.db.list("fee_items", { status: "due" }));
    return done("Order created.", `/fees/pay/${order.id}`);
  },
  async payItem(ctx: Ctx, id: string) {
    const item = await visible(ctx, "fee_items", id);
    must(item.status === "due", "This item is not due.");
    const order = await createOrder(ctx.write, ctx.student.id, [item]);
    return done("Order created.", `/fees/pay/${order.id}`);
  },
  async reserveBook(ctx: Ctx, id: string) {
    const book = await visible(ctx, "books", id);
    must(!(await ctx.db.list("loans", { book_id: book.id })).some((l) => !l.returned_at), "You already have this book.");
    await ctx.write.insert("reservations", { ...mine(ctx), book_id: book.id, created_at: now() });
    return done("Reserved. Collect it from the library desk when told.");
  },
  async cancelReservation(ctx: Ctx, id: string) {
    await ctx.write.remove("reservations", (await visible(ctx, "reservations", id)).id);
    return done("Reservation cancelled.");
  },
  async renewLoan(ctx: Ctx, id: string) {
    const loan = await visible(ctx, "loans", id);
    must(!loan.returned_at, "This book has been returned.");
    must(loan.due_date >= dayKey(), "Overdue books cannot be renewed. Return it and pay the fine.");
    must(loan.renewals < 2, "This book has already been renewed twice.");
    must(!(await ctx.write.list("reservations", { book_id: loan.book_id })).length, "Another reader has reserved this book.");
    const due = addDays(loan.due_date, 14);
    await ctx.write.update("loans", loan.id, { due_date: due, renewals: loan.renewals + 1 });
    return done("Renewed for 14 days.");
  },
  async applyOpening(ctx: Ctx, id: string) {
    const opening = await visible(ctx, "openings", id);
    must(Date.parse(opening.closes_at) > Date.now(), "Applications have closed.");
    must(await find(ctx.db, "career_profiles", mine(ctx)), "Save your career profile first.");
    const score = cgpa(await ctx.db.list("results"));
    must(score !== null && score >= opening.min_cgpa, `This role needs a CGPA of ${opening.min_cgpa} or higher.`);
    await ctx.write.insert("applications", { ...mine(ctx), opening_id: opening.id, status: "applied", applied_at: now() });
    return done("Application sent.");
  },
  async acceptOffer(ctx: Ctx, id: string) { return decideOffer(ctx, id, "accepted"); },
  async declineOffer(ctx: Ctx, id: string) { return decideOffer(ctx, id, "declined"); },
  async registerEvent(ctx: Ctx, id: string) {
    const event = await visible(ctx, "events", id);
    must(Date.parse(event.starts_at) > Date.now(), "This event has already started.");
    const count = (await ctx.write.list("event_registrations", { event_id: event.id })).length;
    must(count < event.capacity, "This event is full.");
    await ctx.write.insert("event_registrations", { ...mine(ctx), event_id: event.id, created_at: now(), attended: false });
    return done("You are registered.");
  },
  async cancelEvent(ctx: Ctx, id: string) {
    const registration = await visible(ctx, "event_registrations", id);
    must(!registration.attended, "You have already attended this event.");
    await ctx.write.remove("event_registrations", registration.id);
    return done("Registration cancelled.");
  },
  async joinClub(ctx: Ctx, id: string) {
    const club = await visible(ctx, "clubs", id);
    await ctx.write.insert("memberships", { ...mine(ctx), club_id: club.id, status: "pending" });
    return done("Membership requested.");
  },
};
export type ActionName = keyof typeof actionHandlers;

async function decideOffer(ctx: Ctx, id: string, status: "accepted" | "declined") {
  const offer = await visible(ctx, "offers", id);
  must(offer.status === "open", "You have already answered this offer.");
  must(offer.respond_by >= dayKey(), "The reply date has passed.");
  await ctx.write.update("offers", offer.id, { status });
  await ctx.write.update("applications", offer.application_id, { status });
  return done(status === "accepted" ? "Offer accepted." : "Offer declined.");
}

/** Scores an attempt on the server. The browser never receives the answer key during a test. */
export async function submitQuizAttempt(ctx: Ctx, attemptId: string, answers: Record<string, number>): Promise<Done> {
  const attempt = await visible(ctx, "quiz_attempts", attemptId);
  must(!attempt.submitted_at, "This attempt was already submitted.");
  const quiz = await visible(ctx, "quizzes", attempt.quiz_id);
  const questions = await ctx.write.list("quiz_questions", { quiz_id: quiz.id });
  const late = Date.now() > Date.parse(attempt.started_at) + (quiz.minutes + 1) * 60_000;
  const clean: Record<string, number> = {};
  if (!late) for (const q of questions) if (Number.isInteger(answers[q.id])) clean[q.id] = answers[q.id];
  const score = questions.filter((q) => clean[q.id] === q.answer).length;
  await ctx.write.update("quiz_attempts", attempt.id, { submitted_at: now(), answers: clean, score, total: questions.length });
  return done(late ? "Time ran out, so no answers were counted." : `You scored ${score} of ${questions.length}.`);
}
