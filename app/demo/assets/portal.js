"use strict";

const $ = selector => document.querySelector(selector);
const view = $("#view");
const key = "abh-demo-session";
const academicViews = new Set(["attendance", "timetable", "leave", "notifications", "results", "exams", "courses", "notes", "support", "announcements", "fees", "documents"]);

function academicRoute(hash = location.hash) {
  const section = hash.slice(1);
  if (academicViews.has(section)) return {section};
  const detail = hash.match(/^#(leave|results|courses|announcements)\/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})(\/(?:materials|grades))?$/i);
  if (!detail) return null;
  const [, kind, id, materials] = detail;
  const sectionName = kind.toLowerCase();
  if (materials && sectionName !== "courses") return null;
  return {section: sectionName, id, materials: materials === "/materials", grades: materials === "/grades"};
}
let tokens = null;
let working = false;
let staffPermissions = new Set();
try { tokens = JSON.parse(sessionStorage.getItem(key)); } catch { /* Sign in again. */ }

function saveSession(value) {
  tokens = value;
  try {
    if (value) sessionStorage.setItem(key, JSON.stringify(value));
    else sessionStorage.removeItem(key);
  } catch { /* An in-memory session still works. */ }
}

function node(tag, content, css) {
  const el = document.createElement(tag);
  if (content !== undefined) el.textContent = content;
  if (css) el.className = css;
  return el;
}

function action(label, handler, css = "quiet") {
  const el = node("button", label, css);
  el.type = "button";
  el.addEventListener("click", () => run(handler, el));
  return el;
}

function feedback(text, mood = "") {
  const el = $("#feedback");
  el.textContent = text;
  el.className = "message " + mood;
  el.hidden = !text;
}

async function run(handler, control) {
  if (working) return;
  working = true;
  const hadSession = Boolean(tokens);
  if (control) control.disabled = true;
  view.setAttribute("aria-busy", "true");
  feedback("Loading…");
  try {
    const confirmation = await handler();
    feedback(confirmation || "", confirmation ? "success" : "");
  } catch (error) {
    if (hadSession && !tokens) signInScreen();
    feedback(error.message, "error");
  } finally {
    if (control) control.disabled = false;
    view.removeAttribute("aria-busy");
    working = false;
  }
}

async function request(path, {method = "GET", body, pdf, publicRoute = false, blob = false} = {}) {
  if (!publicRoute && !tokens) throw Error("Sign in to continue.");
  const send = () => fetch("/api/v1" + path, {
    method,
    headers: {
      ...(body !== undefined && {"Content-Type": "application/json"}),
      ...(pdf && {"Content-Type": "application/pdf"}),
      ...(!publicRoute && {Authorization: "Bearer " + tokens.access_token}),
    },
    body: pdf ?? (body === undefined ? undefined : JSON.stringify(body)),
  }).catch(() => { throw Error("Could not reach the localhost API. Check that the demo is running."); });
  let response = await send();
  if (response.status === 401 && !publicRoute) {
    try {
      saveSession(await request("/auth/refresh", {
        method: "POST", publicRoute: true, body: {refresh_token: tokens.refresh_token},
      }));
    } catch (error) {
      if (error.status === 401) {
        saveSession(null);
        throw Error("Your session expired. Sign in again.");
      }
      throw error;
    }
    response = await send();
  }
  if (!response.ok) {
    if (response.status === 401 && !publicRoute) saveSession(null);
    const {detail} = await response.json().catch(() => ({}));
    const message = typeof detail === "string" ? detail : Array.isArray(detail)
      ? detail.map(item => item.loc.at(-1) + " " + item.msg).join(". ") : "Request failed (" + response.status + ").";
    const error = Error(message);
    error.status = response.status;
    throw error;
  }
  if (blob) return response.blob();
  return response.status === 204 ? null : response.json();
}

function signInScreen() {
  document.body.classList.remove("dashboard-view");
  timetableSelection = undefined;
  staffPermissions.clear();
  if (assignmentRoute() !== null || academicRoute() !== null || Object.hasOwn(staffPages, location.hash.slice(1))) {
    history.replaceState(null, "", location.pathname + location.search);
  }
  $("#navigation").hidden = $("#staff-navigation").hidden = $("#mobile-navigation").hidden = $("#logout").hidden = view.hidden = true;
  $("#college").textContent = "ABH Tech Solutions";
  $("#login-screen").hidden = false;
  view.replaceChildren();
}

function render(section, ...children) {
  renderRoute(section, "#" + section, ...children);
}

function renderRoute(section, hash, ...children) {
  $("#staff-navigation").hidden = true;
  if (academicViews.has(section)) rememberLocation(hash);
  else if (section !== "assignments" && (assignmentRoute() !== null || academicRoute() !== null)) {
    rememberLocation("");
  }
  $("#login-screen").hidden = true;
  document.body.classList.toggle("dashboard-view", section === "dashboard");
  $("#navigation").hidden = $("#mobile-navigation").hidden = $("#logout").hidden = view.hidden = false;
  document.querySelectorAll("[data-view]").forEach(item => {
    if (item.dataset.view === section) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  });
  view.replaceChildren(...children);
}

function renderStaff(section, ...children) {
  const teacher = staffPermissions.has("assignment_review");
  $("#navigation").hidden = $("#mobile-navigation").hidden = true;
  $("#staff-navigation").hidden = !teacher;
  $("#login-screen").hidden = true;
  $("#logout").hidden = view.hidden = false;
  $("#college").textContent = teacher ? "Teacher workspace" : "Staff workspace";
  document.body.classList.remove("dashboard-view");
  for (const item of document.querySelectorAll("[data-staff-view]")) {
    if (item.dataset.staffView === "student-services") item.hidden = staffPermissions.size < 2;
    if (item.dataset.staffView === section) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  view.replaceChildren(...children);
  rememberLocation("#" + section);
}

function courseRows(courses, empty = "No published courses are assigned to you.") {
  const list = node("div", undefined, "course-list");
  if (!courses.length) list.append(node("p", empty, "muted"));
  for (const course of courses) {
    const row = action("", () => coursePage(course.id), "course-row");
    const name = node("div");
    name.append(node("strong", course.title), node("br"), node("small", course.code + " · " + course.term));
    const progress = node("progress");
    progress.max = course.total || 1;
    progress.value = course.completed;
    progress.setAttribute("aria-label", course.title + " progress");
    row.append(name, node("span", course.completed + " / " + course.total + " lessons", "badge"), progress);
    list.append(row);
  }
  return list;
}

function dateKey(date, timeZone) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(date);
  const values = Object.fromEntries(parts.map(({type, value}) => [type, value]));
  return [values.year, values.month, values.day].join("-");
}

function shiftDate(day, offset) {
  const date = new Date(day + "T00:00:00Z");
  date.setUTCDate(date.getUTCDate() + offset);
  return date.toISOString().slice(0, 10);
}

function dataTable(headers, rows) {
  const table = node("table");
  const header = table.createTHead().insertRow();
  for (const title of headers) {
    const cell = node("th", title);
    cell.scope = "col";
    header.append(cell);
  }
  const body = table.createTBody();
  for (const values of rows) {
    const row = body.insertRow();
    for (const value of values) {
      const cell = row.insertCell();
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value;
    }
  }
  const container = node("div", undefined, "table-wrap");
  container.append(table);
  return container;
}

function saveDownload(blob, filename) {
  const link = node("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function percent(value) {
  return value == null ? "—" : value + "%";
}

async function dashboard() {
  const {student, courses, attendance: attendanceSummary, today, upcoming_assignments, upcoming_quizzes, unread_notifications,
    upcoming_exams, recent_results, support_requests, announcements, fees_due_paise} = await request("/me/dashboard");
  const upcoming = [...(upcoming_assignments ?? []), ...(upcoming_quizzes ?? []).map(item => ({...item, isQuiz: true}))]
    .sort((first, second) => Date.parse(first.due_at) - Date.parse(second.due_at)).slice(0, 3);
  // Static assets can update before a running API process has been restarted.
  const subjects = upcoming.some(item => !item.course_title)
    ? new Map((await request("/me/assignments")).map(item => [item.id, item.course_title]))
    : null;
  $("#college").textContent = student.institution;
  const timeZone = today?.timezone;
  const currentTime = new Date();
  const day = dateKey(currentTime, timeZone);
  const intro = node("section", undefined, "dashboard-welcome");
  const welcome = node("div");
  welcome.append(node("h1", "Welcome back, " + student.name.trim().split(/\s+/)[0]),
    node("p", [student.program, student.semester == null ? null : "Semester " + student.semester]
      .filter(Boolean).join(" · ")));
  const date = node("time", new Intl.DateTimeFormat("en-IN", {
    timeZone, weekday: "long", day: "numeric", month: "long",
  }).format(currentTime));
  date.dateTime = day;
  const inbox = action(unread_notifications ? "Notifications (" + unread_notifications + ")" : "Notifications",
    () => notificationsPage(), "dashboard-inbox");
  if (unread_notifications) inbox.setAttribute("aria-label", "Notifications, " + unread_notifications + " unread");
  const welcomeActions = node("div", undefined, "dashboard-welcome-actions");
  welcomeActions.append(date, inbox);
  intro.append(welcome, welcomeActions);

  const schedule = dashboardPanel("Today's schedule", "Full timetable", () => timetablePage());
  const clock = new Intl.DateTimeFormat("en-IN", {timeZone, hour: "numeric", minute: "2-digit", hour12: true});
  if (!today?.sessions.length) schedule.append(node("p",
    today ? "No classes scheduled today." : "Timetable unavailable.", "dashboard-empty"));
  for (const session of today?.sessions || []) {
    const start = new Date(session.starts_at);
    const time = dateKey(start, timeZone) === day ? clock.format(start) : formatDate(session.starts_at, timeZone);
    const status = {rescheduled: "Rescheduled", cancelled: "Cancelled"}[session.status];
    const row = action("", () => classPage(session.id, timeZone), "dashboard-class");
    const startsAt = node("time", time, "dashboard-time");
    startsAt.dateTime = session.starts_at;
    const details = node("span", undefined, "dashboard-item");
    details.append(node("strong", session.course_title));
    const context = [status, session.classroom].filter(Boolean).join(" · ");
    if (context) details.append(node("small", context));
    row.append(startsAt, details);
    schedule.append(row);
  }

  const deadlines = dashboardPanel("Assignments and quizzes due", "All assignments", assignmentsPage);
  if (!upcoming.length) deadlines.append(node("p",
    upcoming_assignments ? "No upcoming assessment deadlines." : "Assessment deadlines unavailable.", "dashboard-empty"));
  for (const item of upcoming) {
    const due = new Date(item.due_at);
    const dueDay = dateKey(due, timeZone);
    const label = dueDay === day ? "Today" : dueDay === shiftDate(day, 1) ? "Tomorrow"
      : new Intl.DateTimeFormat("en-IN", {timeZone, day: "numeric", month: "short"}).format(due);
    const row = action("", () => item.isQuiz ? quizPage(item) : assignmentPage(item.id), "dashboard-deadline");
    const title = node("span", undefined, "dashboard-item");
    title.append(node("strong", item.title));
    const subject = [item.course_title ?? subjects?.get(item.id), item.isQuiz ? "Quiz" : null].filter(Boolean).join(" · ");
    if (subject) title.append(node("small", subject));
    const dueDate = node("time", label + " · " + clock.format(due));
    dueDate.dateTime = item.due_at;
    row.append(title, dueDate);
    deadlines.append(row);
  }

  const attendance = dashboardPanel("Attendance", "Subject breakdown", () => attendancePage());
  const overall = attendanceSummary?.overall;
  const stats = node("div", undefined, "dashboard-attendance");
  stats.append(overall?.percentage == null
    ? node("span", "No attendance recorded yet.")
    : node("strong", percent(overall.percentage)));
  if (attendanceSummary?.minimum_percentage != null) {
    stats.append(node("span", "College minimum " + percent(attendanceSummary.minimum_percentage)));
  }
  if (overall?.below_minimum) stats.append(node("span", "Below the college minimum", "dashboard-warning"));
  attendance.append(stats);

  const courseSection = dashboardPanel("Continue learning", "My courses", coursesPage);
  const courseGrid = node("div", undefined, "dashboard-course-grid");
  if (courses.length) courseSection.append(courseGrid);
  else courseSection.append(node("p", "No published courses are assigned to you.", "dashboard-empty"));
  for (const course of courses) {
    const incomplete = course.completed < course.total;
    const row = action("", incomplete ? () => resumeCourse(course.id) : () => coursePage(course.id), "dashboard-course");
    const progress = node("progress");
    progress.max = course.total || 1;
    progress.value = course.completed;
    progress.setAttribute("aria-label", course.title + " progress");
    row.append(node("small", course.code), node("strong", course.title), progress,
      node("span", course.total ? course.completed + " of " + course.total + " lessons complete" : "No lessons published"),
      node("span", incomplete ? "Resume lesson" : "View course", "dashboard-course-action"));
    courseGrid.append(row);
  }

  const overview = node("div", undefined, "dashboard-overview");
  overview.append(schedule, deadlines);
  const quickAccess = dashboardPanel("Quick access");
  const shortcuts = node("div", undefined, "dashboard-shortcuts");
  for (const [label, handler] of [
    ["Assignments", assignmentsPage], ["Courses", coursesPage], ["Attendance", () => attendancePage()],
    ["Results", () => examsResultsPage()], ["Exams", () => examsResultsPage(0, 0, true)],
    ["Leave requests", () => leavePage()], ["Profile", profile],
  ]) {
    shortcuts.append(action(label, handler, "dashboard-shortcut"));
  }
  quickAccess.append(shortcuts);
  const exams = dashboardPanel("Upcoming exams", "Exam schedule", () => examsResultsPage(0, 0, true));
  if (!upcoming_exams?.length) exams.append(node("p", "No upcoming published exams.", "dashboard-empty"));
  for (const item of upcoming_exams ?? []) {
    exams.append(node("p", item.title + " · " + formatDate(item.starts_at, timeZone), "dashboard-empty"));
  }
  const grades = dashboardPanel("Recent grades", "Published results", () => examsResultsPage());
  if (!recent_results?.length) grades.append(node("p", "No results have been published.", "dashboard-empty"));
  for (const result of recent_results ?? []) {
    grades.append(action(result.semester + (result.sgpa == null ? "" : " · SGPA " + result.sgpa),
      () => resultPage(result.id), "dashboard-deadline"));
  }
  const academics = node("div", undefined, "dashboard-overview");
  academics.append(exams, grades);
  const supportPanel = dashboardPanel("Support requests", "Support", supportPage);
  if (!support_requests?.length) supportPanel.append(node("p", "You have no support requests.", "dashboard-empty"));
  for (const ticket of support_requests ?? []) supportPanel.append(action(ticket.subject + " · " + ticketStatus(ticket.status),
    () => openTicket(ticket.id), "dashboard-deadline"));
  academics.append(supportPanel);
  const news = dashboardPanel("Announcements", "All announcements", announcementsPage);
  if (!announcements?.length) news.append(node("p", "No announcements have been published for you.", "dashboard-empty"));
  for (const item of announcements ?? []) news.append(action(item.title,
    () => announcementsPage(item.id), "dashboard-deadline"));
  academics.append(news);
  const fees = dashboardPanel("Fees due", "Fees and payments", feesPage);
  fees.append(node("p", fees_due_paise == null ? "Fee balance unavailable."
    : fees_due_paise ? rupees(fees_due_paise) + " outstanding" : "No outstanding fees.", "dashboard-empty"));
  academics.append(fees);
  render("dashboard", intro, overview, attendance, courseSection, quickAccess, academics);
}

function dashboardPanel(title, label, handler) {
  const panel = node("section", undefined, "dashboard-panel");
  const heading = node("div", undefined, "dashboard-panel-heading");
  heading.append(node("h2", title));
  if (handler) heading.append(action(label, handler, "dashboard-link"));
  panel.append(heading);
  return panel;
}

async function attendancePage(offset = 0) {
  const size = 25;
  const summary = await request("/me/attendance");
  const history = await request("/me/attendance/history?" + new URLSearchParams({limit: size + 1, offset}));
  const current = node("section", undefined, "card");
  const heading = node("div", undefined, "section-title");
  heading.append(node("h2", "Attendance"), action("Apply for leave", () => leavePage()));
  current.append(heading, node("p",
    "Overall attendance: " + percent(summary.overall.percentage) +
    (summary.minimum_percentage == null ? "" : " · Minimum " + percent(summary.minimum_percentage))));
  if (summary.overall.below_minimum) current.append(node("p", "Your attendance is below the college minimum.", "message error"));
  if (summary.courses.length) {
    current.append(dataTable(["Course", "Present", "Absent", "Late", "Excused", "Attendance"], summary.courses.map(course => [
      course.course_code + " · " + course.course_title, course.present, course.absent, course.late, course.excused,
      percent(course.percentage) + (course.below_minimum ? " · Below minimum" : ""),
    ])));
  } else current.append(node("p", "No published attendance courses.", "muted"));
  const records = node("section", undefined, "card");
  records.append(node("h2", "Daily history"));
  if (history.length) {
    records.append(dataTable(["Date", "Course", "Status", "Remarks"], history.slice(0, size).map(entry => [
      entry.class_date, entry.course_title, entry.status, entry.remarks || "—",
    ])));
  } else records.append(node("p", "No published attendance records.", "muted"));
  const paging = node("div", undefined, "lesson-actions");
  if (offset) paging.append(action("Previous records", () => attendancePage(offset - size)));
  if (history.length > size) paging.append(action("Next records", () => attendancePage(offset + size)));
  records.append(paging);
  render("attendance", current, records);
}

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(Error("Could not read the selected file."));
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1]);
    reader.readAsDataURL(file);
  });
}

