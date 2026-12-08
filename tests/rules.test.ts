// Server-side rules for forms and buttons, run against a throwaway copy of the sample data.
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterAll, beforeEach, describe, expect, it } from "vitest";
import { actionHandlers, formHandlers, submitQuizAttempt, type Ctx } from "@/features/handlers";
import { forms } from "@/features/forms";
import { resetSample, sampleStudentDb, sampleSystemDb } from "@/lib/data/sample";
import { ARJUN, MEERA } from "@/lib/seed";

const folder = mkdtempSync(path.join(tmpdir(), "portal-test-"));
process.env.DATA_DIR = path.join(folder, "data");
afterAll(() => rmSync(folder, { recursive: true, force: true }));

const write = sampleSystemDb();
let saved = 0;
async function as(id: string): Promise<Ctx> {
  const db = sampleStudentDb(id);
  return { student: (await db.list("students"))[0], db, write, saveFile: async () => `${id}/test-${++saved}.pdf` };
}
const file = (name: string, text: string) => {
  const form = new FormData();
  form.set("file", new File([text], name));
  return form;
};
const none = new FormData();

beforeEach(() => resetSample());

describe("assignment submission", () => {
  it("saves a version with a receipt, then a second version", async () => {
    const ctx = await as(MEERA);
    await formHandlers.submitAssignment(ctx, { assignmentId: "a-dbms3" }, file("work.pdf", "%PDF-1.4 a"));
    await formHandlers.submitAssignment(ctx, { assignmentId: "a-dbms3" }, file("work2.pdf", "%PDF-1.4 b"));
    const rows = await ctx.db.list("submissions", { assignment_id: "a-dbms3" });
    expect(rows.map((r) => r.version)).toEqual([1, 2]);
    expect(rows[0].receipt_no).toMatch(/^SC-SUB-/);
    expect(rows[0].receipt_no).not.toBe(rows[1].receipt_no);
  });
  it("rejects a fake PDF, a graded assignment and another course", async () => {
    const ctx = await as(MEERA);
    await expect(formHandlers.submitAssignment(ctx, { assignmentId: "a-dbms3" }, file("x.pdf", "hello"))).rejects.toThrow("not a real PDF");
    await expect(formHandlers.submitAssignment(ctx, { assignmentId: "a-dbms2" }, file("x.pdf", "%PDF-1"))).rejects.toThrow("graded");
    await expect(formHandlers.submitAssignment(await as(ARJUN), { assignmentId: "a-cn3" }, file("x.pdf", "%PDF-1"))).rejects.toThrow("not found");
  });
});

describe("students cannot act on each other's records", () => {
  it("hides records and refuses to change them", async () => {
    const arjun = await as(ARJUN);
    expect(await arjun.db.list("results", { id: "res-CS101" })).toEqual([]);
    await expect(actionHandlers.renewLoan(arjun, "loan-1")).rejects.toThrow("not found");
    await expect(actionHandlers.payItem(arjun, "fee-tuition-2")).rejects.toThrow("not found");
    await expect(formHandlers.scholarship(arjun, { scholarshipId: "sch-support", documentId: "doc-marks", statement: "please help" }, none)).rejects.toThrow();
  });
  it("never exposes quiz answers to a student", async () => {
    expect(await (await as(MEERA)).db.list("quiz_questions")).toEqual([]);
  });
});

describe("fees", () => {
  it("pays once, marks items paid and creates one receipt", async () => {
    const ctx = await as(MEERA);
    const order = (await actionHandlers.payAll(ctx)).redirect!.split("/").pop()!;
    await actionHandlers.simulatePaymentSuccess(ctx, order);
    await expect(actionHandlers.simulatePaymentSuccess(ctx, order)).rejects.toThrow("already paid");
    expect(await ctx.db.list("fee_items", { status: "due" })).toEqual([]);
    expect(await ctx.db.list("payments", { order_id: order })).toHaveLength(1);
  });
  it("leaves items due when payment fails", async () => {
    const ctx = await as(MEERA);
    const order = (await actionHandlers.payItem(ctx, "fee-fine-1")).redirect!.split("/").pop()!;
    await expect(actionHandlers.simulatePaymentFailure(ctx, order)).rejects.toThrow("Nothing was charged");
    expect((await ctx.db.list("fee_items", { id: "fee-fine-1" }))[0].status).toBe("due");
  });
});

describe("exams, quizzes and services", () => {
  it("allows supplementary registration only for a failed course", async () => {
    const ctx = await as(MEERA);
    await actionHandlers.registerExam(ctx, "ex-dm");
    expect(await ctx.db.list("fee_items", { source_id: "ex-dm" })).toHaveLength(1);
    await expect(actionHandlers.registerExam(ctx, "ex-dm")).rejects.toThrow("already");
  });
  it("scores a test on the server and allows one attempt", async () => {
    const ctx = await as(MEERA);
    const id = (await actionHandlers.startQuiz(ctx, "q-dbms-test")).redirect!.split("/").pop()!;
    const questions = await write.list("quiz_questions", { quiz_id: "q-dbms-test" });
    const result = await submitQuizAttempt(ctx, id, Object.fromEntries(questions.map((q) => [q.id, q.answer])));
    expect(result.message).toBe("You scored 3 of 3.");
    await expect(submitQuizAttempt(ctx, id, {})).rejects.toThrow("already submitted");
    await expect(actionHandlers.startQuiz(ctx, "q-dbms-test")).rejects.toThrow("already taken");
    await expect(actionHandlers.startQuiz(ctx, "q-cn-test")).rejects.toThrow("not open");
  });
  it("will not double-book a meeting slot", async () => {
    const slot = (await write.list("meeting_slots"))[0].id;
    await formHandlers.booking(await as(MEERA), { slotId: slot, topic: "Attendance" }, none);
    await expect(formHandlers.booking(await as(ARJUN), { slotId: slot, topic: "Marks" }, none)).rejects.toThrow("already booked");
  });
  it("stores survey answers without the student's ID, once", async () => {
    const ctx = await as(MEERA);
    const form = new FormData();
    form.set("pace", "4"); form.set("clarity", "5"); form.set("comment", "Good");
    await formHandlers.survey(ctx, { surveyId: "sur-dbms" }, form);
    const [response] = await write.list("survey_responses");
    expect(Object.keys(response).sort()).toEqual(["answers", "id", "survey_id"]);
    await expect(formHandlers.survey(ctx, { surveyId: "sur-dbms" }, form)).rejects.toThrow("already answered");
  });
  it("renews a loan unless it is overdue, and decides an offer once", async () => {
    const ctx = await as(MEERA);
    await actionHandlers.renewLoan(ctx, "loan-1");
    await expect(actionHandlers.renewLoan(ctx, "loan-2")).rejects.toThrow("Overdue");
    const [offer] = await ctx.db.list("offers");
    await actionHandlers.acceptOffer(ctx, offer.id);
    await expect(actionHandlers.declineOffer(ctx, offer.id)).rejects.toThrow("already answered");
  });
});

describe("form validation", () => {
  it("rejects weak or mismatched passwords", () => {
    expect(forms.reset.schema.safeParse({ password: "short", confirm: "short" }).success).toBe(false);
    expect(forms.reset.schema.safeParse({ password: "Longer123", confirm: "Longer124" }).success).toBe(false);
    expect(forms.reset.schema.safeParse({ password: "Longer123", confirm: "Longer123" }).success).toBe(true);
  });
  it("reads unchecked boxes as false", () => {
    expect(forms.settings.schema.parse({ notify_fees: "on" })).toMatchObject({ notify_fees: true, notify_notices: false });
  });
});
