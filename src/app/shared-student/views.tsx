import Link from "next/link";
import type { ReactNode } from "react";
import { button, Card, Notice } from "@/components/ui";
import { backendRequest, recordId, sessionPath } from "./backend";
import { completeLesson, createLeave, createSupport, readNotifications, requestDocument, requestRevaluation, startQuiz, submitTeachingRating, submitFacultyTemplate, setFeeEmailConsent, submitAssignment, submitQuiz, updateProfile, uploadFeeProof, updateSupport } from "./actions";

import { AlumniView, ChatView, LibraryView, PlacementsView } from "./campus";

export const views = {
  dashboard: "Dashboard", courses: "Courses", assignments: "Assignments", quizzes: "Quizzes",
  attendance: "Attendance", timetable: "Timetable", exams: "Exams", results: "Results",
  fees: "Fees", logistics: "Hostel and transport", leave: "Leave requests", support: "Support",
  notifications: "Notifications", notices: "Notices", documents: "Documents", profile: "Profile",
  feedback: "Teaching feedback", library: "Library", placements: "Placements", alumni: "Alumni", chat: "Chat",
} as const;
export type View = keyof typeof views;
type Datum = Record<string, unknown>;

class BackendError extends Error {
  constructor(readonly status: number) { super("Student backend request failed"); }
}

const text = (value: unknown) => typeof value === "string" || typeof value === "number" ? String(value) : "—";
const list = (value: unknown) => Array.isArray(value) ? value as Datum[] : [];
const obj = (value: unknown) => (value ?? {}) as Datum;
const label = (value: unknown) => text(value).replaceAll("_", " ");
const time = (value: unknown) => typeof value === "string"
  ? new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" }).format(new Date(value))
  : "—";
const money = (value: unknown) => typeof value === "number"
  ? new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(value / 100)
  : "—";
const percentage = (value: unknown) => value == null ? "—" : text(value) + "%";
const score = (value: Datum) => value.score == null ? "—" : text(value.score) + (value.maximum_marks == null ? "" : "/" + text(value.maximum_marks));

export function viewLink(view: View, id?: unknown) {
  return sessionPath + "?" + new URLSearchParams({ view, ...(typeof id === "string" ? { id } : {}) });
}

function Download({ file, id, children }: { file: string; id?: unknown; children: ReactNode }) {
  const query = new URLSearchParams({ file, ...(typeof id === "string" ? { id } : {}) });
  return <a className={button.text} href={sessionPath + "/file?" + query}>{children}</a>;
}

function Rows({ rows, render }: { rows: Datum[]; render: (row: Datum) => ReactNode }) {
  if (!rows.length) return <p className="text-muted">No records to display.</p>;
  return <ul className="grid gap-3">{rows.map((row, index) => (
    <li key={text(row.id ?? row.offering_id ?? row.session_id ?? index)} className="rounded-md border border-line p-3">{render(row)}</li>
  ))}</ul>;
}

function RecordLink({ view, id, children }: { view: View; id: unknown; children: ReactNode }) {
  return <Link className={button.text} href={viewLink(view, id)}>{children}</Link>;
}