async function leavePage(offset = 0) {
  const size = 25;
  const requests = await request("/me/leave-requests?" + new URLSearchParams({limit: size + 1, offset}));
  const card = node("section", undefined, "card");
  card.append(node("h2", "Apply for leave"));
  const form = node("form", undefined, "profile-form");
  for (const [field, label] of [["starts_on", "From"], ["ends_on", "Through"]]) {
    const group = node("label", label);
    const input = node("input");
    input.type = "date";
    input.name = field;
    input.required = true;
    group.append(input);
    form.append(group);
  }
  const reasonLabel = node("label", "Reason");
  const reason = node("textarea");
  reason.name = "reason";
  reason.required = true;
  reason.maxLength = 1000;
  reason.rows = 3;
  reasonLabel.append(reason);
  const proofLabel = node("label", "Supporting PDF (optional, up to 5 MB)");
  const proof = node("input");
  proof.type = "file";
  proof.accept = ".pdf,application/pdf";
  proofLabel.append(proof);
  const submit = node("button", "Submit leave request", "primary");
  submit.type = "submit";
  form.append(reasonLabel, proofLabel, submit);
  let submissionKey = crypto.randomUUID();
  form.addEventListener("input", () => { submissionKey = crypto.randomUUID(); });
  form.addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      const body = Object.fromEntries(new FormData(form));
      if (body.ends_on < body.starts_on) throw Error("End date must be on or after the start date.");
      body.submission_key = submissionKey;
      const file = proof.files[0];
      if (file) {
        if (file.size > 5 * 1024 * 1024) throw Error("The PDF proof must be 5 MB or smaller.");
        body.proof = {filename: file.name, data: await readFileAsBase64(file)};
      }
      const saved = await request("/me/leave-requests", {method: "POST", body});
      await leaveDetail(saved.id);
      return "Leave request submitted.";
    }, submit);
  });
  card.append(form);
  const history = node("section", undefined, "card");
  history.append(node("h2", "Your requests"));
  if (!requests.length) history.append(node("p", "No leave requests yet.", "muted"));
  for (const item of requests.slice(0, size)) {
    history.append(action(item.starts_on + " to " + item.ends_on + " · " + item.status,
      () => leaveDetail(item.id), "lesson-row"));
  }
  const paging = node("div", undefined, "lesson-actions");
  if (offset) paging.append(action("Previous requests", () => leavePage(offset - size)));
  if (requests.length > size) paging.append(action("Next requests", () => leavePage(offset + size)));
  history.append(paging);
  render("leave", card, history);
}

async function leaveDetail(id) {
  const item = await request("/me/leave-requests/" + id);
  const card = node("section", undefined, "card");
  card.append(node("h2", "Leave request"), node("p", item.status, "badge"),
    node("p", item.starts_on + " to " + item.ends_on), node("p", item.reason, "lesson-copy"),
    node("p", "Submitted " + formatDate(item.submitted_at)));
  if (item.proof_filename) card.append(node("p", "Proof: " + item.proof_filename));
  if (item.review_note) card.append(node("p", item.review_note, "lesson-copy"));
  renderRoute("leave", "#leave/" + id, action("Back to leave requests", () => leavePage(), "quiet back"), card);
}

async function notificationsPage(offset = 0) {
  const size = 25;
  const items = await request("/me/notifications?" + new URLSearchParams({limit: size + 1, offset}));
  const card = node("section", undefined, "card");
  const heading = node("div", undefined, "section-title");
  heading.append(node("h2", "Notifications"));
  if (items.length) {
    heading.append(action("Mark all as read", async () => {
      await request("/me/notifications/read-all", {method: "PUT"});
      await notificationsPage(offset);
      return "Notifications marked as read.";
    }));
  }
  card.append(heading);
  if (!items.length) card.append(node("p", "No notifications to show.", "muted"));
  for (const item of items.slice(0, size)) {
    const row = action("", async () => {
      if (!item.read_at) await request("/me/notifications/" + item.id + "/read", {method: "PUT"});
      try {
        if (item.assignment_id) await assignmentPage(item.assignment_id);
        else if (item.leave_request_id) await leaveDetail(item.leave_request_id);
        else if (item.kind === "support_response") await openTicket(item.record_id);
        else if (item.kind === "document_decision") await documentsPage(item.record_id);
        else if (item.kind === "payment_outcome") await feesPage(item.record_id);
        else if (["fee_invoice_issued","fee_due","fee_adjusted","fee_refund_recorded"].includes(item.kind)) await feesPage();
        else if (item.kind === "exam_changed" || item.kind === "hall_ticket_ready") await examsResultsPage(0, 0, true);
        else if (item.kind === "timetable_changed") await timetablePage();
        else if (item.kind === "course_published") await coursePage(item.record_id);
        else if (item.kind === "result_published") await resultPage(item.record_id);
        else if (item.kind === "announcement_published") await announcementsPage(item.record_id);
        else if (item.kind === "attendance_published") {
          const [mark] = await request("/me/attendance/history?session_id=" + item.record_id);
          if (!mark) throw Object.assign(new Error(), {status: 404});
          const record = node("section", undefined, "card");
          record.append(node("h2", mark.course_title + " attendance"),
            node("p", mark.class_date + " · " + mark.status), node("p", mark.remarks || "No remarks."));
          render("attendance", action("All attendance", () => attendancePage()), record);
        }
      } catch (error) {
        if (error.status !== 404) throw error;
        await notificationsPage(offset);
        return "This record is unavailable.";
      }
    }, "lesson-row");
    const title = node("div");
    const labels = {assignment_published: "New assignment published", assignment_feedback: "Assignment feedback released",
      attendance_published: "Attendance published", support_response: "Support ticket updated",
      document_decision: "Document decision available", payment_outcome: "Payment status updated",
      fee_invoice_issued: "New fee invoice", fee_due: "Fee payment reminder",
      fee_adjusted: "Fee adjustment applied", fee_refund_recorded: "Refund recorded",
      exam_changed: "Exam schedule or eligibility updated", hall_ticket_ready: "Hall ticket available",
      timetable_changed: "Class timetable changed", course_published: "Course published", result_published: "Result published",
      announcement_published: "New announcement", leave_decision: "Leave request reviewed"};
    title.append(node("strong", labels[item.kind] ?? (item.assignment_id ? "Assignment submitted" : "Leave request submitted")),
      node("br"), node("small", formatDate(item.created_at)));
    row.append(title, node("span", item.read_at ? "Read" : "New", "badge"));
    card.append(row);
  }
  const paging = node("div", undefined, "lesson-actions");
  if (offset) paging.append(action("Previous notifications", () => notificationsPage(offset - size)));
  if (items.length > size) paging.append(action("Next notifications", () => notificationsPage(offset + size)));
  card.append(paging);
  render("notifications", card);
}

async function examsResultsPage(examOffset = 0, resultOffset = 0, examsFirst = false) {
  const size = 25;
  const exams = await request("/me/exams?" + new URLSearchParams({limit: size + 1, offset: examOffset}));
  const results = await request("/me/results?" + new URLSearchParams({limit: size + 1, offset: resultOffset}));
  const schedule = node("section", undefined, "card");
  schedule.append(node("h2", "Exam schedule"));
  if (exams.length) {
    schedule.append(dataTable(["Exam", "Starts", "Ends", "Room", "Status", "Eligibility", "Hall ticket"], exams.slice(0, size).map(exam => [
      exam.title, formatDate(exam.starts_at), formatDate(exam.ends_at), exam.room || "—", exam.status, exam.eligibility,
      exam.hall_ticket_available ? action("Download hall ticket", async () => {
        const pdf = await request("/me/exams/" + exam.id + "/hall-ticket", {blob: true});
        saveDownload(pdf, "hall-ticket-" + exam.id + ".pdf");
      }) : "Unavailable",
    ])));
  } else schedule.append(node("p", "No exam schedules have been published for you.", "muted"));
  const examPaging = node("div", undefined, "lesson-actions");
  if (examOffset) examPaging.append(action("Previous exams", () => examsResultsPage(examOffset - size, resultOffset, examsFirst)));
  if (exams.length > size) examPaging.append(action("Next exams", () => examsResultsPage(examOffset + size, resultOffset, examsFirst)));
  schedule.append(examPaging);
  const grades = node("section", undefined, "card");
  grades.append(node("h2", "Published results"));
  if (!results.length) grades.append(node("p", "No results have been published for you.", "muted"));
  else grades.append(action("Download transcript", async () => {
    saveDownload(await request("/me/results/transcript", {blob: true}), "transcript.pdf");
  }));
  for (const result of results.slice(0, size)) {
    grades.append(action(result.semester + " · " + formatDate(result.published_at),
      () => resultPage(result.id, examOffset, resultOffset, examsFirst), "lesson-row"));
  }
  const resultPaging = node("div", undefined, "lesson-actions");
  if (resultOffset) resultPaging.append(action("Previous results", () => examsResultsPage(examOffset, resultOffset - size, examsFirst)));
  if (results.length > size) resultPaging.append(action("Next results", () => examsResultsPage(examOffset, resultOffset + size, examsFirst)));
  grades.append(resultPaging);
  const sections = examsFirst ? [schedule, grades] : [grades, schedule];
  renderRoute("results", examsFirst ? "#exams" : "#results", ...sections);
}

