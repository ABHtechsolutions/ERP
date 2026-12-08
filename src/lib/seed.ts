// Sample data for "Sample College". Everything here is invented for demonstration.
// Dates are relative to `now`, so a freshly reset copy always has work due today.
import { schema, type Row, type Tables, type TableName } from "./schema.ts";

export const DEMO_PASSWORD = "Demo@12345";
export const MEERA = "00000000-0000-4000-8000-000000000041";
export const ARJUN = "00000000-0000-4000-8000-000000000042";

const dayFormat = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" });

export function buildSeed(now = new Date()): Tables {
  const today = dayFormat.format(now);
  const day = (offset: number) => new Date(Date.parse(`${today}T00:00:00Z`) + offset * 86_400_000).toISOString().slice(0, 10);
  const at = (offset: number, time = "09:00") => new Date(`${day(offset)}T${time}:00+05:30`).toISOString();
  const weekday = (offset: number) => new Date(`${day(offset)}T00:00:00Z`).getUTCDay();

  const t = Object.fromEntries(Object.keys(schema).map((name) => [name, []])) as unknown as Tables;
  let n = 0;
  const add = <K extends TableName>(name: K, row: Omit<Row<K>, "id"> & { id?: string }): string => {
    const id = row.id ?? `${name}-${++n}`;
    (t[name] as unknown[]).push({ ...row, id });
    return id;
  };

  // ---------- Students and courses
  const person = { program: "B.Tech Computer Science", department: "Computer Science and Engineering", semester: 5, section: "A", batch: "2023–2027", valid_until: day(540) };
  add("students", { ...person, id: MEERA, college_id: "SC23CS041", name: "Meera Nair", email: "meera.nair@students.example.com", phone: "9000000041", address: "Block B, Room 214, Sample College Hostel", date_of_birth: "2005-03-14", blood_group: "O+" });
  add("students", { ...person, id: ARJUN, college_id: "SC23CS042", name: "Arjun Das", email: "arjun.das@students.example.com", phone: "9000000042", address: "12 Sample Street", date_of_birth: "2005-07-02", blood_group: "B+" });

  const courses: [string, string, string, number, string, number][] = [
    ["dbms", "CS501", "Database Systems", 4, "Prof. R. Iyer", 5],
    ["os", "CS502", "Operating Systems", 4, "Prof. S. Menon", 5],
    ["cn", "CS503", "Computer Networks", 3, "Prof. A. Khan", 5],
    ["se", "CS504", "Software Engineering", 3, "Prof. L. Thomas", 5],
    ["dm", "CS401", "Discrete Mathematics", 4, "Prof. K. Rao", 4],
    ["ai", "CS505", "Artificial Intelligence", 3, "Prof. N. Bose", 5],
  ];
  for (const [id, code, name, credits, faculty, semester] of courses) add("courses", { id, code, name, credits, faculty, semester });
  for (const course_id of ["dbms", "os", "cn", "se", "dm"]) add("enrolments", { student_id: MEERA, course_id });
  for (const course_id of ["dbms", "os", "ai"]) add("enrolments", { student_id: ARJUN, course_id });

  add("emergency_contacts", { student_id: MEERA, name: "Lakshmi Nair", relation: "Mother", phone: "9000000100" });
  for (const student_id of [MEERA, ARJUN]) add("student_settings", { student_id, notify_assignments: true, notify_attendance: true, notify_notices: true, notify_fees: true });

  // ---------- Timetable (Monday to Saturday)
  const times = [["09:00", "09:50"], ["10:00", "10:50"], ["11:10", "12:00"], ["14:00", "15:40"]];
  const week = [["dbms", "os", "cn"], ["os", "se", "dbms"], ["cn", "dbms", "os"], ["se", "os", "cn"], ["dbms", "cn", "se"], ["se", "dbms"]];
  week.forEach((list, i) => list.forEach((course_id, j) => add("class_slots", {
    id: `slot-${i + 1}-${j}`, course_id, weekday: i + 1, start_time: times[j][0], end_time: times[j][1],
    room: { dbms: "A-101", os: "B-204", cn: "B-110", se: "C-302" }[course_id]!, join_url: course_id === "se" ? "https://example.com/sample-class-link" : null,
  })));
  // One cancellation and one room change on upcoming class days.
  const upcoming = [1, 2, 3, 4, 5, 6, 7].filter((o) => weekday(o) !== 0);
  add("class_changes", { course_id: week[weekday(upcoming[0]) - 1][0], slot_id: `slot-${weekday(upcoming[0])}-0`, date: day(upcoming[0]), kind: "cancelled", new_room: null, new_start: null, new_end: null, note: "Faculty on official duty" });
  add("class_changes", { course_id: week[weekday(upcoming[1]) - 1][1], slot_id: `slot-${weekday(upcoming[1])}-1`, date: day(upcoming[1]), kind: "moved", new_room: "C-101", new_start: null, new_end: null, note: "Room changed for this class only" });

  add("calendar_events", { date: day(8), end_date: day(12), title: "Mid-semester examinations", kind: "exam" });
  add("calendar_events", { date: day(15), end_date: null, title: "College holiday (sample)", kind: "holiday" });
  add("calendar_events", { date: day(24), end_date: day(31), title: "Winter break (sample)", kind: "holiday" });
  add("calendar_events", { date: day(40), end_date: null, title: "Last teaching day", kind: "academic" });

  add("notices", { course_id: null, title: "Mid-semester exam timetable published", body: "The timetable is on the Exams page. Report any clash to the Exam Cell.", source: "Exam Cell", published_at: at(-1, "11:00") });
  add("notices", { course_id: null, title: "Library closes at 6 PM on Friday", body: "Return and renewal desks close at 5:45 PM.", source: "Library", published_at: at(-3, "10:00") });
  add("notices", { course_id: "dbms", title: "Bring your lab record this week", body: "Records will be checked during the lab hour.", source: "Prof. R. Iyer", published_at: at(-2, "16:00") });
  add("notices", { course_id: "ai", title: "AI mini-project teams", body: "Send your team list by Friday.", source: "Prof. N. Bose", published_at: at(-2, "12:00") });

  add("notifications", { student_id: MEERA, title: "DBMS Unit 2 graded: 17 of 20", body: "Feedback is available.", link: "/assignments/a-dbms2", created_at: at(0, "07:30"), read_at: null });
  add("notifications", { student_id: MEERA, title: "Class change this week", body: "Check your timetable.", link: "/academics/timetable?view=week", created_at: at(-1, "17:00"), read_at: null });
  add("notifications", { student_id: MEERA, title: "Requirements document received", body: "Your submission was recorded.", link: "/assignments/a-se1", created_at: at(-1, "18:12"), read_at: at(-1, "19:00") });
  add("notifications", { student_id: ARJUN, title: "Welcome to the portal", body: "Check your timetable.", link: "/academics/timetable", created_at: at(-4), read_at: null });

  // ---------- Courses content
  const units: Record<string, string[]> = {
    dbms: ["Relational model", "ER modelling", "Normalisation", "Transactions"],
    os: ["Processes and threads", "CPU scheduling", "Memory management"],
    cn: ["Network layers", "Error detection", "IP addressing"],
    se: ["Process models", "Requirements", "Testing"],
    dm: ["Logic", "Graph theory"],
    ai: ["Search", "Knowledge representation"],
  };
  for (const [course_id, titles] of Object.entries(units)) titles.forEach((title, i) => {
    const unit_id = add("course_units", { id: `unit-${course_id}-${i + 1}`, course_id, position: i + 1, title, summary: `Unit ${i + 1} of the syllabus: ${title.toLowerCase()}.` });
    add("materials", { id: `note-${course_id}-${i + 1}`, course_id, unit_id, kind: "note", title: `${title}: notes`, url: null, body: `${title}\n\nSample study notes for demonstration. Replace with faculty material.`, minutes: null });
    if (i < 2) add("materials", { course_id, unit_id, kind: i === 0 ? "video" : "recording", title: i === 0 ? `${title}: video` : `${title}: recorded lecture`, url: "https://example.com/sample-video", body: null, minutes: i === 0 ? 18 : 50 });
  });
  for (const material_id of ["note-dbms-1", "note-dbms-2", "note-os-1", "note-cn-1"]) add("material_progress", { student_id: MEERA, material_id, done_at: at(-5) });

  // ---------- Assignments
  const assignments: [string, string, string, string, number, boolean, string][] = [
    ["a-dbms3", "dbms", "DBMS Unit 3: Normalisation", at(0, "23:59"), 20, true, "Normalise the library loan table to 3NF.\nList all functional dependencies.\nShow 1NF, 2NF and 3NF with keys marked."],
    ["a-os5", "os", "OS Lab 5: CPU scheduling", at(2, "17:00"), 10, false, "Implement FCFS and Round Robin.\nCompare average waiting time for the given process table."],
    ["a-cn3", "cn", "CN: Subnetting worksheet", at(6, "23:59"), 15, true, "Solve all ten subnetting questions.\nShow your working."],
    ["a-se1", "se", "SE: Requirements document", at(3, "23:59"), 20, true, "Write functional and non-functional requirements for the library system."],
    ["a-dbms2", "dbms", "DBMS Unit 2: ER modelling", at(-9, "23:59"), 20, false, "Draw an ER diagram for a hostel allocation system."],
    ["a-os4", "os", "OS Lab 4: Shell scripting", at(-16, "17:00"), 10, false, "Write the three shell scripts described in class."],
    ["a-cn2", "cn", "CN: Error detection", at(-22, "23:59"), 15, false, "Compute CRC for the given frames."],
  ];
  for (const [id, course_id, title, due_at, max_marks, allow_resubmit, instructions] of assignments)
    add("assignments", { id, course_id, title, instructions, due_at, max_marks, allow_resubmit, allow_late: false,
      attachment_name: id === "a-dbms3" ? "library_loan_table.txt" : null,
      attachment_body: id === "a-dbms3" ? "loan_id, member_id, member_name, book_id, book_title, author, loan_date, due_date" : null });

  const submit = (student_id: string, assignment_id: string, offset: number, receipt: string) => add("submissions", {
    student_id, assignment_id, version: 1, file_name: `${assignment_id}.pdf`, file_path: `${student_id}/seed-${assignment_id}.pdf`,
    file_size: 120_000, receipt_no: receipt, submitted_at: at(offset, "18:12"), is_late: false });
  submit(MEERA, "a-se1", -1, "SC-SUB-1001");
  submit(MEERA, "a-dbms2", -10, "SC-SUB-0903");
  submit(MEERA, "a-os4", -17, "SC-SUB-0702");
  submit(MEERA, "a-cn2", -23, "SC-SUB-0501");
  submit(ARJUN, "a-dbms2", -10, "SC-SUB-0904");
  add("grades", { student_id: MEERA, assignment_id: "a-dbms2", marks: 17, feedback: "Clear diagram. Mark the cardinality on the allocation relationship.", graded_at: at(0, "07:30") });
  add("grades", { student_id: MEERA, assignment_id: "a-os4", marks: 9, feedback: "Good work.", graded_at: at(-12) });
  add("grades", { student_id: MEERA, assignment_id: "a-cn2", marks: 13, feedback: "Recheck the third frame.", graded_at: at(-18) });
  add("grades", { student_id: ARJUN, assignment_id: "a-dbms2", marks: 14, feedback: "Missing two attributes.", graded_at: at(-2) });

  // ---------- Attendance: [course, classes held, classes attended]
  const attendance: [string, string, number, number][] = [
    [MEERA, "dbms", 25, 18], [MEERA, "os", 28, 26], [MEERA, "cn", 26, 22], [MEERA, "se", 20, 17], [ARJUN, "dbms", 25, 23], [ARJUN, "os", 28, 20],
  ];
  const classDays = Array.from({ length: 60 }, (_, i) => -(i + 1)).filter((o) => weekday(o) !== 0);
  for (const [student_id, course_id, held, attended] of attendance) for (let i = 0; i < held; i++)
    add("attendance", { id: `att-${student_id.slice(-2)}-${course_id}-${i}`, student_id, course_id, date: day(classDays[i]), status: i % 3 === 1 && Math.floor(i / 3) < held - attended ? "absent" : "present" });

  // ---------- Marks and results
  for (const course_id of ["dbms", "os", "cn", "se"]) {
    add("internal_marks", { student_id: MEERA, course_id, component: "Internal test 1", marks: course_id === "dbms" ? 34 : 41, max_marks: 50 });
    add("internal_marks", { student_id: MEERA, course_id, component: "Assignments", marks: 17, max_marks: 20 });
  }
  const semesters: [number, [string, string, number, string, number][]][] = [
    [1, [["MA101", "Engineering Mathematics I", 4, "A", 8], ["PH101", "Engineering Physics", 4, "A+", 9], ["CS101", "Programming in C", 4, "O", 10], ["HS101", "Communication Skills", 2, "A", 8]]],
    [2, [["MA102", "Engineering Mathematics II", 4, "B+", 7], ["CS201", "Data Structures", 4, "A+", 9], ["EC201", "Digital Electronics", 3, "A", 8], ["HS201", "Environmental Studies", 2, "A+", 9]]],
    [3, [["CS301", "Object Oriented Programming", 4, "A+", 9], ["CS302", "Computer Organisation", 4, "A", 8], ["MA301", "Probability and Statistics", 4, "B+", 7], ["CS303", "Web Technology", 3, "O", 10]]],
    [4, [["CS401", "Discrete Mathematics", 4, "F", 0], ["CS402", "Design of Algorithms", 4, "A", 8], ["CS403", "Theory of Computation", 3, "B+", 7], ["CS404", "Java Programming", 3, "A+", 9]]],
  ];
  for (const [semester, list] of semesters) for (const [course_code, course_name, credits, grade, grade_points] of list)
    add("results", { id: `res-${course_code}`, student_id: MEERA, semester, course_code, course_name, credits, grade, grade_points, exam_type: "regular" });
  add("results", { student_id: ARJUN, semester: 4, course_code: "CS402", course_name: "Design of Algorithms", credits: 4, grade: "B", grade_points: 6, exam_type: "regular" });

  // ---------- Quizzes
  add("quizzes", { id: "q-dbms-test", course_id: "dbms", title: "Normalisation test", kind: "test", minutes: 10, opens_at: at(-1), closes_at: at(2, "23:59") });
  add("quizzes", { id: "q-dbms-practice", course_id: "dbms", title: "SQL basics practice", kind: "practice", minutes: 15, opens_at: at(-30), closes_at: at(90) });
  add("quizzes", { id: "q-cn-test", course_id: "cn", title: "IP addressing test", kind: "test", minutes: 15, opens_at: at(4), closes_at: at(5) });
  const questions: [string, string, string[], number, string][] = [
    ["q-dbms-test", "Which normal form removes partial dependency?", ["1NF", "2NF", "3NF", "BCNF"], 1, "2NF removes partial dependency on a composite key."],
    ["q-dbms-test", "Which normal form removes transitive dependency?", ["1NF", "2NF", "3NF", "None"], 2, "3NF removes transitive dependency."],
    ["q-dbms-test", "A relation in 1NF must have:", ["Atomic values", "No keys", "One column", "No nulls"], 0, "Each value must be atomic."],
    ["q-dbms-practice", "Which clause filters grouped rows?", ["WHERE", "HAVING", "ORDER BY", "LIMIT"], 1, "HAVING filters groups; WHERE filters rows."],
    ["q-dbms-practice", "Which command removes a table's definition?", ["DELETE", "TRUNCATE", "DROP", "REMOVE"], 2, "DROP removes the table itself."],
    ["q-cn-test", "How many bits are in an IPv4 address?", ["16", "32", "64", "128"], 1, "IPv4 uses 32 bits."],
  ];
  questions.forEach(([quiz_id, prompt, options, answer, explanation], i) => add("quiz_questions", { quiz_id, position: i + 1, prompt, options, answer, explanation }));

  // ---------- Exams
  const exam = (id: string, course_id: string, offset: number, kind: "regular" | "supplementary", fee: number) =>
    add("exams", { id, course_id, kind, date: day(offset), start_time: "10:00", end_time: "13:00", fee, registration_closes_at: at(10, "17:00") });
  exam("ex-dbms", "dbms", 30, "regular", 600); exam("ex-os", "os", 32, "regular", 600); exam("ex-cn", "cn", 34, "regular", 600);
  exam("ex-se", "se", 36, "regular", 600); exam("ex-dm", "dm", 38, "supplementary", 900);
  for (const [i, exam_id] of ["ex-dbms", "ex-os"].entries()) {
    add("exam_registrations", { student_id: MEERA, exam_id, registered_at: at(-6) });
    add("seat_allocations", { student_id: MEERA, exam_id, hall: "Main Block, Hall 2", seat: `B-${14 + i}` });
    add("fee_items", { id: `fee-${exam_id}`, student_id: MEERA, title: `Exam fee: ${exam_id === "ex-dbms" ? "Database Systems" : "Operating Systems"}`, kind: "exam", amount: 600, due_date: day(-2), status: "paid", source_id: exam_id });
  }

  // ---------- Registration
  add("electives", { code: "CS611", name: "Machine Learning", credits: 3, faculty: "Prof. N. Bose", seats: 60, closes_at: at(12, "17:00") });
  add("electives", { code: "CS612", name: "Cloud Computing", credits: 3, faculty: "Prof. L. Thomas", seats: 60, closes_at: at(12, "17:00") });
  add("electives", { code: "CS613", name: "Cyber Security", credits: 3, faculty: "Prof. A. Khan", seats: 40, closes_at: at(12, "17:00") });

  // ---------- Fees
  add("fee_items", { id: "fee-tuition-1", student_id: MEERA, title: "Semester 5 tuition, instalment 1 of 2", kind: "tuition", amount: 42500, due_date: day(-60), status: "paid", source_id: null });
  add("fee_items", { id: "fee-tuition-2", student_id: MEERA, title: "Semester 5 tuition, instalment 2 of 2", kind: "tuition", amount: 42500, due_date: day(9), status: "due", source_id: null });
  add("fee_items", { id: "fee-fine-1", student_id: MEERA, title: "Library fine", kind: "fine", amount: 60, due_date: day(3), status: "due", source_id: null });
  add("fee_items", { id: "fee-arjun", student_id: ARJUN, title: "Semester 5 tuition, instalment 2 of 2", kind: "tuition", amount: 42500, due_date: day(9), status: "due", source_id: null });
  add("payment_orders", { id: "po-seed", student_id: MEERA, item_ids: ["fee-tuition-1"], amount: 42500, provider: "simulated", provider_order_id: "order_sample_1", status: "paid", created_at: at(-62) });
  add("payments", { id: "pay-seed", student_id: MEERA, order_id: "po-seed", provider_payment_id: "pay_sample_1", amount: 42500, receipt_no: "SC-RCT-2001", paid_at: at(-62) });

  // ---------- Scholarships, requests, documents
  add("scholarships", { id: "sch-merit", name: "Merit scholarship", amount: 20000, description: "For consistent academic performance.", min_cgpa: 8, min_attendance: 75, closes_at: at(20, "17:00"), documents_needed: "Latest marksheet" });
  add("scholarships", { id: "sch-support", name: "Student support grant", amount: 15000, description: "For students who need financial help.", min_cgpa: 6, min_attendance: 75, closes_at: at(25, "17:00"), documents_needed: "Income certificate" });
  add("requests", { student_id: MEERA, kind: "Bonafide certificate", details: "Needed for a bank account.", from_date: null, to_date: null, status: "approved", note: "Collect from the office or download here.", created_at: at(-14) });
  const doc = (id: string, student_id: string, kind: string, status: "pending" | "verified") => add("documents", { id, student_id, kind, file_name: `${id}.pdf`, file_path: `${student_id}/seed-${id}.pdf`, file_size: 90_000, mime: "application/pdf", status, note: null, uploaded_at: at(-30) });
  doc("doc-marks", MEERA, "Marksheet", "verified");
  doc("doc-income", MEERA, "Income certificate", "pending");
  doc("doc-arjun", ARJUN, "Marksheet", "verified");

  // ---------- Communication
  add("contacts", { id: "c-iyer", name: "Prof. R. Iyer", role: "faculty", department: "Computer Science", about: "Database Systems" });
  add("contacts", { id: "c-menon", name: "Prof. S. Menon", role: "faculty", department: "Computer Science", about: "Operating Systems" });
  add("contacts", { id: "c-mentor", name: "Prof. L. Thomas", role: "mentor", department: "Computer Science", about: "Your faculty mentor" });
  add("contacts", { id: "c-alum", name: "Rahul Verma", role: "alumni", department: "Batch of 2019", about: "Backend engineering. Open to career questions." });
  add("messages", { student_id: MEERA, contact_id: "c-mentor", from_student: false, body: "Please see me this week about your Database Systems attendance.", sent_at: at(-2, "15:00") });
  add("discussion_posts", { id: "post-1", course_id: "dbms", parent_id: null, author_name: "Arjun Das", title: "Difference between 3NF and BCNF?", body: "Can someone explain with an example?", created_at: at(-3) });
  add("discussion_posts", { course_id: "dbms", parent_id: "post-1", author_name: "Prof. R. Iyer", title: null, body: "In BCNF every determinant must be a candidate key. 3NF allows an exception when the dependent is a prime attribute.", created_at: at(-2) });
  for (const [contact_id, offset] of [["c-mentor", 2], ["c-mentor", 3], ["c-iyer", 4]] as const)
    add("meeting_slots", { contact_id, starts_at: at(offset, "16:00"), place: "Faculty room, Block C" });

  // ---------- Help
  add("tickets", { student_id: MEERA, subject: "ID card photo is wrong", category: "ID card", body: "The photo on my card is old.", status: "answered", reply: "Bring a new photo to the office.", created_at: at(-20) });
  for (const [question, answer, category] of [
    ["How do I reset my password?", "Use Forgot password on the sign-in screen.", "Account"],
    ["Can I resubmit an assignment?", "Yes, if the assignment allows it and the deadline has not passed.", "Assignments"],
    ["What attendance do I need?", "This portal warns below 75% in any subject.", "Attendance"],
    ["Where is my fee receipt?", "Open Fees, then choose a payment under Receipts.", "Fees"],
  ]) add("faqs", { question, answer, category });
  add("emergency_numbers", { label: "National emergency number (India)", number: "112", note: "Police, fire and ambulance" });
  for (const label of ["Campus security", "Medical room", "Anti-ragging contact", "Hostel warden office"])
    add("emergency_numbers", { label, number: "", note: "Number to be confirmed by the college" });

  // ---------- Library
  const books: [string, string, string, number][] = [
    ["Database System Concepts", "Silberschatz, Korth, Sudarshan", "9780078022159", 4], ["Operating System Concepts", "Silberschatz, Galvin, Gagne", "9781119800361", 3],
    ["Computer Networking: A Top-Down Approach", "Kurose, Ross", "9780136681557", 2], ["Software Engineering", "Ian Sommerville", "9780133943030", 2],
    ["Introduction to Algorithms", "Cormen, Leiserson, Rivest, Stein", "9780262046305", 1], ["Discrete Mathematics and Its Applications", "Kenneth Rosen", "9781259676512", 3],
  ];
  books.forEach(([title, author, isbn, copies], i) => add("books", { id: `book-${i + 1}`, title, author, isbn, copies, shelf: `CS-${i + 1}` }));
  add("loans", { id: "loan-1", student_id: MEERA, book_id: "book-1", issued_at: at(-11), due_date: day(3), returned_at: null, renewals: 0 });
  add("loans", { id: "loan-2", student_id: MEERA, book_id: "book-2", issued_at: at(-18), due_date: day(-4), returned_at: null, renewals: 0 });
  add("loans", { student_id: ARJUN, book_id: "book-5", issued_at: at(-3), due_date: day(11), returned_at: null, renewals: 0 });
  add("e_resources", { title: "Digital library (sample link)", kind: "E-books", url: "https://example.com/digital-library", description: "Replace with the college subscription." });
  add("e_resources", { title: "Question paper archive (sample link)", kind: "Past papers", url: "https://example.com/papers", description: "Previous semester papers." });

  // ---------- Hostel and transport
  add("hostel_allocations", { student_id: MEERA, block: "B", room: "214", bed: "2", warden: "Ms. P. George", warden_phone: "9000000200" });
  const menu = [["Poha", "Rice, rajma, curd", "Tea, biscuits", "Chapati, paneer curry"], ["Idli, sambar", "Rice, dal, poriyal", "Tea, vada", "Chapati, mixed vegetables"]];
  for (let w = 0; w < 7; w++) { const [breakfast, lunch, snacks, dinner] = menu[w % 2]; add("mess_menu", { weekday: w, breakfast, lunch, snacks, dinner }); }
  add("outpasses", { student_id: MEERA, leave_at: at(-8, "16:00"), return_at: at(-6, "19:00"), destination: "Home", reason: "Family function", status: "approved", created_at: at(-10) });
  add("complaints", { student_id: MEERA, category: "Electrical", description: "Ceiling fan is not working.", status: "in_progress", created_at: at(-3) });
  add("routes", { id: "route-1", number: "R1", name: "City Centre to Campus", stops: [{ name: "City Centre", time: "07:30" }, { name: "Lake Road", time: "07:50" }, { name: "Market", time: "08:10" }, { name: "Campus", time: "08:40" }] });
  add("routes", { id: "route-2", number: "R2", name: "Campus to City Centre", stops: [{ name: "Campus", time: "16:00" }, { name: "Market", time: "16:30" }, { name: "Lake Road", time: "16:50" }, { name: "City Centre", time: "17:10" }] });
  add("transport_passes", { student_id: MEERA, route_id: "route-1", stop: "Lake Road", valid_until: day(60), status: "approved" });

  // ---------- Placements
  add("career_profiles", { student_id: MEERA, headline: "Computer Science student interested in backend work", skills: "Java, SQL, Git", projects: "Library management system (course project)", links: "", resume_document_id: null });
  const opening = (id: string, company: string, role: string, kind: "internship" | "placement", pay: string, min_cgpa: number) =>
    add("openings", { id, company, role, kind, location: "Bengaluru", pay, min_cgpa, closes_at: at(14, "17:00"), description: "Sample opening for demonstration." });
  opening("op-1", "Sample Systems", "Backend intern", "internship", "₹25,000 per month", 7);
  opening("op-2", "Example Labs", "QA intern", "internship", "₹18,000 per month", 6);
  opening("op-3", "Demo Software", "Graduate engineer", "placement", "₹7,00,000 per year", 8.5);
  opening("op-4", "Placeholder Tech", "Support intern", "internship", "₹15,000 per month", 6);
  add("applications", { id: "app-1", student_id: MEERA, opening_id: "op-1", status: "shortlisted", applied_at: at(-9) });
  add("applications", { id: "app-2", student_id: MEERA, opening_id: "op-4", status: "offered", applied_at: at(-25) });
  add("interviews", { student_id: MEERA, application_id: "app-1", starts_at: at(5, "11:00"), mode: "In person", place: "Placement cell, Block A" });
  add("offers", { student_id: MEERA, application_id: "app-2", pay: "₹15,000 per month", respond_by: day(7), status: "open" });

  // ---------- Campus life
  add("clubs", { id: "club-code", name: "Coding Club", description: "Weekly problem solving and project nights." });
  add("clubs", { id: "club-lit", name: "Literary Society", description: "Debate, writing and quizzing." });
  add("clubs", { id: "club-green", name: "Green Campus Club", description: "Campus clean-up and planting." });
  add("memberships", { student_id: MEERA, club_id: "club-code", status: "approved" });
  add("events", { id: "ev-1", title: "Intro to Git workshop", club_id: "club-code", starts_at: at(5, "15:00"), venue: "Lab 3", description: "Bring a laptop.", capacity: 40 });
  add("events", { id: "ev-2", title: "Inter-department debate", club_id: "club-lit", starts_at: at(11, "14:00"), venue: "Seminar Hall", description: "Teams of two.", capacity: 80 });
  add("events", { id: "ev-0", title: "Campus clean-up drive", club_id: "club-green", starts_at: at(-12, "08:00"), venue: "Main gate", description: "Gloves provided.", capacity: 100 });
  add("event_registrations", { student_id: MEERA, event_id: "ev-0", created_at: at(-15), attended: true });
  add("certificates", { student_id: MEERA, title: "Participation: Campus clean-up drive", issued_on: day(-10), serial: "SC-CERT-3001" });

  // ---------- Feedback and alumni
  const rating = (id: string, label: string) => ({ id, label, type: "rating" as const });
  add("surveys", { id: "sur-dbms", course_id: "dbms", title: "Course feedback: Database Systems", questions: [rating("pace", "Pace of teaching"), rating("clarity", "Clarity of explanations"), { id: "comment", label: "Anything to improve?", type: "text" }], closes_at: at(18, "23:59") });
  add("surveys", { id: "sur-faculty", course_id: "os", title: "Faculty feedback: Prof. S. Menon", questions: [rating("preparation", "Preparation for class"), rating("support", "Help outside class"), { id: "comment", label: "Comments", type: "text" }], closes_at: at(18, "23:59") });
  add("surveys", { id: "sur-campus", course_id: null, title: "Campus facilities survey", questions: [rating("library", "Library"), rating("mess", "Mess"), { id: "comment", label: "Comments", type: "text" }], closes_at: at(30, "23:59") });
  for (const [department, status, note] of [
    ["Library", "blocked", "Return issued books and pay fines"], ["Accounts", "pending", "Tuition instalment is due"], ["Hostel", "pending", null], ["Department", "pending", null],
  ] as const) add("clearances", { student_id: MEERA, department, status, note });

  return t;
}
