// Stands in for faculty and admin actions, which this student-side app does not include.
import { sampleSystemDb } from "../src/lib/data/sample.ts";
import { adminClient, supabaseDb } from "../src/lib/data/supabase.ts";
import { find, type Writer } from "../src/lib/data/types.ts";
import type { TableName } from "../src/lib/schema.ts";
import { addDays, dayKey } from "../src/lib/domain/dates.ts";
import { libraryFine } from "../src/lib/domain/money.ts";

const db: Writer = process.env.DATA_SOURCE === "supabase" ? supabaseDb(adminClient()) : sampleSystemDb();
const reviewable = ["attendance_corrections", "revaluations", "enrolment_requests", "scholarship_applications", "requests", "refunds", "transport_passes", "outpasses", "memberships", "mentor_requests"] as const;
const [command, ...args] = process.argv.slice(2);

const stop = (message: string): never => { console.error(message); process.exit(1); };
const need = (count: number, usage: string) => { if (args.length < count) stop(`Usage: npm run staff -- ${command} ${usage}`); };
const one = async <K extends TableName>(table: K, id: string) => (await find(db, table, { id } as never)) ?? stop(`No ${table} row with id ${id}`);
const student = async (collegeId: string) => (await find(db, "students", { college_id: collegeId })) ?? stop(`No student ${collegeId}`);
const tell = (student_id: string, title: string, body: string, link: string) =>
  db.insert("notifications", { student_id, title, body, link, created_at: new Date().toISOString(), read_at: null });

switch (command) {
  case "pending": {
    for (const table of reviewable) for (const row of await db.list(table, { status: "pending" } as never)) console.log(`${table}  ${row.id}`);
    for (const row of await db.list("documents", { status: "pending" })) console.log(`documents  ${row.id}  ${row.kind}`);
    for (const row of await db.list("tickets", { status: "open" })) console.log(`tickets  ${row.id}  ${row.subject}`);
    break;
  }
  case "loans": {
    for (const loan of await db.list("loans", { returned_at: null })) console.log(`${loan.id}  ${loan.book_id}  due ${loan.due_date}`);
    break;
  }
  case "grade": {
    need(3, "<collegeId> <assignmentId> <marks> [feedback]");
    const person = await student(args[0]);
    const assignment = await one("assignments", args[1]);
    const marks = Number(args[2]);
    if (!(marks >= 0 && marks <= assignment.max_marks)) stop(`Marks must be from 0 to ${assignment.max_marks}`);
    if (!(await db.list("submissions", { student_id: person.id, assignment_id: assignment.id })).length) stop("That student has not submitted this assignment");
    const values = { marks, feedback: args[3] ?? "", graded_at: new Date().toISOString() };
    const existing = await find(db, "grades", { student_id: person.id, assignment_id: assignment.id });
    if (existing) await db.update("grades", existing.id, values);
    else await db.insert("grades", { student_id: person.id, assignment_id: assignment.id, ...values });
    await tell(person.id, `Marks published: ${assignment.title}`, `${marks} of ${assignment.max_marks}.`, `/assignments/${assignment.id}`);
    break;
  }
  case "cancel-class":
  case "move-class": {
    const moved = command === "move-class";
    need(moved ? 3 : 2, moved ? "<slotId> <YYYY-MM-DD> <room> [note]" : "<slotId> <YYYY-MM-DD> [note]");
    const slot = await one("class_slots", args[0]);
    await db.insert("class_changes", { course_id: slot.course_id, slot_id: slot.id, date: args[1], kind: moved ? "moved" : "cancelled",
      new_room: moved ? args[2] : null, new_start: null, new_end: null, note: args[moved ? 3 : 2] ?? "" });
    break;
  }
  case "review": {
    need(3, `<${reviewable.join("|")}> <id> <approved|rejected>`);
    const [table, id, status] = args as [(typeof reviewable)[number], string, "approved" | "rejected"];
    if (!reviewable.includes(table) || !["approved", "rejected"].includes(status)) stop("Unknown table or status");
    const row = await one(table, id);
    await db.update(table, id, { status } as never);
    if (status === "approved" && table === "attendance_corrections") await db.update("attendance", (await one("attendance_corrections", id)).attendance_id, { status: "present" });
    if (status === "approved" && table === "refunds") {
      const payment = await one("payments", (await one("refunds", id)).payment_id);
      const order = await one("payment_orders", payment.order_id);
      for (const item of order.item_ids) await db.update("fee_items", item, { status: "refunded" });
    }
    await tell(row.student_id, `Request ${status}`, table.replace(/_/g, " "), "/notifications");
    break;
  }
  case "verify-document": {
    need(2, "<id> <verified|rejected> [note]");
    if (args[1] !== "verified" && args[1] !== "rejected") stop("Status must be verified or rejected");
    const document = await one("documents", args[0]);
    await db.update("documents", document.id, { status: args[1] as "verified", note: args[2] ?? null });
    await tell(document.student_id, `Document ${args[1]}`, document.kind, "/more/documents");
    break;
  }
  case "reply-ticket": {
    need(2, "<id> <reply>");
    const ticket = await one("tickets", args[0]);
    await db.update("tickets", ticket.id, { reply: args[1], status: "answered" });
    await tell(ticket.student_id, "Reply to your ticket", ticket.subject, "/more/help");
    break;
  }
  case "return-book": {
    need(1, "<loanId>");
    const loan = await one("loans", args[0]);
    if (loan.returned_at) stop("Already returned");
    const book = await one("books", loan.book_id);
    const fine = libraryFine(loan.due_date, dayKey());
    await db.update("loans", loan.id, { returned_at: new Date().toISOString() });
    if (fine) {
      await db.insert("fee_items", { student_id: loan.student_id, title: `Library fine: ${book.title}`, kind: "fine", amount: fine, due_date: addDays(dayKey(), 7), status: "due", source_id: loan.id });
      await tell(loan.student_id, "Library fine added", `${book.title}: Rs ${fine}.`, "/fees");
    }
    break;
  }
  case "notice": {
    need(2, "<title> <body>");
    await db.insert("notices", { course_id: null, title: args[0], body: args[1], source: "College Office", published_at: new Date().toISOString() });
    break;
  }
  default:
    stop("Commands: pending, loans, grade, cancel-class, move-class, review, verify-document, reply-ticket, return-book, notice");
}
console.log("Done.");