async function resultPage(id, examOffset = 0, resultOffset = 0, examsFirst = false) {
  const path = "/me/results/" + id;
  const [result, revaluations] = await Promise.all([request(path), request(path + "/revaluations")]);
  const card = node("section", undefined, "card");
  card.append(node("h2", result.semester + " results"),
    node("p", "SGPA: " + (result.sgpa ?? "—") + " · CGPA: " + (result.cgpa ?? "—") + " · Scale: " + result.gpa_scale));
  if (result.promotion_status) card.append(node("p", result.promotion_status, "badge"));
  card.append(action("Download marksheet", async () => {
    saveDownload(await request("/me/results/" + id + "/marksheet", {blob: true}), "marksheet-" + id + ".pdf");
  }));
  if (result.courses.length) {
    card.append(dataTable(["Course", "Internal", "External", "Total", "Grade"], result.courses.map(course => [
      course.course_code + " · " + course.course_title, course.internal_marks ?? "—",
      course.external_marks ?? "—", course.total_marks ?? "—", course.grade ?? "—",
    ])));
  } else card.append(node("p", "No course marks are attached to this result.", "muted"));
  card.append(node("h3", "Revaluation"));
  for (const entry of revaluations) {
    const course = result.courses.find(item => item.offering_id === entry.offering_id);
    card.append(node("p", (course?.course_title ?? "Course") + " · " + entry.status + " · " + entry.reason));
    if (entry.decision_note) card.append(node("p", entry.decision_note, "lesson-copy"));
    if (entry.corrected_result_id) {
      card.append(action("View corrected result", () => resultPage(entry.corrected_result_id)));
    }
  }
  const eligible = result.courses.filter(course => !revaluations.some(entry => entry.offering_id === course.offering_id));
  if (eligible.length) {
    const form = node("form", undefined, "profile-form");
    const courseInput = node("select");
    for (const course of eligible) courseInput.add(new Option(course.course_title, course.offering_id));
    const reason = node("textarea");
    reason.required = true;
    reason.maxLength = 1000;
    const courseLabel = node("label", "Course");
    courseLabel.append(courseInput);
    const reasonLabel = node("label", "Reason for revaluation");
    reasonLabel.append(reason);
    const submit = node("button", "Apply for revaluation", "primary");
    submit.type = "submit";
    form.append(courseLabel, reasonLabel, submit);
    form.addEventListener("submit", event => {
      event.preventDefault();
      run(async () => {
        await request(path + "/revaluations", {method: "POST",
          body: {offering_id: courseInput.value, reason: reason.value}});
        await resultPage(id, examOffset, resultOffset, examsFirst);
        return "Revaluation requested.";
      }, submit);
    });
    card.append(form);
  }
  renderRoute("results", "#results/" + id,
    action("Back to exams and results", () => examsResultsPage(examOffset, resultOffset, examsFirst), "quiet back"), card);
}

function scheduledSessions(schedule) {
  const list = node("div", undefined, "course-list");
  if (!schedule.sessions.length) list.append(node("p", "No classes in this date range.", "muted"));
  for (const session of schedule.sessions) {
    const line = action("", () => classPage(session.id, schedule.timezone), "lesson-row");
    const title = node("div");
    title.append(node("strong", session.title), node("br"), node("small",
      session.course_code + " · " + formatDate(session.starts_at, schedule.timezone)));
    if (session.original_starts_at) {
      title.append(node("br"), node("small", "Originally " + formatDate(session.original_starts_at, schedule.timezone)));
    }
    line.append(title, node("span", session.status, "badge"));
    list.append(line);
  }
  return list;
}

let timetableSelection;

async function timetablePage(selection = timetableSelection) {
  const isInitial = !selection;
  let start = selection?.start || dateKey(new Date());
  const length = selection?.length || 7;
  let end = shiftDate(start, length - 1);
  let schedule = await request("/me/timetable?" + new URLSearchParams({start, end}));
  const localToday = dateKey(new Date(), schedule.timezone);
  if (isInitial && localToday !== start) {
    start = localToday;
    end = shiftDate(start, length - 1);
    schedule = await request("/me/timetable?" + new URLSearchParams({start, end}));
  }
  timetableSelection = {start, length};
  const card = node("section", undefined, "card");
  const form = node("form", undefined, "academic-filter");
  const dateLabel = node("label", "Starting date");
  const dateInput = node("input");
  dateInput.type = "date";
  dateInput.required = true;
  dateInput.value = start;
  dateLabel.append(dateInput);
  const rangeLabel = node("label", "Range");
  const range = node("select");
  for (const [days, label] of [[1, "Day"], [7, "Week"], [31, "31 days"]]) {
    const option = node("option", label);
    option.value = days;
    range.append(option);
  }
  range.value = length;
  rangeLabel.append(range);
  const apply = node("button", "Show classes", "primary");
  form.append(dateLabel, rangeLabel, apply);
  form.addEventListener("submit", event => {
    event.preventDefault();
    run(() => timetablePage({start: dateInput.value, length: Number(range.value)}), apply);
  });
  const exports = node("div", undefined, "lesson-actions");
  for (const [format, label] of [["csv", "Download CSV"], ["ics", "Download calendar"]]) {
    exports.append(action(label, async () => {
      const blob = await request("/me/timetable/export?" + new URLSearchParams({start, end, format}), {blob: true});
      saveDownload(blob, "timetable." + format);
    }));
  }
  card.append(node("h2", "Timetable"), form, node("p", start + " to " + end + " · " + schedule.timezone, "muted"),
    scheduledSessions(schedule), exports);
  render("timetable", card);
}

async function classPage(id, timeZone) {
  const session = await request("/me/timetable/" + id);
  const card = node("section", undefined, "card");
  card.append(node("h2", session.title), node("p", session.course_title), node("p", session.status, "badge"),
    node("p", "From " + formatDate(session.starts_at, timeZone) + " to " + formatDate(session.ends_at, timeZone)));
  if (session.original_starts_at) card.append(node("p", "Original start: " + formatDate(session.original_starts_at, timeZone)));
  if (session.instructor_name) card.append(node("p", "Instructor: " + session.instructor_name));
  if (session.classroom) card.append(node("p", "Room: " + session.classroom));
  if (session.status !== "cancelled" && session.live_url?.startsWith("https://")) {
    const link = node("a", "Join class");
    link.href = session.live_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    card.append(link);
  }
  render("timetable", action("Back to timetable", () => timetablePage(), "quiet back"), card);
}

async function coursesPage() {
  const courses = await request("/me/courses");
  const card = node("section", undefined, "card");
  const filter = node("input");
  filter.type = "search";
  filter.placeholder = "Filter courses";
  filter.setAttribute("aria-label", "Filter courses");
  const filterPanel = node("div", undefined, "academic-filter");
  const semesters = node("select");
  semesters.add(new Option("All semesters", ""));
  for (const [id, label] of new Map(courses.map(course => [course.term_id, course.term]))) {
    if (id) semesters.add(new Option(label, id));
  }
  const elective = node("input");
  elective.type = "checkbox";
  const termLabel = node("label", "Semester");
  termLabel.append(semesters);
  const electiveLabel = node("label", "Electives only");
  electiveLabel.append(elective);
  const completed = node("input");
  completed.type = "checkbox";
  const completedLabel = node("label", "Completed courses only");
  completedLabel.append(completed);
  filterPanel.append(termLabel, electiveLabel, completedLabel);
  const results = node("div");
  const display = () => {
    const term = filter.value.trim().toLowerCase();
    const matching = courses.filter(course =>
      (!semesters.value || course.term_id === semesters.value) && (!elective.checked || course.elective)
      && (!completed.checked || (course.total > 0 && course.completed === course.total))
      && (course.title + " " + course.code).toLowerCase().includes(term));
    results.replaceChildren(courseRows(matching, "No courses match your filters."));
  };
  filter.addEventListener("input", display);
  semesters.addEventListener("change", display);
  elective.addEventListener("change", display);
  completed.addEventListener("change", display);
  display();
  const heading = node("div", undefined, "section-title");
  heading.append(node("h2", "My courses"), filter);
  card.append(heading, filterPanel, results);
  render("courses", card);
}

async function coursePage(id, showMaterials = false) {
  renderCourse(await request("/me/courses/" + id), showMaterials);
}

async function resumeCourse(id) {
  const course = await request("/me/courses/" + id);
  const next = course.lessons.find(lesson => !lesson.completed);
  if (next) return lessonPage(id, next.id);
  renderCourse(course);
}

function renderCourse(course, showMaterials = false) {
  const card = node("section", undefined, "card");
  const section = node("nav", undefined, "course-sections");
  section.setAttribute("aria-label", "Course sections");
  for (const [label, materials] of [["Overview", false], ["Materials", true]]) {
    const button = action(label, () => renderCourse(course, materials), "quiet");
    if (materials === showMaterials) button.setAttribute("aria-current", "page");
    section.append(button);
  }
  section.append(action("Grades", () => courseGradesPage(course.id), "quiet"));
  card.append(node("p", course.code + " · " + course.term, "eyebrow"), node("h2", course.title), section,
    action("Ask a doubt", () => supportPage(course.id)));
  if (showMaterials) {
    const lessons = course.lessons.filter(lesson => lesson.materials?.length);
    card.append(node("h3", "Notes and resources"));
    if (!lessons.length) card.append(node("p", "No files have been published for this course.", "muted"));
    for (const lesson of lessons) {
      const group = node("section", undefined, "course-materials");
      group.append(node("h4", lesson.title), node("p", lesson.unit, "muted"));
      const files = node("div", undefined, "lesson-actions");
      const path = "/me/courses/" + course.id + "/lessons/" + lesson.id;
      for (const item of lesson.materials) files.append(materialDownload(path, item));
      group.append(files);
      card.append(group);
    }
  } else {
    card.append(node("p", course.syllabus), node("p", course.completed + " of " + course.total + " lessons completed"));
    if (course.lessons.some(lesson => lesson.materials?.length)) {
      card.append(action("Download notes", () => renderCourse(course, true)));
    }
    if (!course.lessons.length) card.append(node("p", "No lessons have been published.", "muted"));
    for (const lesson of course.lessons) {
      const row = action("", () => lessonPage(course.id, lesson.id), "lesson-row");
      const title = node("div");
      title.append(node("strong", lesson.title), node("br"), node("small", lesson.unit));
      row.append(title, node("span", lesson.completed ? "Completed" : "Open lesson", "badge"));
      card.append(row);
    }
  }
  renderRoute("courses", "#courses/" + course.id + (showMaterials ? "/materials" : ""),
    action("All courses", coursesPage, "quiet back"), card);
}

async function courseGradesPage(id) {
  const [course, grades] = await Promise.all([request("/me/courses/" + id), request("/me/courses/" + id + "/grades")]);
  const card = node("section", undefined, "card");
  card.append(node("h2", course.title + " grades"),
    action("Overview", () => renderCourse(course)), action("Materials", () => renderCourse(course, true)));
  if (![...grades.assignments, ...grades.quizzes].some(item => item.score != null)) {
    card.append(node("p", "No grades have been published yet.", "muted"));
  }
  const rows = [
    ...grades.assignments.map(item => [action(item.title, () => assignmentPage(item.id)), "Assignment",
      item.score == null ? (["Submitted", "Under review"].includes(item.status) ? "Awaiting grading" : item.status)
        : item.score + " / " + item.maximum_marks, item.feedback || "—"]),
    ...grades.quizzes.map(item => [item.title, "Quiz",
      item.score == null ? "No score yet" : item.score + " / " + item.maximum_marks, "—"]),
  ];
  if (rows.length) card.append(dataTable(["Assessment", "Type", "Result", "Feedback"], rows));
  renderRoute("courses", "#courses/" + id + "/grades", action("All courses", coursesPage, "quiet back"), card);
}

async function lessonPage(courseId, lessonId) {
  const path = "/me/courses/" + courseId + "/lessons/" + lessonId;
  renderLesson(await request(path), path, courseId);
}

