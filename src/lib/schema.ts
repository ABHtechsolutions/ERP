// Single source of truth for tables. TypeScript types, the SQL migration, row-level
// security and the sample-data access rules are all derived from this file.
// Keep it free of path aliases so Node scripts can import it directly.

export type Column<T = unknown> = { sql: string; nullable?: boolean; ref?: string; readonly _type?: T };

const col = <T>(sql: string): Column<T> => ({ sql });
const text = col<string>("text");
const int = col<number>("integer");
const num = col<number>("double precision");
const bool = col<boolean>("boolean");
const date = col<string>("date");
const stamp = col<string>("timestamptz");
const uuid = col<string>("uuid");
const json = <T>() => col<T>("jsonb");
const opt = <T>(c: Column<T>): Column<T | null> => ({ ...c, nullable: true }) as Column<T | null>;
const ref = (table: string): Column<string> => ({ ...text, ref: table });
const pick = <T extends string>() => col<T>("text");

/**
 * Who may read a row with the signed-in student's own credentials:
 *  public         any signed-in student
 *  self           the student's own profile row
 *  own            rows with their student_id
 *  enrolled       rows for a course they are enrolled in
 *  enrolledOrAll  as enrolled, plus college-wide rows (course_id is null)
 *  hidden         nobody; server code only
 * Students never write directly. All writes go through validated server code.
 */
export type Access = "public" | "self" | "own" | "enrolled" | "enrolledOrAll" | "hidden";

type Columns = Record<string, Column>;
type Table<C extends Columns> = { access: Access; columns: C; unique: string[][] };

const table = <C extends Columns>(access: Access, columns: C, unique: string[][] = []): Table<C> => ({ access, columns, unique });
const studentId = { ...uuid, ref: "students" } as Column<string>;
const own = <C extends Columns>(columns: C, unique: string[][] = []) =>
  table("own", { student_id: studentId, ...columns }, unique);

export type Status = "pending" | "approved" | "rejected";
export type Stop = { name: string; time: string };
export type Question = { id: string; label: string; type: "rating" | "text" };

