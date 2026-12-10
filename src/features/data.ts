import "server-only";
import { UnconnectedScreenError } from "@/lib/portal/student-reader";
import { cache } from "react";
import { requireStudent } from "@/lib/auth";
import type { Row, TableName } from "@/lib/schema";
import { assignmentState } from "@/lib/domain/assignments";

/** Cached per request: the signed-in student's rows from one table. */
export const load = cache(async <K extends TableName>(table: K): Promise<Row<K>[]> => (await requireStudent()).db.list(table)) as <K extends TableName>(table: K) => Promise<Row<K>[]>;

export const byId = <T extends { id: string }>(rows: T[]) => new Map(rows.map((row) => [row.id, row]));
export const sortBy = <T>(rows: T[], key: (row: T) => string | number) => [...rows].sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0));
export const time = (value: string) => Date.parse(value);

export async function currentCourses() {
  const [{ student }, courses] = await Promise.all([requireStudent(), load("courses")]);
  return sortBy(courses.filter((c) => c.semester === student.semester), (c) => c.code);
}

export async function assignmentsWithState() {
  const [assignments, submissions, grades, courses] = await Promise.all([load("assignments"), load("submissions"), load("grades"), load("courses")]);
  const course = byId(courses);
  return sortBy(assignments, (a) => time(a.due_at)).map((assignment) => {
    const mine = sortBy(submissions.filter((s) => s.assignment_id === assignment.id), (s) => s.version);
    const grade = grades.find((g) => g.assignment_id === assignment.id);
    return { ...assignment, course: course.get(assignment.course_id)!, submissions: mine, latest: mine.at(-1), grade, state: assignmentState(assignment, mine, grade) };
  });
}

/** Faculty and mentor, and the tail of the latest conversation with one of them. */
export async function chatPreview(includeMessages = true) {
  const [contacts, messages] = await Promise.all([load("contacts"), includeMessages ? load("messages") : Promise.resolve([])]);
  const people = sortBy(contacts.filter((c) => c.role !== "alumni"), (c) => (c.role === "mentor" ? "" : c.name));
  const mail = sortBy(messages.filter((m) => people.some((p) => p.id === m.contact_id)), (m) => time(m.sent_at));
  const talking = people.find((p) => p.id === mail.at(-1)?.contact_id);
  return { people, talking, bubbles: mail.filter((m) => m.contact_id === talking?.id).slice(-3) };
}

/** Dashboard previews may be unavailable, but never silently turn a failed API into an empty list. */
export async function dashboardLoad<K extends TableName>(table:K):Promise<Row<K>[]> {
  try { return await load(table); }
  catch(error) { if(error instanceof UnconnectedScreenError)return [];throw error; }
}