function materialDownload(path, item) {
  return action("Download " + item.filename, async () => {
    const blob = await request(path + "/materials/" + item.id, {blob: true});
    saveDownload(blob, item.filename);
  });
}

function renderLesson(lesson, path, courseId) {
  const card = node("section", undefined, "card");
  card.append(node("span", lesson.completed ? "Completed" : "Lesson", "badge"), node("h2", lesson.title),
    node("p", lesson.body, "lesson-copy"));
  if (lesson.media_url?.startsWith("https://")) {
    if (lesson.media_type === "video") {
      const video = node("video");
      video.controls = true;
      video.preload = "metadata";
      video.src = lesson.media_url;
      video.style.maxWidth = "100%";
      card.append(video);
    }
    const link = node("a", "Open " + (lesson.media_type === "pdf" ? "PDF" : lesson.media_type));
    link.href = lesson.media_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    const resource = node("p");
    resource.append(link);
    card.append(resource);
  }
  const actions = node("div", undefined, "lesson-actions");
  for (const item of lesson.materials) actions.append(materialDownload(path, item));
  actions.append(action("Ask a doubt", () => supportPage(courseId, lesson.title)));
  if (!lesson.completed) {
    actions.append(action("Mark as complete", async () => {
      const updated = await request(path + "/completion", {method: "PUT"});
      renderLesson(updated, path, courseId);
      if (updated.completed) return "Lesson completion was saved.";
    }, "primary"));
  }
  if (lesson.next_lesson_id) {
    actions.append(action("Next lesson", () => lessonPage(courseId, lesson.next_lesson_id)));
  }
  card.append(actions);
  render("courses", action("Course details", () => coursePage(courseId), "quiet back"), card);
}

async function profile() {
  const student = await request("/me/profile");
  const card = node("section", undefined, "card");
  const fields = node("dl", undefined, "profile-summary");
  for (const [label, value] of [["Name", student.name], ["Roll number", student.roll_number],
    ["Program", student.program], ["Semester", student.semester], ["Email", student.email || "Unavailable"]]) {
    const item = node("div");
    item.append(node("dt", label), node("dd", value));
    fields.append(item);
  }
  const form = node("form", undefined, "profile-form");
  for (const [name, label] of [["mobile", "Mobile number"], ["emergency_contact", "Emergency phone"], ["address", "Address"]]) {
    const field = node("input");
    field.name = name;
    field.type = name === "address" ? "text" : "tel";
    field.maxLength = name === "address" ? 300 : 25;
    field.value = student[name] || "";
    const group = node("label", label);
    group.append(field);
    form.append(group);
  }
  const save = node("button", "Save profile", "primary");
  save.type = "submit";
  form.append(save);
  form.addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      const body = Object.fromEntries(Array.from(new FormData(form), ([key, value]) => [key, value.trim() || null]));
      body.email_notifications = form.elements.email_notifications.checked;
      body.sms_notifications = form.elements.sms_notifications.checked;
      await request("/me/profile", {method: "PATCH", body});
      return "Profile changes were saved.";
    }, save);
  });
  for (const [name, label] of [["email_notifications", "Email notifications"], ["sms_notifications", "SMS notifications"]]) {
    const check = node("input");
    check.type = "checkbox";
    check.name = name;
    check.checked = student[name];
    const setting = node("label", label);
    setting.append(check);
    form.insertBefore(setting, save);
  }
  card.append(node("h2", "My profile"), fields, form, action("Change password", () => setupPassword(false)));
  render("profile", card);
}

function formatDate(date, timeZone) {
  return new Intl.DateTimeFormat(undefined, {
    year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short", timeZone,
  }).format(new Date(date));
}

function assignmentRoute() {
  if (location.hash === "#assignments") return "";
  if (/^#quiz-attempt-[0-9a-f-]{36}$/i.test(location.hash)) return "";
  return location.hash.match(/^#assignment-([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$/i)?.[1] ?? null;
}

function rememberLocation(hash) {
  if (location.hash !== hash) {
    history.pushState(null, "", location.pathname + location.search + hash);
  }
}

async function assignmentsPage(selectedSubject = "", selectedStatus = "") {
  const [assignments, quizzes] = await Promise.all([request("/me/assignments"), request("/me/quizzes")]);
  const card = node("section", undefined, "card");
  const entries = [
    ...assignments.map(item => ({...item, open: (subject, status) => assignmentPage(item.id, subject, status)})),
    ...quizzes.map(item => ({
      ...item, quiz: true,
      status: item.active_attempt ? "In progress" : item.score != null ? "Graded"
        : item.can_start ? "Pending" : "Closed",
      open: (subject, status) => quizPage(item, subject, status),
    })),
  ].sort((a, b) => Date.parse(a.due_at) - Date.parse(b.due_at));
  card.append(node("h2", "Assignments and quizzes"));
  const subjects = new Map(entries.map(item => [item.course_code, item.course_title]));
  const filter = node("div", undefined, "academic-filter");
  const subjectLabel = node("label", "Subject");
  const subject = node("select");
  subject.add(new Option("All subjects", ""));
  for (const [code, title] of [...subjects].sort(([a], [b]) => a.localeCompare(b))) {
    subject.add(new Option(code + " · " + title, code));
  }
  subject.value = subjects.has(selectedSubject) ? selectedSubject : "";
  subjectLabel.append(subject);
  const statusLabel = node("label", "Status");
  const status = node("select");
  status.add(new Option("All statuses", ""));
  for (const name of ["Pending", "Draft saved", "Submitted", "Under review", "Graded", "Resubmit", "Overdue",
    "In progress", "Closed"]) status.add(new Option(name));
  status.value = selectedStatus;
  statusLabel.append(status);
  filter.append(subjectLabel, statusLabel);
  const list = node("div");
  const showEntries = () => {
    const matching = entries.filter(item => (!subject.value || item.course_code === subject.value)
      && (!status.value || item.status === status.value));
    list.replaceChildren(...matching.map(item => {
      const row = action("", () => item.open(subject.value, status.value), "lesson-row");
      const title = node("span");
      title.append(node("strong", item.title), node("br"),
        node("small", (item.quiz ? "Quiz · " : "") + item.course_code + " · Due " + formatDate(item.due_at)));
      if (item.score != null) title.append(node("br"), node("small", "Score: " + item.score + "/" + item.maximum_marks));
      else if (item.quiz) title.append(node("br"), node("small", item.attempts_used + "/" + item.attempt_limit + " attempts used"));
      else if (item.maximum_marks != null) title.append(node("br"), node("small", "Maximum marks: " + item.maximum_marks));
      row.append(title, node("span", item.status, "badge"));
      return row;
    }));
    if (!matching.length) list.append(node("p", "No assessments match these filters.", "muted"));
  };
  subject.addEventListener("change", showEntries);
  status.addEventListener("change", showEntries);
  showEntries();
  card.append(filter, list);
  render("assignments", card);
  rememberLocation("#assignments");
}

async function assignmentPage(id, subject = "", status = "") {
  const path = "/me/assignments/" + id;
  const assignment = await request(path);
  const card = node("section", undefined, "card");
  card.append(node("p", assignment.course_code + " · " + assignment.course_title, "eyebrow"),
    node("h2", assignment.title), node("span", assignment.status, "badge"),
    node("p", "Due " + formatDate(assignment.due_at)));
  if (assignment.maximum_marks != null) card.append(node("p", "Maximum marks: " + assignment.maximum_marks));
  if (assignment.attempt_limit != null) card.append(node("p", "Maximum attempts: " + assignment.attempt_limit));
  if (assignment.late_until) card.append(node("p", "Late submissions accepted until " + formatDate(assignment.late_until)));
  if (assignment.score != null) card.append(node("p", "Score: " + assignment.score + "/" + assignment.maximum_marks));
  if (assignment.feedback) card.append(node("h3", "Teacher feedback"), node("p", assignment.feedback, "lesson-copy"));
  if (assignment.resubmit_until) card.append(node("p", "Resubmit by " + formatDate(assignment.resubmit_until)));
  card.append(node("p", assignment.instructions, "lesson-copy"));
  if (assignment.submission) {
    card.append(node("h3", "Latest submission receipt"));
    if (assignment.submission.receipt_id) card.append(node("p", "Submission ID: " + assignment.submission.receipt_id));
    card.append(node("p", "File: " + assignment.submission.filename),
      node("p", "Submitted " + formatDate(assignment.submission.submitted_at)));
    if (assignment.submission.comment) {
      card.append(node("h3", "Submission comment"), node("p", assignment.submission.comment, "lesson-copy"));
    }
    if (assignment.previous_submissions?.length) {
      const history = node("details");
      const attempts = node("ul");
      for (const receipt of assignment.previous_submissions) {
        const entry = node("li");
        entry.append(node("strong", receipt.filename),
          node("p", "Attempt " + receipt.attempt_number + " · " + formatDate(receipt.submitted_at)),
          node("p", "Submission ID: " + receipt.receipt_id));
        attempts.append(entry);
      }
      history.append(node("summary", "Earlier submissions"), attempts);
      card.append(history);
    }
  }
  if (assignment.can_submit) {
    const form = node("form", undefined, "profile-form");
    const formats = assignment.file_types.map(type => type.toUpperCase()).join(", ");
    const label = node("label", "Upload your work (" + formats + ", up to 5 MB)");
    const upload = node("input");
    upload.type = "file";
    upload.accept = assignment.file_types.map(type => "." + type).join(",");
    label.append(upload);
    const commentLabel = node("label", "Submission comment (optional)");
    const comment = node("textarea");
    comment.maxLength = 2000;
    comment.rows = 3;
    comment.value = assignment.draft?.comment || "";
    commentLabel.append(comment);
    const submit = node("button", assignment.status === "Resubmit" ? "Resubmit assignment" : "Submit assignment", "primary");
    submit.type = "submit";
    const save = async draft => {
      const file = upload.files[0];
      const body = {comment: comment.value};
      if (file) {
        if (file.size > 5 * 1024 * 1024) throw Error("The file must be 5 MB or smaller.");
        body.attachment = {filename: file.name, data: await readFileAsBase64(file)};
      }
      if (!draft && !file && !assignment.draft?.filename) throw Error("Choose a file before submitting.");
      await request(path + (draft ? "/draft" : "/submission"), {method: draft ? "PUT" : "POST", body});
      await assignmentPage(id, subject, status);
      return draft ? "Draft saved." : "Assignment submitted.";
    };
    if (assignment.draft) {
      const file = assignment.draft.filename ? " · " + assignment.draft.filename : "";
      form.append(node("p", "Draft saved " + formatDate(assignment.draft.updated_at) + file));
    }
    const controls = node("div", undefined, "lesson-actions");
    controls.append(action("Save draft", () => save(true)), submit);
    form.append(label, commentLabel, controls);
    form.addEventListener("submit", event => {
      event.preventDefault();
      run(() => save(false), submit);
    });
    card.append(form);
  } else {
    card.append(node("p", "Submissions are closed for this assignment.", "muted"));
  }
  render("assignments", action("Back to assignments", () => assignmentsPage(subject, status), "quiet back"), card);
  rememberLocation("#assignment-" + id);
}

function quizPage(quiz, subject, status) {
  const card = node("section", undefined, "card");
  card.append(node("h2", quiz.title),
    node("p", quiz.course_title + " · Due " + formatDate(quiz.due_at)),
    node("p", quiz.duration_minutes + " minutes · " + quiz.attempts_used + " of " + quiz.attempt_limit + " attempts used"));
  if (quiz.active_attempt) {
    card.append(action("Resume quiz", () => openQuizAttempt(quiz.active_attempt, subject, status), "primary"));
  } else if (quiz.can_start) {
    card.append(action("Start timed quiz", async () => {
      const attempt = await request("/me/quizzes/" + quiz.id + "/attempts", {method: "POST"});
      renderQuizAttempt(attempt, subject, status);
    }, "primary"));
  }
  if (!quiz.active_attempt && quiz.latest_attempt) {
    card.append(action("View last attempt", () => openQuizAttempt(quiz.latest_attempt, subject, status)));
  }
  render("assignments", action("Back to assignments", () => assignmentsPage(subject, status), "quiet back"), card);
  rememberLocation("#assignments");
}

async function openQuizAttempt(id, subject = "", status = "") {
  renderQuizAttempt(await request("/me/quiz-attempts/" + id), subject, status);
}

function renderQuizAttempt(attempt, subject, status) {
  const card = node("section", undefined, "card");
  card.append(node("h2", attempt.title), node("p", "Attempt " + attempt.attempt_number));
  if (attempt.submitted_at) {
    card.append(node("p", "Submitted " + formatDate(attempt.submitted_at)),
      node("strong", "Score: " + attempt.score + "/" + attempt.maximum_marks));
  } else if (!attempt.questions.length) {
    card.append(node("p", "This attempt expired before it was submitted.", "muted"));
  } else {
    card.append(node("p", "Submit before " + formatDate(attempt.expires_at)));
    const clock = node("p");
    clock.setAttribute("role", "timer");
    card.append(clock);
    const form = node("form", undefined, "quiz-form");
    for (const question of attempt.questions) {
      const fieldset = node("fieldset");
      fieldset.append(node("legend", question.position + ". " + question.prompt));
      question.choices.forEach((choice, index) => {
        const label = node("label");
        const input = node("input");
        input.type = "radio";
        input.name = String(question.position);
        input.value = String(index + 1);
        label.append(input, document.createTextNode(choice));
        fieldset.append(label);
      });
      form.append(fieldset);
    }
    const submit = node("button", "Submit quiz", "primary");
    submit.type = "submit";
    const renderClock = () => {
      const seconds = Math.max(0, Math.ceil((Date.parse(attempt.expires_at) - Date.now()) / 1000));
      clock.textContent = seconds
        ? Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0") + " remaining"
        : "Time expired";
      return seconds;
    };
    renderClock();
    const timer = setInterval(() => {
      if (!clock.isConnected || !renderClock()) clearInterval(timer);
    }, 1000);
    form.append(submit);
    form.addEventListener("submit", event => {
      event.preventDefault();
      run(async () => {
        const answers = Object.fromEntries([...new FormData(form)].map(([key, value]) => [key, Number(value)]));
        const result = await request("/me/quiz-attempts/" + attempt.id, {method: "PUT", body: {answers}});
        renderQuizAttempt(result, subject, status);
        return "Quiz submitted.";
      }, submit);
    });
    card.append(form);
  }
  render("assignments", action("Back to assignments", () => assignmentsPage(subject, status), "quiet back"), card);
  rememberLocation("#quiz-attempt-" + attempt.id);
}

async function assignmentReviewPage() {
  const path = "/staff/assignment-reviews";
  const rows = await request(path);
  const heading = node("section", undefined, "card");
  heading.append(node("h2", "Assignment review"));
  if (!rows.length) heading.append(node("p", "No submissions are available for your assigned courses.", "muted"));
  const cards = rows.map(item => {
    const card = node("section", undefined, "card");
    card.append(node("h3", item.title), node("p", item.student + " · " + item.status),
      action("Download " + item.filename, async () => {
        const file = await request(path + "/" + item.receipt_id + "/file", {blob: true});
        saveDownload(file, item.filename);
      }));
    if (item.comment) card.append(node("p", "Student comment: " + item.comment));
    if (item.score != null) card.append(node("p", "Score: " + item.score + "/" + item.maximum_marks));
    if (item.feedback) card.append(node("p", "Feedback: " + item.feedback));
    if (item.resubmit_until) card.append(node("p", "Resubmit by " + formatDate(item.resubmit_until)));
    if (["Submitted", "Under review"].includes(item.status)) card.append(reviewForm(path, item));
    return card;
  });
  renderStaff("assignment-review", heading, ...cards);
}

function ticketStatus(status) {
  return {in_progress: "In progress", resolved: "Resolved", closed: "Closed"}[status];
}

async function supportPage(courseId = null, lessonTitle = "") {
  const tickets = await request("/me/support");
  const card = node("section", undefined, "card");
  card.append(node("h2", courseId ? "Ask a doubt" : "Support and course doubts"));
  const fields = [["subject", "Subject", "text"], ["body", "Description", "textarea"], ["file", "Attachment (optional)", "file", false]];
  const form = ticketForm(fields, courseId, lessonTitle);
  card.append(form, node("h3", "Your requests"));
  const visible = courseId ? tickets.filter(ticket => ticket.offering_id === courseId) : tickets;
  if (!visible.length) card.append(node("p", "No requests to show.", "muted"));
  for (const ticket of visible) card.append(action(ticket.subject + " · " + ticketStatus(ticket.status),
    () => openTicket(ticket.id), "lesson-row"));
  render("support", card);
}

function ticketForm(fields, courseId, lessonTitle) {
  const form = node("form", undefined, "profile-form");
  const key = crypto.randomUUID();
  const entries = {};
  const category = node("select");
  for (const [value, title] of [["academic", "Academic"], ["fees", "Fees"], ["hostel", "Hostel"],
    ["technical", "Technical"], ["certificate", "Certificate"]]) category.add(new Option(title, value));
  if (!courseId) {
    const label = node("label", "Category");
    label.append(category);
    form.append(label);
  }
  for (const [name, title, type, required = true] of fields) {
    const control = node(type === "textarea" ? "textarea" : "input");
    if (type !== "textarea") control.type = type;
    if (type === "file") control.accept = ".pdf,.docx,.zip";
    if (type === "text") control.maxLength = 180;
    if (type === "textarea") control.maxLength = 4000;
    control.required = required;
    entries[name] = control;
    const label = node("label", title);
    label.append(control);
    form.append(label);
  }
  if (lessonTitle) entries.subject.value = ("Lesson: " + lessonTitle).slice(0, 180);
  const submit = node("button", courseId ? "Send doubt" : "Submit request", "primary");
  submit.type = "submit";
  form.append(submit);
  form.addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      const file = entries.file.files[0];
      if (file?.size > 5 * 1024 * 1024) throw Error("The attachment must be 5 MB or smaller.");
      const attachment = file ? {filename: file.name, data: await readFileAsBase64(file)} : null;
      const saved = await request("/me/support", {method: "POST", body: {
        id: key, category: courseId ? "doubt" : category.value, offering_id: courseId,
        subject: entries.subject.value, body: entries.body.value, attachment,
      }});
      await openTicket(saved.id);
      return "Request submitted.";
    }, submit);
  });
  return form;
}