export async function StudentView({ view, id, lessonId, token, query }: { view: View; id?: string; lessonId?: string; token: string; query: string }) {
  async function get(path: string): Promise<unknown> {
    const response = await backendRequest("/me" + path, { headers: { Authorization: "Bearer " + token } });
    if (!response.ok) throw new BackendError(response.status);
    return response.json();
  }
  const selected = recordId(id);
  try {
    switch (view) {
      case "feedback": {
        const [courses, faculty, templates] = await Promise.all([
          get("/teaching-feedback"), get("/faculty-surveys"), get("/faculty-templates"),
        ]);
        const surveys = [...list(courses), ...list(faculty).map(row => ({...row, id: text(row.offering_id) + ":" + text(row.faculty_id)}))];
        return <>
          <p className="mb-4">Management sees average ratings after at least five students respond. Individual ratings stay private.</p>
          {list(templates).length > 0 && <>
            <h2 className="mb-2 font-semibold">Custom faculty surveys</h2>
            <Rows rows={list(templates)} render={survey => <>
              <h3 className="font-semibold">{text(survey.title)}</h3>
              <p>{text(survey.faculty)} · {text(survey.course)} · Closes {text(survey.closes_on)}</p>
              {survey.submitted ? <p>Survey submitted</p> :
                <form className="mt-2 grid gap-2" action={submitFacultyTemplate.bind(null, text(survey.id))}>
                  {(survey.questions as string[]).map((question, index) => <label key={index}>
                    {question} <select name="score" defaultValue="" required>
                      <option value="" disabled>Select a rating</option>
                      {[1, 2, 3, 4, 5].map(score => <option key={score} value={score}>{score} / 5</option>)}
                    </select>
                  </label>)}
                  <button className={button.secondary}>Submit survey</button>
                </form>}
            </>} />
          </>}
          <Rows rows={surveys} render={row => <>
            <h2 className="font-semibold">{text(row.faculty ?? row.course)}</h2>
            <p>{row.faculty ? text(row.course) + " · " : ""}{text(row.term)}</p>
            {row.submitted ? <p>Rating submitted</p> :
              <form className="mt-2 flex gap-2" action={submitTeachingRating.bind(null, text(row.offering_id), typeof row.faculty_id === "string" ? row.faculty_id : null)}>
                <label>Teaching rating <select name="rating" defaultValue="" required>
                  <option value="" disabled>Select a rating</option>
                  {[1, 2, 3, 4, 5].map(rating => <option key={rating} value={rating}>{rating} / 5</option>)}
                </select></label>
                <button className={button.secondary}>Submit rating</button>
              </form>}
          </>} />
        </>;
      }
      case "library":
        return <LibraryView query={query} data={await get("/library?" + new URLSearchParams({ q: query })) as Parameters<typeof LibraryView>[0]["data"]} />;
      case "placements":
        return <PlacementsView data={await get("/career") as Parameters<typeof PlacementsView>[0]["data"]} />;
      case "alumni":
        return <AlumniView data={await get("/alumni") as Parameters<typeof AlumniView>[0]["data"]} />;
      case "chat":
        return <ChatView data={await get("/chat" + (selected ? "?contact=" + id : "")) as Parameters<typeof ChatView>[0]["data"]} />;
      case "dashboard": {
        const data = obj(await get("/dashboard"));
        return <Card><h2 className="font-semibold">{text(obj(data.student).name)}</h2>
          <p>{text(obj(data.student).program)} · Semester {text(obj(data.student).semester)}</p>
          <p>Attendance: {percentage(obj(obj(data.attendance).overall).percentage)}</p>
          <p>Fees outstanding: {money(data.fees_due_paise)}</p>
          <p>Unread notifications: {text(data.unread_notifications)}</p>
          <p>Upcoming assignments: {list(data.upcoming_assignments).length}</p>
          <p>Upcoming exams: {list(data.upcoming_exams).length}</p></Card>;
      }
      case "courses": {
        if (!selected) return <Rows rows={list(await get("/courses"))} render={row => <>
          <RecordLink view="courses" id={row.id}>{text(row.code)} · {text(row.title)}</RecordLink>
          <p>{text(row.term)} · {text(row.completed)}/{text(row.total)} lessons completed</p></>} />;
        if (recordId(lessonId)) {
          const lesson = obj(await get(`/courses/${id}/lessons/${lessonId}`));
          return <><RecordLink view="courses" id={id}>Back to course</RecordLink>
            <h2 className="font-semibold">{text(lesson.title)}</h2><p className="whitespace-pre-wrap">{text(lesson.body)}</p>
            {list(lesson.materials).map(material => <Download key={text(material.id)} file={"material:" + id + ":" + lessonId}
              id={material.id}>{text(material.filename)}</Download>)}
            {lesson.completed === true ? <p>Completed</p> : <form action={completeLesson.bind(null, id!, lessonId!)}>
              <button className={button.primary}>Mark lesson complete</button></form>}</>;
        }
        const course = obj(await get("/courses/" + id));
        return <><RecordLink view="courses" id={null}>All courses</RecordLink>
          <h2 className="text-xl font-semibold">{text(course.title)}</h2><p className="whitespace-pre-wrap">{text(course.syllabus)}</p>
          <Rows rows={list(course.lessons)} render={lesson => <>
            <Link className={button.text} href={viewLink("courses", id) + "&lesson=" + encodeURIComponent(text(lesson.id))}>{text(lesson.title)}</Link><p>{text(lesson.unit)}{lesson.completed ? " · Completed" : ""}</p>
            {list(lesson.materials).map(material => <Download key={text(material.id)} file={"material:" + id + ":" + text(lesson.id)} id={material.id}>{text(material.filename)}</Download>)}</>} /></>;
      }
      case "assignments": {
        const rows = selected ? [obj(await get("/assignments/" + id))] : list(await get("/assignments"));
        return <>{selected && <RecordLink view="assignments" id={null}>All assignments</RecordLink>}
          <Rows rows={rows} render={row => <>
            {selected ? <strong>{text(row.title)}</strong> : <RecordLink view="assignments" id={row.id}>{text(row.title)}</RecordLink>}
            <p>{text(row.course_title)} · {text(row.status)}</p><p>Due {time(row.due_at)}</p>
            {row.score != null && <p>Score: {score(row)}</p>}
            {row.feedback ? <p>Teacher feedback: {text(row.feedback)}</p> : null}
            {selected && <p className="whitespace-pre-wrap">{text(row.instructions)}</p>}
            {selected && row.can_submit === true && <form action={submitAssignment.bind(null, id!)} className="grid gap-2">
              <label>Submission file <input name="attachment" type="file" accept={listExtensions(row.file_types)} required /></label>
              <label>Comment <textarea name="comment" maxLength={2000} /></label>
              <button className={button.primary}>Submit assignment</button>
            </form>}
          </>} /></>;
      }
      case "quizzes": {
        if (selected) {
          const attempt = obj(await get("/quiz-attempts/" + id));
          return <><RecordLink view="quizzes" id={null}>All quizzes</RecordLink><h2>{text(attempt.title)}</h2>
            <p>Attempt {text(attempt.attempt_number)}</p>
            {attempt.submitted_at ? <p>Score: {score(attempt)}</p> : <>
              <p>Submit before {time(attempt.expires_at)}. The backend enforces the deadline.</p>
              <form action={submitQuiz.bind(null, id!)} className="grid gap-3">
                {list(attempt.questions).map(question => <fieldset key={text(question.position)}>
                  <legend>{text(question.prompt)}</legend>
                  {Array.isArray(question.choices) && question.choices.map((choice, index) => <label className="block" key={index}>
                    <input type="radio" name={"answer-" + text(question.position)} value={index + 1} required /> {text(choice)}
                  </label>)}
                </fieldset>)}
                <button className={button.primary}>Submit quiz</button>
              </form></>}
          </>;
        }
        return <Rows rows={list(await get("/quizzes"))} render={row => <>
          <strong>{text(row.title)}</strong><p>{text(row.course_title)} · Due {time(row.due_at)}</p>
          <p>{text(row.attempts_used)}/{text(row.attempt_limit)} attempts · {text(row.duration_minutes)} minutes</p>
          {row.score != null && <p>Score: {score(row)}</p>}
          {row.active_attempt ? <RecordLink view="quizzes" id={row.active_attempt}>Resume quiz</RecordLink> :
            row.can_start === true && <form action={startQuiz.bind(null, text(row.id))}><button className={button.primary}>Start timed quiz</button></form>}
        </>} />;
      }
      case "attendance": {
        const [summary, history] = await Promise.all([get("/attendance"), get("/attendance/history")]);
        const data = obj(summary);
        return <><p>Overall attendance: {percentage(obj(data.overall).percentage)}</p>
          <Rows rows={list(data.courses)} render={row => <>{text(row.course_title)} · {percentage(row.percentage)}</>} />
          <h2 className="font-semibold">Attendance history</h2>
          <Rows rows={list(history)} render={row => <>{text(row.class_date)} · {text(row.course_title)} · {label(row.status)}
            {row.remarks ? <p>{text(row.remarks)}</p> : null}</>} /></>;
      }
      case "timetable": {
        const start = new Date(Date.now() + 330 * 60_000).toISOString().slice(0, 10);
        const end = new Date(Date.parse(start) + 6 * 86_400_000).toISOString().slice(0, 10);
        const data = obj(await get("/timetable?" + new URLSearchParams({ start, end })));
        return <><p>{start} to {end}</p><Rows rows={list(data.sessions)} render={row => <>
          <strong>{text(row.title)}</strong><p>{text(row.course_code)} · {time(row.starts_at)} · {label(row.status)}</p>
          {row.classroom ? <p>Room: {text(row.classroom)}</p> : null}</>} /></>;
      }
      case "exams":
        return <Rows rows={list(await get("/exams"))} render={row => <>
          <strong>{text(row.title)}</strong><p>{time(row.starts_at)} · {label(row.status)} · {label(row.eligibility)}</p>
          {row.room ? <p>Room: {text(row.room)}</p> : null}
          {row.hall_ticket_available === true && <Download file="hall-ticket" id={row.id}>Download hall ticket</Download>}</>} />;
      case "results": {
        if (!selected) return <><Download file="transcript">Download transcript</Download>
          <Rows rows={list(await get("/results"))} render={row => <>
            <RecordLink view="results" id={row.id}>{text(row.semester)} · Version {text(row.version)}</RecordLink>
            <p>SGPA: {text(row.sgpa)} · CGPA: {text(row.cgpa)}</p></>} /></>;
        const [details, requests] = await Promise.all([get("/results/" + id), get("/results/" + id + "/revaluations")]);
        const result = obj(details);
        return <><RecordLink view="results" id={null}>All results</RecordLink>
          <p>{text(result.semester)} · Version {text(result.version)} · SGPA {text(result.sgpa)} · CGPA {text(result.cgpa)}</p>
          <Download file="marksheet" id={id}>Download marksheet</Download>
          <Rows rows={list(result.courses)} render={row => <>
            <strong>{text(row.course_title)}</strong><p>Internal {text(row.internal_marks)} · External {text(row.external_marks)} · Total {text(row.total_marks)} · Grade {text(row.grade)}</p></>} />
          {list(result.courses).length > 0 && <form action={requestRevaluation.bind(null, id!)} className="grid gap-2">
            <label>Course <select name="offering_id">{list(result.courses).map(row =>
              <option key={text(row.offering_id)} value={text(row.offering_id)}>{text(row.course_title)}</option>)}</select></label>
            <label>Reason for revaluation <textarea name="reason" maxLength={1000} required /></label>
            <button className={button.primary}>Request revaluation</button>
          </form>}
          <Rows rows={list(requests)} render={row => <>{label(row.status)} · {text(row.reason)}
            {row.decision_note ? <p>{text(row.decision_note)}</p> : null}</>} /></>;
      }
      case "fees": {
        const data = obj(await get("/fees"));
        const consent = obj(await get("/fee-email-consent"));
        return <><form action={setFeeEmailConsent.bind(null, consent.enabled !== true)}>
          <p>Fee reminder emails are {consent.enabled ? "enabled" : "disabled"}.</p>
          <button className={button.secondary}>{consent.enabled ? "Stop fee emails" : "Allow fee reminder emails"}</button>
        </form><p>Outstanding: {money(data.outstanding_paise)} · Paid: {money(data.paid_paise)}</p>
          {list(data.invoices).length > 0 && <Download file="fee-structure">Download fee structure</Download>}
          <Rows rows={list(data.invoices)} render={row => <>
            <strong>{text(row.reference)} · {text(row.description)}</strong>
            <p>Due {text(row.due_on)} · {money(row.amount_paise)} · Outstanding {money(row.outstanding_paise)}</p>
            {typeof row.outstanding_paise === "number" && row.outstanding_paise > 0 && <form action={uploadFeeProof.bind(null, text(row.id))} className="grid gap-2">
              <label>Bank transfer proof <input type="file" name="proof" accept=".pdf,application/pdf" required /></label>
              <button className={button.primary}>Send for reconciliation</button>
            </form>}</>} />
          <h2 className="font-semibold">Payments</h2>
          <Rows rows={list(data.payments)} render={row => <>
            <p>{text(row.reference)} · {label(row.status)} · {money(row.amount_paise)}</p>
            {row.status === "settled" && <Download file="receipt" id={row.id}>Download receipt</Download>}</>} /></>;
      }
      case "logistics":
        return <Rows rows={list(await get("/logistics"))} render={row => <>
          <strong>{text(row.title)}</strong><p>{label(row.kind)} · {text(row.start_on)} to {text(row.end_on)}</p>
          {row.pickup_stop ? <p>Pickup: {text(row.pickup_stop)}</p> : null}</>} />;
      case "leave":
        return <><form action={createLeave} className="grid gap-2">
          <label>From <input name="starts_on" type="date" required /></label>
          <label>Through <input name="ends_on" type="date" required /></label>
          <label>Reason <textarea name="reason" maxLength={1000} required /></label>
          <button className={button.primary}>Submit leave request</button>
        </form>
          <Rows rows={list(await get("/leave-requests"))} render={row => <>
            <strong>{text(row.starts_on)} to {text(row.ends_on)} · {label(row.status)}</strong><p>{text(row.reason)}</p>
            {row.review_note ? <p>{text(row.review_note)}</p> : null}</>} /></>;
      case "support": {
        if (selected) {
          const ticket = obj(await get("/support/" + id));
          return <><RecordLink view="support" id={null}>All requests</RecordLink>
            <h2 className="font-semibold">{text(ticket.subject)} · {label(ticket.status)}</h2><p>{text(ticket.body)}</p>
            <Rows rows={list(ticket.messages)} render={row => <>{label(row.action)} · {text(row.detail)}</>} />
            {ticket.status === "in_progress" || ticket.status === "resolved" || (ticket.status === "closed" && !ticket.feedback)
              ? <form action={updateSupport.bind(null, id!, ticket.status === "in_progress" ? "reply" : ticket.status === "resolved" ? "closed" : "feedback")} className="grid gap-2">
                <label>Message <textarea name="detail" required maxLength={3000} /></label>
                <button className={button.primary}>{ticket.status === "in_progress" ? "Send reply" : ticket.status === "resolved" ? "Confirm resolution" : "Send feedback"}</button>
              </form> : null}</>;
        }
        return <><form action={createSupport} className="grid gap-2">
          <label>Category <select name="category">{["academic","fees","hostel","technical","certificate"].map(category =>
            <option key={category} value={category}>{category}</option>)}</select></label>
          <label>Subject <input name="subject" required maxLength={160} /></label>
          <label>Description <textarea name="body" required maxLength={3000} /></label>
          <button className={button.primary}>Submit support request</button>
        </form><Rows rows={list(await get("/support"))} render={row => <>
          <RecordLink view="support" id={row.id}>{text(row.subject)}</RecordLink><p>{label(row.status)}</p></>} /></>;
      }
      case "notifications": {
        const rows = list(await get("/notifications"));
        return <>{rows.some(row => row.read_at == null) && <form action={readNotifications}><button className={button.secondary}>Mark all as read</button></form>}
          <Rows rows={rows} render={row => <>{label(row.kind)} · {time(row.created_at)} · {row.read_at ? "Read" : "New"}</>} /></>;
      }
      case "notices":
        return <Rows rows={list(await get("/announcements"))} render={row => <>
          <strong>{text(row.title)}</strong><p className="whitespace-pre-wrap">{text(row.body)}</p>
          {row.has_attachment === true && <Download file="notice" id={row.id}>Download attachment</Download>}</>} />;
      case "documents":
        return <><form action={requestDocument} className="grid gap-2">
          <label>Document <select name="kind">{["bonafide","transfer","transcript"].map(kind =>
            <option key={kind} value={kind}>{kind}</option>)}</select></label>
          <label>Purpose <textarea name="purpose" required maxLength={1000} /></label>
          <button className={button.primary}>Request document</button>
        </form><Rows rows={list(await get("/documents"))} render={row => <>
          <strong>{label(row.kind)} · {label(row.status)}</strong><p>{text(row.purpose)}</p>
          {row.has_certificate === true && <Download file="certificate" id={row.id}>Download certificate</Download>}</>} /></>;
      case "profile": {
        const row = obj(await get("/profile"));
        return <Card><h2 className="font-semibold">{text(row.name)}</h2><dl className="grid gap-2">
          {Object.entries({ Institution: row.institution, "Roll number": row.roll_number, Program: row.program,
            Semester: row.semester, Email: row.email, Mobile: row.mobile }).map(([key, value]) =>
            <div key={key}><dt className="font-semibold">{key}</dt><dd>{text(value)}</dd></div>)}
        </dl><form action={updateProfile} className="grid gap-2">
          <label>Mobile <input name="mobile" type="tel" maxLength={25} defaultValue={typeof row.mobile === "string" ? row.mobile : ""} /></label>
          <label>Emergency contact <input name="emergency_contact" type="tel" maxLength={25} defaultValue={typeof row.emergency_contact === "string" ? row.emergency_contact : ""} /></label>
          <label>Address <textarea name="address" maxLength={300} defaultValue={typeof row.address === "string" ? row.address : ""} /></label>
          <label><input type="checkbox" name="email_notifications" defaultChecked={row.email_notifications === true} /> Email notifications</label>
          <label><input type="checkbox" name="sms_notifications" defaultChecked={row.sms_notifications === true} /> SMS notifications</label>
          <button className={button.primary}>Save profile</button>
        </form></Card>;
      }
    }
  } catch (error) {
    return <Notice tone="red" title={error instanceof BackendError && error.status === 404 ? "Record unavailable" : "Could not load this screen"}>
      {error instanceof BackendError && error.status === 401 ? "Sign out and sign in again." : "Check your access and try again."}
    </Notice>;
  }
}

function listExtensions(value: unknown) {
  return Array.isArray(value) ? value.map(type => "." + type).join(",") : "";
}