export const schema = {
  // ---- Phase 1: account and academics
  students: table("self", {
    college_id: text, name: text, email: text, phone: text, address: text, program: text, department: text,
    semester: int, section: text, batch: text, date_of_birth: date, blood_group: text, valid_until: date,
  }, [["college_id"], ["email"]]),
  courses: table("enrolled", { code: text, name: text, credits: int, faculty: text, semester: int }),
  enrolments: own({ course_id: ref("courses") }, [["student_id", "course_id"]]),
  emergency_contacts: own({ name: text, relation: text, phone: text }),
  student_settings: own({ notify_assignments: bool, notify_attendance: bool, notify_notices: bool, notify_fees: bool }, [["student_id"]]),
  class_slots: table("enrolled", { course_id: ref("courses"), weekday: int, start_time: text, end_time: text, room: text, join_url: opt(text) }),
  class_changes: table("enrolled", {
    course_id: ref("courses"), slot_id: ref("class_slots"), date, kind: pick<"cancelled" | "moved">(),
    new_room: opt(text), new_start: opt(text), new_end: opt(text), note: text,
  }),
  calendar_events: table("public", { date, end_date: opt(date), title: text, kind: pick<"academic" | "holiday" | "exam">() }),
  notices: table("enrolledOrAll", { course_id: opt(ref("courses")), title: text, body: text, source: text, published_at: stamp }),
  notifications: own({ title: text, body: text, link: text, created_at: stamp, read_at: opt(stamp) }),
  course_units: table("enrolled", { course_id: ref("courses"), position: int, title: text, summary: text }),
  materials: table("enrolled", {
    course_id: ref("courses"), unit_id: ref("course_units"), kind: pick<"note" | "video" | "recording">(),
    title: text, url: opt(text), body: opt(text), minutes: opt(int),
  }),
  material_progress: own({ material_id: ref("materials"), done_at: stamp }, [["student_id", "material_id"]]),
  assignments: table("enrolled", {
    course_id: ref("courses"), title: text, instructions: text, due_at: stamp, max_marks: int,
    allow_resubmit: bool, allow_late: bool, attachment_name: opt(text), attachment_body: opt(text),
  }),
  submissions: own({
    assignment_id: ref("assignments"), version: int, file_name: text, file_path: text, file_size: int,
    receipt_no: text, submitted_at: stamp, is_late: bool,
  }, [["student_id", "assignment_id", "version"], ["receipt_no"]]),
  grades: own({ assignment_id: ref("assignments"), marks: num, feedback: text, graded_at: stamp }, [["student_id", "assignment_id"]]),
  attendance: own({ course_id: ref("courses"), date, status: pick<"present" | "absent">() }, [["student_id", "course_id", "date"]]),
  attendance_corrections: own({ attendance_id: ref("attendance"), reason: text, status: pick<Status>(), created_at: stamp }, [["attendance_id"]]),
  internal_marks: own({ course_id: ref("courses"), component: text, marks: num, max_marks: num }),
  results: own({
    semester: int, course_code: text, course_name: text, credits: int, grade: text, grade_points: int,
    exam_type: pick<"regular" | "supplementary">(),
  }),

  // ---- Phase 2: exams, money and services
  quizzes: table("enrolled", { course_id: ref("courses"), title: text, kind: pick<"test" | "practice">(), minutes: int, opens_at: stamp, closes_at: stamp }),
  quiz_questions: table("hidden", { quiz_id: ref("quizzes"), position: int, prompt: text, options: json<string[]>(), answer: int, explanation: text }),
  quiz_attempts: own({
    quiz_id: ref("quizzes"), started_at: stamp, submitted_at: opt(stamp), answers: opt(json<Record<string, number>>()),
    score: opt(int), total: opt(int),
  }),
  exams: table("enrolled", {
    course_id: ref("courses"), kind: pick<"regular" | "supplementary">(), date, start_time: text, end_time: text,
    fee: int, registration_closes_at: stamp,
  }),
  exam_registrations: own({ exam_id: ref("exams"), registered_at: stamp }, [["student_id", "exam_id"]]),
  seat_allocations: own({ exam_id: ref("exams"), hall: text, seat: text }, [["student_id", "exam_id"]]),
  revaluations: own({ result_id: ref("results"), reason: text, status: pick<Status>(), created_at: stamp }, [["result_id"]]),
  electives: table("public", { code: text, name: text, credits: int, faculty: text, seats: int, closes_at: stamp }),
  enrolment_requests: own({
    kind: pick<"semester" | "elective" | "add" | "drop">(), subject: text, ref_id: opt(text), reason: text,
    status: pick<Status>(), created_at: stamp,
  }),
  fee_items: own({
    title: text, kind: pick<"tuition" | "hostel" | "exam" | "transport" | "library" | "fine">(), amount: int, due_date: date,
    status: pick<"due" | "paid" | "refunded">(), source_id: opt(text),
  }),
  payment_orders: own({
    item_ids: json<string[]>(), amount: int, provider: pick<"simulated" | "razorpay">(), provider_order_id: text,
    status: pick<"created" | "paid" | "failed">(), created_at: stamp,
  }, [["provider_order_id"]]),
  payments: own({ order_id: ref("payment_orders"), provider_payment_id: text, amount: int, receipt_no: text, paid_at: stamp },
    [["order_id"], ["provider_payment_id"], ["receipt_no"]]),
  refunds: own({ payment_id: ref("payments"), amount: int, reason: text, status: pick<Status>(), created_at: stamp }, [["payment_id"]]),
  scholarships: table("public", {
    name: text, amount: int, description: text, min_cgpa: num, min_attendance: int, closes_at: stamp, documents_needed: text,
  }),
  scholarship_applications: own({
    scholarship_id: ref("scholarships"), statement: text, document_id: opt(ref("documents")), status: pick<Status>(), created_at: stamp,
  }, [["student_id", "scholarship_id"]]),
  requests: own({
    kind: text, details: text, from_date: opt(date), to_date: opt(date), status: pick<Status>(), note: opt(text), created_at: stamp,
  }),
  documents: own({
    kind: text, file_name: text, file_path: text, file_size: int, mime: text, status: pick<"pending" | "verified" | "rejected">(),
    note: opt(text), uploaded_at: stamp,
  }),
  contacts: table("public", { name: text, role: pick<"faculty" | "mentor" | "alumni">(), department: text, about: text }),
  messages: own({ contact_id: ref("contacts"), from_student: bool, body: text, sent_at: stamp }),
  discussion_posts: table("enrolled", {
    course_id: ref("courses"), parent_id: opt(text), author_name: text, title: opt(text), body: text, created_at: stamp,
  }),
  meeting_slots: table("public", { contact_id: ref("contacts"), starts_at: stamp, place: text }),
  bookings: own({ slot_id: ref("meeting_slots"), topic: text, created_at: stamp }, [["slot_id"]]),
  tickets: own({ subject: text, category: text, body: text, status: pick<"open" | "answered" | "closed">(), reply: opt(text), created_at: stamp }),
  faqs: table("public", { question: text, answer: text, category: text }),
  emergency_numbers: table("public", { label: text, number: text, note: text }),

  // ---- Phase 3: campus and career
  books: table("public", { title: text, author: text, isbn: text, copies: int, shelf: text }),
  loans: own({ book_id: ref("books"), issued_at: stamp, due_date: date, returned_at: opt(stamp), renewals: int }),
  reservations: own({ book_id: ref("books"), created_at: stamp }, [["student_id", "book_id"]]),
  e_resources: table("public", { title: text, kind: text, url: text, description: text }),
  hostel_allocations: own({ block: text, room: text, bed: text, warden: text, warden_phone: text }, [["student_id"]]),
  mess_menu: table("public", { weekday: int, breakfast: text, lunch: text, snacks: text, dinner: text }, [["weekday"]]),
  outpasses: own({ leave_at: stamp, return_at: stamp, destination: text, reason: text, status: pick<Status>(), created_at: stamp }),
  complaints: own({ category: text, description: text, status: pick<"open" | "in_progress" | "resolved">(), created_at: stamp }),
  routes: table("public", { number: text, name: text, stops: json<Stop[]>() }),
  transport_passes: own({ route_id: ref("routes"), stop: text, valid_until: date, status: pick<Status>() }),
  career_profiles: own({ headline: text, skills: text, projects: text, links: text, resume_document_id: opt(ref("documents")) }, [["student_id"]]),
  openings: table("public", {
    company: text, role: text, kind: pick<"internship" | "placement">(), location: text, pay: text, min_cgpa: num,
    closes_at: stamp, description: text,
  }),
  applications: own({
    opening_id: ref("openings"), status: pick<"applied" | "shortlisted" | "rejected" | "offered" | "accepted" | "declined">(), applied_at: stamp,
  }, [["student_id", "opening_id"]]),
  interviews: own({ application_id: ref("applications"), starts_at: stamp, mode: text, place: text }),
  offers: own({ application_id: ref("applications"), pay: text, respond_by: date, status: pick<"open" | "accepted" | "declined">() }, [["application_id"]]),
  clubs: table("public", { name: text, description: text }),
  memberships: own({ club_id: ref("clubs"), status: pick<Status>() }, [["student_id", "club_id"]]),
  events: table("public", { title: text, club_id: opt(ref("clubs")), starts_at: stamp, venue: text, description: text, capacity: int }),
  event_registrations: own({ event_id: ref("events"), created_at: stamp, attended: bool }, [["student_id", "event_id"]]),
  certificates: own({ title: text, issued_on: date, serial: text }, [["serial"]]),
  surveys: table("enrolledOrAll", { course_id: opt(ref("courses")), title: text, questions: json<Question[]>(), closes_at: stamp }),
  survey_completions: own({ survey_id: ref("surveys"), completed_on: date }, [["student_id", "survey_id"]]),
  // No student_id on purpose: answers are anonymous.
  survey_responses: table("hidden", { survey_id: ref("surveys"), answers: json<Record<string, string>>() }),
  clearances: own({ department: text, status: pick<"pending" | "cleared" | "blocked">(), note: opt(text) }),
  mentor_requests: own({ contact_id: ref("contacts"), message: text, status: pick<Status>(), created_at: stamp }, [["student_id", "contact_id"]]),
};

export type Schema = typeof schema;
export type TableName = keyof Schema;
type Value<C> = C extends Column<infer T> ? T : never;
export type Row<K extends TableName> = { id: string } & { [P in keyof Schema[K]["columns"]]: Value<Schema[K]["columns"][P]> };
export type Tables = { [K in TableName]: Row<K>[] };
export const tableNames = Object.keys(schema) as TableName[];

/** Tables ordered so that every referenced row is inserted before the rows that point to it. */
export function insertOrder(): TableName[] {
  const order: TableName[] = [];
  const visit = (name: TableName) => {
    if (order.includes(name)) return;
    for (const column of Object.values(schema[name].columns as Record<string, Column>)) if (column.ref && column.ref !== name) visit(column.ref as TableName);
    order.push(name);
  };
  tableNames.forEach(visit);
  return order;
}