async function assignedTicketsPanel(doubtsOnly = false) {
  const panel = node("section", undefined, "card");
  panel.append(node("h2", doubtsOnly ? "Course doubts" : "Assigned tickets and doubts"));
  const tickets = await request("/me/support?assigned=true");
  const rows = doubtsOnly ? tickets.filter(ticket => ticket.category === "doubt") : tickets;
  if (!rows.length) panel.append(node("p", doubtsOnly ? "No course doubts are assigned to you." : "Nothing assigned to you.", "muted"));
  for (const ticket of rows) panel.append(action(ticket.subject + " · " + ticketStatus(ticket.status),
    () => openTicket(ticket.id), "lesson-row"));
  return panel;
}

async function openTicket(id) {
  const fromDoubts = location.hash === "#teacher-doubts";
  const returnToQueue = fromDoubts ? teacherDoubtsPage : studentServicesPage;
  const path = "/me/support/" + id;
  const item = await request(path);
  const card = node("section", undefined, "card");
  card.append(node("h2", item.subject), node("p", ticketStatus(item.status), "badge"), node("p", item.body, "lesson-copy"));
  if (item.filename) card.append(action("Download attachment", async () => {
    saveDownload(await request(path + "/attachment", {blob: true}), item.filename);
  }));
  for (const message of item.messages) card.append(node("p",
    (message.from_student ? "Student" : "Staff") + " · " + message.action + " · " + formatDate(message.created_at)),
    node("p", message.detail, "lesson-copy"));
  const actions = [];
  if (item.status === "in_progress") {
    actions.push(["reply", "Send reply"]);
    if (!item.owner) actions.push(["resolved", "Mark resolved"]);
  } else if (item.owner && item.status === "resolved") actions.push(["closed", "Confirm resolution"]);
  else if (item.owner && item.status === "closed" && !item.feedback) actions.push(["feedback", "Send feedback"]);
  for (const [intent, label] of actions) {
    const form = node("form", undefined, "profile-form");
    const message = node("textarea");
    message.required = true;
    message.maxLength = intent === "feedback" ? 1000 : 4000;
    const description = node("label", intent === "reply" ? "Reply" : label + " note");
    description.append(message);
    const submit = node("button", label, "primary");
    submit.type = "submit";
    form.append(description, submit);
    const operation = crypto.randomUUID();
    form.addEventListener("submit", event => {
      event.preventDefault();
      run(async () => {
        await request(path + "/actions", {method: "POST", body: {id: operation, action: intent, detail: message.value}});
        await openTicket(id);
        return "Ticket updated.";
      }, submit);
    });
    card.append(form);
  }
  if (item.assignees.length) {
    const form = node("form", undefined, "profile-form");
    const assignee = node("select");
    for (const candidate of item.assignees) assignee.append(new Option(candidate.identifier, candidate.user_id));
    const reason = node("textarea");
    reason.required = true;
    reason.maxLength = 4000;
    const assigneeLabel = node("label", "New responder");
    assigneeLabel.append(assignee);
    const reasonLabel = node("label", "Reason for reassignment");
    reasonLabel.append(reason);
    const submit = node("button", "Reassign ticket", "primary");
    submit.type = "submit";
    form.append(assigneeLabel, reasonLabel, submit);
    const key = crypto.randomUUID();
    form.addEventListener("submit", event => {
      event.preventDefault();
      run(async () => {
        await request(path + "/actions", {method: "POST", body: {
          id: key, action: "assigned", assignee_id: assignee.value, detail: reason.value,
        }});
        await returnToQueue();
        return "Ticket reassigned.";
      }, submit);
    });
    card.append(form);
  }
  const back = action("Back to requests", item.owner ? supportPage : returnToQueue, "quiet back");
  if (item.owner) render("support", back, card);
  else renderStaff(fromDoubts ? "teacher-doubts" : "student-services", back, card);
}

async function studentServicesPage() {
  const permissions = new Set(await request("/staff/student-services"));
  const heading = node("section", undefined, "card");
  heading.append(node("h2", "Student services"));
  if (permissions.has("assignment_review")) heading.append(action("Assignment review", assignmentReviewPage));
  const sections = [heading];
  if (permissions.has("leave")) sections.push(await staffLeavePanel());
  if (permissions.has("exam")) sections.push(await staffExamPanel());
  if (permissions.has("assignment_review")) sections.push(await attendanceDraftPanel());
  if (permissions.has("attendance")) sections.push(await staffAttendancePanel());
  sections.push(await assignedTicketsPanel());
  if (permissions.has("announcements") || permissions.has("management")) sections.push(await staffAnnouncementsPanel(permissions));
  if (permissions.has("finance")) sections.push(await offlineFeePanel());
  if (permissions.has("documents")) sections.push(await staffDocumentPanel());
  if (permissions.has("revaluation") || permissions.has("management")) sections.push(await staffRevaluationPanel());
  renderStaff("student-services", ...sections);
}

function staffForm(fields, label, save, refresh = studentServicesPage) {
  const form = node("form", undefined, "profile-form");
  const controls = {};
  for (const [name, title, type, required = true, initial = ""] of fields) {
    const input = node(type === "textarea" ? "textarea" : "input");
    if (type !== "textarea") input.type = type;
    input.required = required;
    if (type === "number") {
      input.min = 0;
      input.step = ".01";
    }
    if (type === "textarea") input.maxLength = 1000;
    if (type === "file") input.accept = ".pdf,application/pdf";
    else input.value = initial ?? "";
    const wrapper = node("label", title);
    wrapper.append(input);
    form.append(wrapper);
    controls[name] = input;
  }
  const submit = node("button", label, "primary");
  submit.type = "submit";
  form.append(submit);
  form.addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      await save(controls);
      await refresh();
      return "Decision saved.";
    }, submit);
  });
  return form;
}

async function staffLeavePanel() {
  const panel = node("section", undefined, "card");
  panel.append(node("h2", "Pending leave requests"));
  const rows = await request("/staff/leave-requests");
  if (!rows.length) panel.append(node("p", "No requests awaiting review.", "muted"));
  for (const item of rows) {
    const entry = node("section", undefined, "course-materials");
    const path = "/staff/leave-requests/" + item.id;
    entry.append(node("h3", item.student), node("p", item.starts_on + " to " + item.ends_on),
      node("p", item.reason, "lesson-copy"));
    if (item.proof_filename) entry.append(action("Download proof", async () => {
      saveDownload(await request(path + "/proof", {blob: true}), "leave-proof.pdf");
    }));
    for (const status of ["approved", "rejected"]) {
      entry.append(staffForm([["note", "Reason for " + (status === "approved" ? "approval" : "rejection"), "textarea"]],
        status === "approved" ? "Approve leave" : "Reject leave",
        fields => request(path + "/decision", {method: "PUT", body: {status, note: fields.note.value}})));
    }
    panel.append(entry);
  }
  return panel;
}

function rupees(paise) {
  return new Intl.NumberFormat("en-IN", {style: "currency", currency: "INR"}).format(paise / 100);
}

async function logisticsPage() {
  const allocations = await request("/me/logistics");
  const section = node("section", undefined, "card");
  section.append(node("h2", "Hostel and transport"), action("Back to fees", feesPage));
  if (!allocations.length) section.append(node("p", "No room or route is assigned.", "muted"));
  for (const item of allocations) {
    const entry = node("section", undefined, "course-materials");
    entry.append(node("h3", item.title), node("p", item.start_on + " to " + (item.release_on || item.end_on)));
    if (item.pickup_stop) entry.append(node("p", "Pickup: " + item.pickup_stop));
    if (item.release_on) entry.append(node("p", "Released"));
    if (item.invoice_id) entry.append(node("p", "Fee: " + rupees(item.fee_paise) + " · Paid: " + rupees(item.paid_paise)));
    section.append(entry);
  }
  render("logistics", section);
}

async function feesPage(paymentId = null) {
  const data = await request("/me/fees");
  const invoices = node("section", undefined, "card");
  invoices.append(node("h2", "Fees and payments"), node("p", "Outstanding: " + rupees(data.outstanding_paise)),
    action("Hostel and transport", logisticsPage));
  if (data.sandbox_available) invoices.append(node("p", "Demo payments are simulated. No money is charged.", "muted"));
  if (!data.invoices.length) invoices.append(node("p", "No invoices have been issued.", "muted"));
  else {
    const billed = data.total_paise ?? data.invoices.reduce((total, item) => total + item.amount_paise, 0);
    const paid = data.paid_paise ?? data.invoices.reduce((total, item) => total + item.paid_paise, 0);
    invoices.append(node("p", "Total billed: " + rupees(billed) + " · Paid: " + rupees(paid)));
    if (data.next_due_on) invoices.append(node("p", "Next due date: " + data.next_due_on));
    if (data.total_paise != null) {
      invoices.append(action("Download fee structure", async () => {
        saveDownload(await request("/me/fees/structure", {blob: true}), "fee-structure.pdf");
      }));
    }
  }
  for (const invoice of data.invoices) {
    const entry = node("section", undefined, "course-materials");
    entry.append(node("h3", invoice.reference + " · " + invoice.description),
      node("p", "Due " + invoice.due_on + " · Amount " + rupees(invoice.amount_paise)
        + " · Paid " + rupees(invoice.paid_paise)));
    if (invoice.credits_paise) entry.append(node("p", "Credits: " + rupees(invoice.credits_paise)));
    if (invoice.refunds_paise) entry.append(node("p", "Refunds: " + rupees(invoice.refunds_paise)));
    if (invoice.outstanding_paise && !data.payments.some(item => item.reference === invoice.reference && item.status === "pending")) {
      if (data.sandbox_available) {
        const method = node("select");
        for (const [value, label] of [["upi", "UPI"], ["card", "Card"], ["net_banking", "Net banking"]]) {
          method.add(new Option(label, value));
        }
        const label = node("label", "Test payment method");
        label.append(method);
        const payment = crypto.randomUUID();
        entry.append(label, action("Open sandbox checkout", async () => {
          await request("/me/fees/invoices/" + invoice.id + "/payments/" + payment + "?method=" + method.value,
            {method: "PUT"});
          await feesPage();
        }));
      }
      const form = node("form", undefined, "profile-form");
      const evidence = node("input");
      evidence.type = "file";
      evidence.required = true;
      evidence.accept = ".pdf,application/pdf";
      const label = node("label", "Bank transfer proof (PDF)");
      label.append(evidence);
      const submit = node("button", "Send for reconciliation", "quiet");
      submit.type = "submit";
      form.append(label, submit);
      const payment = crypto.randomUUID();
      form.addEventListener("submit", event => {
        event.preventDefault();
        run(async () => {
          await request("/me/fees/invoices/" + invoice.id + "/payments/" + payment + "?method=bank_transfer",
            {method: "PUT", pdf: evidence.files[0]});
          await feesPage();
          return "Transfer proof submitted.";
        }, submit);
      });
      entry.append(form);
    }
    invoices.append(entry);
  }
  const history = node("section", undefined, "card");
  history.append(node("h2", "Payment history"));
  if (!data.payments.length) history.append(node("p", "No payment attempts.", "muted"));
  const payments = paymentId ? data.payments.filter(item => item.id === paymentId) : data.payments;
  if (paymentId && !payments.length) throw Object.assign(new Error(), {status: 404});
  if (paymentId) history.append(action("All payments", () => feesPage()));
  for (const payment of payments) {
    const entry = node("section", undefined, "course-materials");
    entry.append(node("h3", payment.reference + " · " + rupees(payment.amount_paise)),
      node("p", payment.mode + " · " + payment.method.replaceAll("_", " ") + " · " + payment.status));
    if (payment.status === "settled") entry.append(action("Download receipt", async () => {
      saveDownload(await request("/me/fees/receipts/" + payment.id, {blob: true}), "fee-receipt.pdf");
    }));
    if (payment.status === "pending" && payment.mode === "sandbox") {
      for (const settled of [true, false]) entry.append(action(settled ? "Simulate success" : "Simulate failure", async () => {
        await request("/me/fees/sandbox/" + payment.id, {method: "PUT", body: {settled}});
        await feesPage();
      }));
    }
    history.append(entry);
  }
  render("fees", invoices, history);
}

async function offlineFeePanel() {
  const panel = node("section", undefined, "card");
  panel.append(node("h2", "Offline payment reconciliation"));
  const rows = await request("/staff/fees/offline");
  if (!rows.length) panel.append(node("p", "No transfer proofs awaiting verification.", "muted"));
  for (const payment of rows) {
    const entry = node("section", undefined, "course-materials");
    const path = "/staff/fees/offline/" + payment.id;
    entry.append(node("h3", payment.student + " · " + payment.reference),
      node("p", rupees(payment.amount_paise)), action("Download transfer proof", async () => {
        saveDownload(await request(path + "/proof", {blob: true}), "transfer-proof.pdf");
      }));
    for (const settled of [true, false]) entry.append(staffForm([["note", "Verification note", "textarea"]],
      settled ? "Verify transfer" : "Reject proof",
      fields => request(path + "/decision", {method: "PUT", body: {settled, note: fields.note.value}})));
    panel.append(entry);
  }
  return panel;
}

const documentNames = {identity: "Identity document", prior_marksheet: "Prior marksheet", category: "Category certificate",
  bonafide: "Bonafide certificate", transfer: "Transfer certificate", transcript: "Certified transcript", admission_letter: "Admission letter"};

async function documentsPage(documentId = null) {
  const documents = await request("/me/documents");
  const rows = documentId ? documents.filter(item => item.id === documentId) : documents;
  if (documentId && !rows.length) throw Object.assign(new Error(), {status: 404});
  const card = node("section", undefined, "card");
  card.append(node("h2", "Documents and certificates"));
  const form = node("form", undefined, "profile-form");
  const kind = node("select");
  for (const [value, name] of Object.entries(documentNames)) {
    if (value !== "admission_letter") kind.add(new Option(name, value));
  }
  const purpose = node("textarea");
  purpose.required = true;
  purpose.maxLength = 1000;
  const file = node("input");
  file.type = "file";
  file.accept = ".pdf,application/pdf";
  const submit = node("button", "Submit document request", "primary");
  submit.type = "submit";
  const operation = crypto.randomUUID();
  for (const [name, input] of [["Document or certificate", kind], ["Purpose", purpose], ["Supporting PDF", file]]) {
    const label = node("label", name);
    label.append(input);
    form.append(label);
  }
  const requireFile = () => { file.required = ["identity", "prior_marksheet", "category"].includes(kind.value); };
  kind.addEventListener("change", requireFile);
  requireFile();
  form.append(submit);
  form.addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      const body = await documentBody(purpose, file);
      await request("/me/documents/" + operation + "?kind=" + kind.value, {method: "PUT", body});
      await documentsPage();
      return "Request submitted.";
    }, submit);
  });
  card.append(documentId ? action("All documents", () => documentsPage()) : form, node("h3", "My documents and requests"));
  if (!rows.length) card.append(node("p", "No document requests yet.", "muted"));
  for (const item of rows) {
    const entry = node("section", undefined, "course-materials");
    const path = "/me/documents/" + item.id + "/download";
    entry.append(node("h3", documentNames[item.kind] + " · " + item.status), node("p", item.purpose));
    if (item.review_note) entry.append(node("p", item.review_note));
    if (item.has_attachment) entry.append(action("Download my upload", async () => {
      saveDownload(await request(path, {blob: true}), "student-upload.pdf");
    }));
    if (item.has_certificate) entry.append(action("Download issued document", async () => {
      saveDownload(await request(path + "?issued=true", {blob: true}), "issued-document.pdf");
    }));
    card.append(entry);
  }
  render("documents", card);
}

async function documentBody(note, control) {
  const file = control?.files[0];
  if (file?.size > 5 * 1024 * 1024) throw Error("The PDF must be 5 MB or smaller.");
  return {comment: note.value, attachment: file ? {filename: file.name, data: await readFileAsBase64(file)} : null};
}

async function staffDocumentPanel() {
  const panel = node("section", undefined, "card");
  panel.append(node("h2", "Document review and issuance"));
  const rows = await request("/staff/documents");
  if (!rows.length) panel.append(node("p", "No documents awaiting review.", "muted"));
  for (const item of rows) {
    const entry = node("section", undefined, "course-materials");
    const path = "/staff/documents/" + item.id;
    entry.append(node("h3", item.student + " · " + documentNames[item.kind]), node("p", item.purpose));
    if (item.has_attachment) entry.append(action("Download supporting PDF", async () => {
      saveDownload(await request(path + "/attachment", {blob: true}), "supporting-document.pdf");
    }));
    const certificate = ["bonafide", "transfer", "transcript"].includes(item.kind);
    for (const decision of [certificate ? "issued" : "verified", "rejected"]) {
      const fields = [["note", "Review note", "textarea"]];
      if (decision === "issued") fields.push(["file", "Certificate PDF", "file"]);
      entry.append(staffForm(fields, {issued: "Issue certificate", verified: "Verify document", rejected: "Reject request"}[decision],
        async controls => request(path + "/decision?decision=" + decision, {method: "PUT",
          body: await documentBody(controls.note, controls.file)})));
    }
    panel.append(entry);
  }
  return panel;
}

async function announcementsPage(id = null) {
  const rows = await request("/me/announcements" + (id ? "?announcement_id=" + id : ""));
  const card = node("section", undefined, "card");
  card.append(node("h2", "Announcements"));
  if (id) card.append(action("All announcements", announcementsPage, "quiet back"));
  if (!rows.length) card.append(node("p", id ? "This announcement is unavailable."
    : "No announcements have been published for you.", "muted"));
  for (const item of rows) {
    const article = node("article", undefined, "course-materials");
    article.append(node("h3", item.title), node("p", formatDate(item.published_at), "muted"),
      node("p", item.body, "lesson-copy"));
    if (item.has_attachment) article.append(action("Download notice PDF", async () => {
      const blob = await request("/me/announcements/" + item.id + "/attachment", {blob: true});
      saveDownload(blob, "notice-attachment.pdf");
    }, "quiet"));
    card.append(article);
  }
  renderRoute("announcements", "#announcements" + (id ? "/" + id : ""), card);
}

async function staffAnnouncementsPanel(permissions) {
  const panel = node("section", undefined, "card");
  panel.append(node("h2", "Announcement publication"));
  const path = "/staff/announcements";
  const {pending, courses} = await request(path);
  if (permissions.has("announcements")) {
    const selected = node("select");
    selected.add(new Option("Institution (requires management approval)", ""));
    for (const course of courses) selected.add(new Option(course.title, course.id));
    const label = node("label", "Audience");
    const key = crypto.randomUUID();
    label.append(selected);
    const form = staffForm([["title", "Title", "text"], ["body", "Message", "textarea"]],
      "Submit announcement", fields => request(path, {method: "POST", body: {
        id: key, title: fields.title.value, body: fields.body.value, offering_id: selected.value || null,
      }}));
    form.prepend(label);
    panel.append(form);
  }
  if (permissions.has("management") && !pending.length) {
    panel.append(node("p", "No institution announcements awaiting approval.", "muted"));
  }
  for (const item of pending) {
    const article = node("section", undefined, "course-materials");
    article.append(node("h3", item.title), node("p", item.body, "lesson-copy"));
    for (const approve of [true, false]) article.append(staffForm([["note", "Decision note", "textarea"]],
      approve ? "Approve announcement" : "Reject announcement",
      fields => request(path + "/" + item.id + "/decision", {method: "PUT",
        body: {approve, note: fields.note.value}})));
    panel.append(article);
  }
  return panel;
}

async function attendanceDraftPanel(sessionId = null) {
  const panel = node("section", undefined, "card");
  panel.append(node("h2", "Attendance drafts"));
  const path = "/staff/attendance-drafts";
  const sessions = await request(path + (sessionId ? "?session_id=" + sessionId : ""));
  if (!sessions.length) panel.append(node("p", "No class sessions awaiting attendance.", "muted"));
  for (const session of sessions) {
    const title = session.course + " · " + session.title + " · " + formatDate(session.starts_at);
    if (!sessionId) {
      panel.append(action(title, () => attendanceDraftPage(session.id)));
      continue;
    }
    panel.append(node("h3", title));
    for (const student of session.roster) {
      const row = node("section", undefined, "course-materials");
      const label = node("label", "Attendance status");
      const status = node("select");
      status.required = true;
      status.add(new Option("Select status", ""));
      for (const value of ["present", "absent", "late", "excused"]) status.add(new Option(value));
      status.value = student.status ?? "";
      label.append(status);
      const form = staffForm([["credit", "Credit from 0 to 1 (blank excludes this mark)", "number", false, student.credit],
        ["remarks", "Remarks", "text", false, student.remarks]], "Save draft mark", fields =>
        request(path + "/" + session.id + "/marks/" + student.student_id, {method: "PUT", body: {
          status: status.value, credit: fields.credit.value || null, remarks: fields.remarks.value,
        }}), () => attendanceDraftPage(session.id));
      form.prepend(label);
      row.append(node("h4", student.name), form);
      panel.append(row);
    }
    if (session.roster.length) panel.append(action("Publish attendance", async () => {
      await request(path + "/" + session.id + "/publish", {method: "PUT"});
      await teacherAttendancePage();
      return "Attendance published.";
    }, "primary"));
  }
  return panel;
}

async function attendanceDraftPage(sessionId) {
  renderStaff("teacher-attendance", action("Back to attendance", teacherAttendancePage), await attendanceDraftPanel(sessionId));
}

async function staffAttendancePanel() {
  const panel = node("section", undefined, "card");
  panel.append(node("h2", "Attendance corrections"));
  const rows = await request("/staff/attendance");
  if (!rows.length) panel.append(node("p", "No published attendance marks are available.", "muted"));
  for (const item of rows) {
    const entry = node("details", undefined, "course-materials");
    const operation = crypto.randomUUID();
    entry.append(node("summary", item.student + " · " + item.course + " · " + formatDate(item.starts_at)),
      node("p", "Current: " + item.status + " · Credit " + (item.credit ?? "excluded")));
    const form = staffForm([["credit", "Credit from 0 to 1 (blank excludes the mark from calculations)", "number", false],
      ["reason", "Reason for correction", "textarea"]], "Publish correction", fields =>
      request("/staff/attendance/" + item.session_id + "/" + item.student_id, {method: "PUT", body: {
        operation_id: operation, status: select.value, credit: fields.credit.value || null, reason: fields.reason.value,
      }}));
    const label = node("label", "Corrected status");
    const select = node("select");
    for (const status of ["present", "absent", "late", "excused"]) select.add(new Option(status));
    select.value = item.status;
    label.append(select);
    form.prepend(label);
    entry.append(form);
    panel.append(entry);
  }
  return panel;
}

async function staffExamPanel() {
  const panel = node("section", undefined, "card");
  panel.append(node("h2", "Hall-ticket issuance"));
  const rows = await request("/staff/hall-tickets/eligible");
  if (!rows.length) panel.append(node("p", "No eligible students need tickets.", "muted"));
  for (const item of rows) {
    const entry = node("section", undefined, "course-materials");
    entry.append(node("h3", item.title),
      node("p", item.student + " · " + item.roll_number + " · " + formatDate(item.starts_at)),
      staffForm([["document", "Approved hall-ticket PDF", "file"]], "Issue and publish ticket", fields =>
        request("/staff/exams/" + item.exam_id + "/hall-tickets/" + item.user_id,
          {method: "PUT", pdf: fields.document.files[0]})));
    panel.append(entry);
  }
  return panel;
}

async function staffRevaluationPanel() {
  const panel = node("section", undefined, "card");
  panel.append(node("h2", "Revaluation queue"));
  const rows = await request("/staff/revaluations");
  if (!rows.length) panel.append(node("p", "No revaluations awaiting your action.", "muted"));
  for (const item of rows) {
    const entry = node("section", undefined, "course-materials");
    const path = "/staff/revaluations/" + item.id;
    entry.append(node("h3", item.student + " · " + item.course), node("p", item.reason, "lesson-copy"));
    if (item.status === "pending") {
      entry.append(staffForm([["internal_marks", "Corrected internal marks", "number"],
        ["external_marks", "Corrected external marks", "number"], ["grade", "Grade", "text"],
        ["sgpa", "Recalculated SGPA", "number"], ["cgpa", "Recalculated CGPA", "number"],
        ["promotion_status", "Promotion status", "text"], ["note", "Review note", "textarea"]],
      "Send correction for approval", fields => {
        const values = Object.fromEntries(Object.entries(fields).map(([key, input]) => [key, input.value]));
        const {note, ...correction} = values;
        return request(path + "/proposal", {method: "PUT", body: {note, correction}});
      }), staffForm([["note", "Reason to recommend rejection", "textarea"]], "Recommend rejection",
        fields => request(path + "/proposal", {method: "PUT", body: {note: fields.note.value}})));
    } else {
      entry.append(node("p", item.recommendation, "lesson-copy"));
      if (item.proposal) {
        const result = item.proposal;
        entry.append(node("p", "Proposed marks: " + result.internal_marks + " internal, " + result.external_marks
          + " external · Grade " + result.grade + " · SGPA " + result.sgpa + " · CGPA " + result.cgpa
          + " · " + result.promotion_status));
        entry.append(staffForm([["note", "Approval note", "textarea"]], "Approve and publish revision",
          fields => request(path + "/decision", {method: "PUT", body: {approve: true, note: fields.note.value}})));
      }
      entry.append(staffForm([["note", "Rejection reason", "textarea"]], "Reject revaluation",
        fields => request(path + "/decision", {method: "PUT", body: {approve: false, note: fields.note.value}})));
    }
    panel.append(entry);
  }
  return panel;
}

function localDateTimeValue(value) {
  if (!value) return "";
  const time = new Date(value);
  return new Date(time.getTime() - time.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

async function teacherDashboard() {
  const [assessments, submissions, tickets] = await Promise.all([
    request("/staff/assessments"), request("/staff/assignment-reviews"), request("/me/support?assigned=true"),
  ]);
  const pending = submissions.filter(item => ["Submitted", "Under review"].includes(item.status));
  const doubts = tickets.filter(item => item.category === "doubt" && item.status === "in_progress");
  const card = node("section", undefined, "card");
  const metrics = node("div", undefined, "metrics");
  for (const [label, total, page] of [
    ["Assigned courses", assessments.courses.length, teacherCoursesPage],
    ["Submissions awaiting review", pending.length, assignmentReviewPage],
    ["Open assigned doubts", doubts.length, teacherDoubtsPage],
  ]) {
    const tile = action("", page, "metric quiet");
    tile.append(node("strong", total), node("span", label));
    metrics.append(tile);
  }
  const actions = node("div", undefined, "dashboard-shortcuts");
  actions.append(action("Take attendance", teacherAttendancePage),
    action("Create assignment", () => authoredAssignmentPage(assessments.courses)),
    action("Create quiz", () => quizEditor(assessments.courses)));
  if (!assessments.courses.length) {
    for (const button of actions.querySelectorAll("button")) button.disabled = true;
    card.append(node("p", "No published courses are assigned to you.", "muted"));
  }
  card.prepend(node("h1", "Teacher dashboard"));
  card.append(metrics, actions);
  renderStaff("teacher", card);
}

async function teacherCoursesPage() {
  const {courses, authored_assignments, quizzes} = await request("/staff/assessments");
  const card = node("section", undefined, "card");
  card.append(node("h1", "My courses"));
  if (!courses.length) card.append(node("p", "No published courses are assigned to you.", "muted"));
  for (const course of courses) {
    const row = node("section", undefined, "course-materials");
    const assignments = authored_assignments.filter(item => item.offering_id === course.id);
    const courseQuizzes = quizzes.filter(item => item.offering_id === course.id);
    row.append(node("h2", course.title),
      node("p", assignments.length + " assignments · " + courseQuizzes.length + " quizzes", "muted"),
      action("Manage assessments", () => assessmentAuthoringPage(course.id)));
    card.append(row);
  }
  renderStaff("teacher-courses", card);
}

async function teacherAttendancePage() {
  renderStaff("teacher-attendance", await attendanceDraftPanel());
}

async function teacherDoubtsPage() {
  renderStaff("teacher-doubts", await assignedTicketsPanel(true));
}

async function assessmentAuthoringPage(courseId = null) {
  const data = await request("/staff/assessments");
  const courses = courseId ? data.courses.filter(course => course.id === courseId) : data.courses;
  const inScope = item => !courseId || item.offering_id === courseId;
  const header = node("section", undefined, "card");
  header.append(node("h2", "Assessment authoring"),
    action("Assignment review", assignmentReviewPage));
  if (courseId) header.append(node("p", courses[0]?.title ?? "Course unavailable", "muted"),
    action("Show all assigned courses", () => assessmentAuthoringPage()));
  if (courses.length) header.append(action("Create quiz", () => quizEditor(courses)));
  const quizzes = node("section", undefined, "card");
  quizzes.append(node("h2", "Quiz drafts and published quizzes"));
  for (const item of data.quizzes.filter(inScope)) {
    const row = node("section", undefined, "course-materials");
    row.append(node("h3", item.title), node("p", item.published ? "Published" : "Draft"));
    row.append(action(item.published ? "Preview quiz" : "Edit and preview quiz", () => quizEditor(courses, item)));
    quizzes.append(row);
  }
  const authored = node("section", undefined, "card");
  authored.append(node("h2", "Faculty assignments"));
  if (courses.length) authored.append(action("Create assignment", () => authoredAssignmentPage(courses)));
  for (const item of data.authored_assignments.filter(inScope)) {
    const row = node("section", undefined, "course-materials");
    row.append(node("h3", item.title), node("p", item.published ? "Published" : "Draft"),
      action(item.published ? "Preview assignment" : "Edit and preview assignment", () => authoredAssignmentPage(courses, item)));
    authored.append(row);
  }
  const policies = node("section", undefined, "card");
  policies.append(node("h2", "Assignment policies"));
  for (const item of data.assignments.filter(inScope)) {
    const row = node("section", undefined, "course-materials");
    row.append(node("h3", item.title), node("p", "Regular deadline " + formatDate(item.due_at)));
    row.append(staffForm([["attempts", "Maximum attempts (blank means unlimited)", "number", false, item.attempt_limit],
      ["late", "Late submission deadline (optional)", "datetime-local", false, localDateTimeValue(item.late_until)]],
      "Save assignment policy", fields => request("/staff/assignments/" + item.id + "/policy", {method: "PUT", body: {
        attempt_limit: fields.attempts.value ? Number(fields.attempts.value) : null,
        late_until: fields.late.value ? new Date(fields.late.value).toISOString() : null,
      }}), () => assessmentAuthoringPage(courseId)));
    policies.append(row);
  }
  renderStaff("teacher-assessments", header, authored, quizzes, policies);
}

function authoredAssignmentPage(courses, item = null) {
  const card = node("section", undefined, "card");
  const id = item?.id ?? crypto.randomUUID();
  const path = "/staff/assignments/" + id;
  const course = node("select");
  course.required = true;
  for (const option of courses) course.add(new Option(option.title, option.id));
  if (item) course.value = item.offering_id;
  const courseLabel = node("label", "Assigned course");
  courseLabel.append(course);
  card.append(node("h2", item?.published ? "Published assignment preview" : "Assignment editor"));
  if (item) card.append(node("h3", item.title), node("p", item.instructions, "lesson-copy"),
    node("p", "Due " + formatDate(item.due_at) + " · " + item.maximum_marks + " marks · " + item.file_types.join(", ")));
  if (!item?.published) {
    const types = node("select");
    types.multiple = true;
    types.required = true;
    for (const type of ["pdf", "docx", "zip"]) {
      const option = new Option(type.toUpperCase(), type);
      option.selected = (item?.file_types ?? ["pdf"]).includes(type);
      types.add(option);
    }
    const typesLabel = node("label", "Accepted file types");
    typesLabel.append(types);
    const form = staffForm([["title", "Assignment title", "text", true, item?.title],
      ["instructions", "Instructions", "textarea", true, item?.instructions],
      ["due", "Deadline", "datetime-local", true, localDateTimeValue(item?.due_at)],
      ["marks", "Maximum marks", "number", true, item?.maximum_marks]], "Save assignment draft",
    fields => request(path + "/draft", {method: "PUT", body: {
      offering_id: course.value, title: fields.title.value, instructions: fields.instructions.value,
      due_at: new Date(fields.due.value).toISOString(), maximum_marks: Number(fields.marks.value),
      file_types: Array.from(types.selectedOptions, option => option.value),
    }}), async () => {
      const data = await request("/staff/assessments");
      authoredAssignmentPage(data.courses, data.authored_assignments.find(draft => draft.id === id));
    });
    form.prepend(courseLabel);
    form.querySelector("button").before(typesLabel);
    form.querySelector('input[type="number"]').step = "1";
    form.querySelector("textarea").maxLength = 10000;
    card.append(form);
    if (item) card.append(action("Publish saved assignment", async () => {
      await request(path + "/publish", {method: "PUT"});
      await assessmentAuthoringPage();
      return "Assignment published.";
    }, "primary"));
  }
  renderStaff("teacher-assessments", action("Back to assessment authoring", assessmentAuthoringPage), card);
}

function quizEditor(courses, quiz = null) {
  const card = node("section", undefined, "card");
  card.append(node("h2", quiz?.published ? "Published quiz preview" : "Create or edit quiz"));
  const id = quiz?.id ?? crypto.randomUUID();
  const course = node("select");
  for (const item of courses) course.add(new Option(item.title, item.id));
  if (quiz) course.value = quiz.offering_id;
  const form = node("form", undefined, "profile-form");
  const title = node("input");
  title.value = quiz?.title ?? "";
  const deadline = node("input");
  deadline.type = "datetime-local";
  deadline.value = localDateTimeValue(quiz?.due_at);
  const minutes = node("input");
  minutes.type = "number";
  minutes.min = 1;
  minutes.max = 180;
  minutes.value = quiz?.duration_minutes ?? 10;
  const attempts = node("input");
  attempts.type = "number";
  attempts.min = 1;
  attempts.max = 10;
  attempts.value = quiz?.attempt_limit ?? 2;
  for (const [name, control] of [["Course", course], ["Quiz title", title], ["Deadline", deadline],
    ["Minutes allowed", minutes], ["Attempts allowed", attempts]]) {
    const label = node("label", name);
    control.required = true;
    control.disabled = Boolean(quiz?.published);
    label.append(control);
    form.append(label);
  }
  const questions = node("div");
  const rows = [];
  function addQuestion(item) {
    const block = node("fieldset");
    block.append(node("legend", "Question"));
    const prompt = node("textarea");
    prompt.value = item?.prompt ?? "";
    const choices = node("textarea");
    choices.value = item?.choices.join("\n") ?? "";
    const answer = node("input");
    answer.type = "number";
    answer.min = 1;
    answer.max = 10;
    answer.value = item?.answer ?? 1;
    for (const [name, field] of [["Prompt", prompt], ["Choices (one per line)", choices], ["Correct choice number", answer]]) {
      const label = node("label", name);
      field.required = true;
      field.disabled = Boolean(quiz?.published);
      label.append(field);
      block.append(label);
    }
    const entry = {prompt, choices, answer};
    rows.push(entry);
    if (!quiz?.published) block.append(action("Remove question", () => {
      rows.splice(rows.indexOf(entry), 1);
      block.remove();
    }));
    questions.append(block);
  }
  for (const item of quiz?.questions ?? [null]) addQuestion(item);
  form.append(questions);
  if (!quiz?.published) {
    form.append(action("Add question", () => addQuestion(null)));
    const save = node("button", "Save draft and preview", "primary");
    save.type = "submit";
    form.append(save);
    form.addEventListener("submit", event => {
      event.preventDefault();
      run(async () => {
        const body = {offering_id: course.value, title: title.value,
          due_at: new Date(deadline.value).toISOString(), duration_minutes: Number(minutes.value),
          attempt_limit: Number(attempts.value), questions: rows.map(item => ({
            prompt: item.prompt.value, choices: item.choices.value.split(/\r?\n/).map(value => value.trim()).filter(Boolean),
            answer: Number(item.answer.value),
          }))};
        await request("/staff/quizzes/" + id, {method: "PUT", body});
        const current = await request("/staff/assessments");
        quizEditor(current.courses, current.quizzes.find(item => item.id === id));
        return "Quiz draft saved. Review the questions before publishing.";
      }, save);
    });
    if (quiz) form.append(action("Publish saved quiz", async () => {
      await request("/staff/quizzes/" + id + "/publish", {method: "PUT"});
      await assessmentAuthoringPage();
      return "Quiz published.";
    }));
  }
  card.append(form);
  renderStaff("teacher-assessments", action("Back to assessment authoring", assessmentAuthoringPage, "quiet back"), card);
}

function reviewForm(path, item) {
  const form = node("form", undefined, "profile-form");
  const decision = node("select");
  for (const state of ["Under review", "Graded", "Resubmit"]) decision.add(new Option(state));
  const decisionLabel = node("label", "Decision");
  decisionLabel.append(decision);
  const scoreLabel = node("label", "Marks (out of " + (item.maximum_marks ?? "unconfigured") + ")");
  const score = node("input");
  score.type = "number";
  score.min = 0;
  if (item.maximum_marks != null) score.max = item.maximum_marks;
  scoreLabel.append(score);
  const deadlineLabel = node("label", "Revised deadline");
  const deadline = node("input");
  deadline.type = "datetime-local";
  deadlineLabel.append(deadline);
  const feedbackLabel = node("label", "Feedback");
  const message = node("textarea");
  message.rows = 3;
  message.maxLength = 2000;
  feedbackLabel.append(message);
  const updateFields = () => {
    scoreLabel.hidden = !(score.required = decision.value === "Graded");
    deadlineLabel.hidden = !(deadline.required = decision.value === "Resubmit");
    message.required = decision.value === "Resubmit";
  };
  decision.addEventListener("change", updateFields);
  updateFields();
  const save = node("button", "Save review", "primary");
  save.type = "submit";
  form.append(decisionLabel, scoreLabel, deadlineLabel, feedbackLabel, save);
  form.addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      const state = decision.value;
      const body = {state, feedback: message.value, score: state === "Graded" ? Number(score.value) : null,
        resubmit_until: state === "Resubmit" ? new Date(deadline.value).toISOString() : null};
      await request(path + "/" + item.receipt_id, {method: "POST", body});
      await assignmentReviewPage();
      return "Review saved.";
    }, save);
  });
  return form;
}

function roadmap() {
  const card = node("section", undefined, "card");
  const heading = node("div", undefined, "section-title");
  heading.append(node("h2", "Module status"), action("About this milestone", () => $("#detail").showModal()));
  const table = node("table");
  const labels = table.createTHead().insertRow();
  for (const column of ["Module", "Status"]) {
    const cell = node("th", column);
    cell.scope = "col";
    labels.append(cell);
  }
  const body = table.createTBody();
  const rows = [
    ["Student account setup, recovery and preferences", "Local recovery available"],
    ["Courses, lessons and course doubts", "Available"],
    ["Assignments, timed quizzes and staff assessment authoring", "Available"],
    ["Attendance corrections, leave decisions and timetable", "Available"],
    ["Exams, hall tickets, published results and revaluation", "Available"],
    ["Fee balance, payment and receipts", "Demo payments only"],
    ["Private documents and certificate requests", "Available"],
    ["Student support and announcements", "Available"],
    ["Professor and Assistant Professor", "Pending"], ["Mentor", "Pending"], ["Admin Staff", "Pending"],
    ["Management", "Pending"], ["CRM and Admissions", "Pending"], ["Parent Portal", "Pending"],
    ["Super Admin and remaining modules", "Pending"],
  ];
  for (const [label, status] of rows) {
    const row = body.insertRow();
    row.insertCell().textContent = label;
    row.insertCell().append(node("span", status, "badge"));
  }
  const wrap = node("div", undefined, "table-wrap");
  wrap.append(table);
  card.append(heading, wrap);
  render("roadmap", card);
}

function passwordField(name, minLength = 1) {
  const field = node("input");
  field.type = "password";
  field.required = true;
  field.minLength = minLength;
  field.maxLength = 256;
  field.autocomplete = minLength === 1 ? "current-password" : "new-password";
  const label = node("label", name);
  label.append(field);
  return [label, field];
}

function setupPassword(initial) {
  const form = node("form", undefined, "card profile-form");
  const [currentLabel, current] = passwordField("Current password");
  const [newLabel, password] = passwordField("New password (at least 12 characters)", 12);
  const submit = node("button", "Change password", "primary");
  submit.type = "submit";
  form.append(node("h2", initial ? "Set up your account" : "Change password"), currentLabel, newLabel, submit);
  form.addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      await request("/auth/password", {method: "PUT", body: {current_password: current.value, password: password.value}});
      saveSession(null);
      signInScreen();
      return "Password changed. Sign in with your new password.";
    }, submit);
  });
  render("profile", form);
  if (initial) $("#navigation").hidden = $("#mobile-navigation").hidden = true;
}

function recoveryForm(challenge = null) {
  const form = node("form", undefined, "card profile-form");
  const submit = node("button", challenge ? "Reset password" : "Request recovery code", "primary");
  submit.type = "submit";
  form.append(node("h2", "Recover password"));
  let save;
  if (challenge) {
    form.append(node("p", "If the account exists, a one-time code was sent."));
    const code = node("input");
    code.required = true;
    code.maxLength = 6;
    code.pattern = "[0-9]{6}";
    code.autocomplete = "one-time-code";
    const codeLabel = node("label", "Recovery code");
    codeLabel.append(code);
    const [newLabel, password] = passwordField("New password (at least 12 characters)", 12);
    form.append(codeLabel, newLabel);
    save = async () => {
      await request("/auth/recovery/reset", {method: "POST", publicRoute: true,
        body: {challenge, code: code.value, password: password.value}});
      signInScreen();
      return "Password reset. Sign in with your new password.";
    };
  } else {
    const institution = node("input");
    const identifier = node("input");
    for (const [title, control] of [["Institution", institution], ["Email or roll number", identifier]]) {
      control.required = true;
      const label = node("label", title);
      label.append(control);
      form.append(label);
    }
    save = async () => {
      const result = await request("/auth/recovery", {method: "POST", publicRoute: true,
        body: {institution: institution.value, identifier: identifier.value}});
      recoveryForm(result.challenge);
    };
  }
  form.append(submit, action("Back to sign in", signInScreen));
  form.addEventListener("submit", event => {
    event.preventDefault();
    run(save, submit);
  });
  $("#login-screen").hidden = true;
  view.hidden = false;
  view.replaceChildren(form);
}
$("#recover-password").addEventListener("click", () => recoveryForm());

$("#login").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  run(async () => {
    saveSession(await request("/auth/login", {method: "POST", publicRoute: true, body: Object.fromEntries(new FormData(form))}));
    form.reset();
    await openCurrentPage();
  }, form.querySelector("button"));
});
async function signOut() {
  await request("/auth/logout", {method: "POST"});
  saveSession(null);
  signInScreen();
}
$("#logout").addEventListener("click", () => run(signOut, $("#logout")));
const pages = {
  dashboard, courses: coursesPage, assignments: assignmentsPage,
  attendance: () => attendancePage(), timetable: () => timetablePage(), leave: () => leavePage(),
  notifications: () => notificationsPage(), results: () => examsResultsPage(),
  exams: () => examsResultsPage(0, 0, true), support: supportPage, announcements: announcementsPage, fees: feesPage, logistics: logisticsPage, documents: documentsPage, profile, roadmap,
};
const staffPages = {
  teacher: teacherDashboard,
  "teacher-courses": teacherCoursesPage,
  "teacher-assessments": () => assessmentAuthoringPage(),
  "assignment-review": assignmentReviewPage,
  "teacher-attendance": teacherAttendancePage,
  "teacher-doubts": teacherDoubtsPage,
  "student-services": studentServicesPage,
};
document.querySelectorAll("[data-view]").forEach(item => {
  item.addEventListener("click", () => run(pages[item.dataset.view], item));
});
document.querySelectorAll("[data-staff-view]").forEach(item => {
  item.addEventListener("click", () => run(staffPages[item.dataset.staffView], item));
});
async function openCurrentPage() {
  if (!tokens) return signInScreen();
  if ((await request("/auth/setup")).must_change_password) return setupPassword(true);
  staffPermissions = new Set(await request("/staff/student-services"));
  const section = location.hash.slice(1);
  if (staffPermissions.has("assignment_review")) {
    if (section === "student-services" && staffPermissions.size < 2) return teacherDashboard();
    return Object.hasOwn(staffPages, section) ? staffPages[section]() : teacherDashboard();
  }
  if (staffPermissions.size) return studentServicesPage();
  if (Object.hasOwn(staffPages, section)) {
    history.replaceState(null, "", location.pathname + location.search);
    return dashboard();
  }
  const assignment = assignmentRoute();
  const academic = academicRoute();
  if (assignment === null && academic === null) return dashboard();
  if ($("#college").textContent === "ABH Tech Solutions") {
    const student = await request("/me/profile");
    $("#college").textContent = student.institution;
  }
  if (academic?.id) {
    try {
      if (academic.section === "courses") return academic.grades ? courseGradesPage(academic.id) : coursePage(academic.id, academic.materials);
      if (academic.section === "announcements") return await announcementsPage(academic.id);
      const detailPage = academic.section === "leave" ? leaveDetail : resultPage;
      return await detailPage(academic.id);
    } catch (error) {
      if (error.status !== 404) throw error;
      history.replaceState(null, "", location.pathname + location.search + "#" + academic.section);
      await pages[academic.section]();
      throw error;
    }
  }
  if (academic?.section === "notes") {
    history.replaceState(null, "", location.pathname + location.search + "#courses");
    return coursesPage();
  }
  if (academic) return pages[academic.section]();
  if (assignment) return assignmentPage(assignment);
  const attempt = location.hash.match(/^#quiz-attempt-([0-9a-f-]{36})$/i)?.[1];
  if (attempt) return openQuizAttempt(attempt);
  return assignmentsPage();
}

window.addEventListener("popstate", () => run(openCurrentPage));
if (tokens) run(openCurrentPage);
