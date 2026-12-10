import { AlertTriangle, ArrowDownRight, ArrowUpRight, Check, ChevronLeft, ChevronRight, CircleDot, Clock } from "lucide-react";
import Link from "next/link";
import { studentApi, type PublishedResult, type AttendanceReport } from "@/lib/portal/student-api";
import { dataMode } from "@/lib/data/mode";
import { ActionButton, ActionForm } from "@/components/client";
import { SegMeter } from "@/components/charts";
import { Glyph, type IconName } from "@/components/icons";
import { Buddy, type Tip } from "@/components/pixel";
import { Countdown } from "@/components/countdown";
import { assignmentsWithState, byId, chatPreview, currentCourses, dashboardLoad as load, sortBy, time } from "@/features/data";
import { requireStudent } from "@/lib/auth";
import { attendanceSummary, cgpa, classesOn, MIN_ATTENDANCE, nextClass, sgpa, type ClassOnDay } from "@/lib/domain/academics";
import { addDays, clockMinutes, dayKey, dueStatus, fmtClock, fmtDate, fmtDateTime, fmtLongDate, fmtTime, nowMinutes, weekdayOf, type Tone } from "@/lib/domain/dates";
import { rupees } from "@/lib/domain/money";

// The timetable shows only the working day: 9 AM to 5 PM. Change these two to change the window.
const DAY_START = 9;
const DAY_END = 17;

const card = "soft flex flex-col rounded-xl bg-card p-6 motion-safe:animate-rise sm:p-8";
const nested = "rounded-lg bg-field p-4";
const action = "inline-flex min-h-11 items-center justify-center gap-2 rounded-full border border-edge bg-card px-5 text-sm font-semibold hover:bg-surface motion-safe:transition-colors motion-safe:duration-200";
const primary = "inline-flex min-h-11 items-center justify-center gap-2 rounded-full bg-blue px-5 text-sm font-semibold text-on-blue hover:bg-blue-deep motion-safe:transition-colors motion-safe:duration-200";
const wait = (step: number) => ({ animationDelay: `${step * 60}ms` });

type Look = Tone | "lav" | "lime";
const looks: Record<Look, string> = { red: "bg-red-soft text-red", amber: "bg-amber-soft text-amber", green: "bg-green-soft text-green", neutral: "bg-field text-muted", lav: "bg-lav text-ink", lime: "bg-lime on-lime" };
type Icon = typeof Clock;

/** A short status in words, with an icon, so colour is never the only cue. */
const Tag = ({ look = "neutral", icon: Mark, children }: { look?: Look; icon?: Icon; children: React.ReactNode }) => (
  <span className={`inline-flex min-h-7 items-center gap-1.5 rounded-full px-3 py-0.5 text-sm font-semibold ${looks[look]}`}>
    {Mark && <Mark size={14} strokeWidth={2.25} aria-hidden />}{children}
  </span>
);
const toneIcon = (tone: Tone): Icon => (tone === "green" ? Check : tone === "neutral" ? Clock : AlertTriangle);

/** One item in the ticker at the top: what needs a look today. The words carry the meaning; the picture says what it is about. */
const Chip = ({ href, icon, children }: { href: string; look?: Look; icon: IconName; children: React.ReactNode }) => (
  <Link href={href} className="flex min-h-12 shrink-0 items-center gap-2.5 px-5 text-sm font-semibold whitespace-nowrap hover:bg-ink/5 motion-safe:transition-colors">
    <Glyph name={icon} size={22} />{children}
  </Link>
);
const chipIcon = (tone: Tone): IconName => (tone === "green" ? "check" : tone === "neutral" ? "clock" : "bell");

/** A figure card: what it is, the meter, one big number, and a line on how it stands. The whole card opens the place behind it. */
const Kpi = ({ href, icon, kind, name, figure, pill, children }: { href: string; icon: IconName; kind: string; name: string; figure: React.ReactNode; pill: React.ReactNode; children: React.ReactNode }) => (
  <Link href={href} className="soft hover-rise group flex min-w-[15rem] flex-1 shrink-0 snap-start flex-col gap-5 rounded-xl bg-card p-5 motion-safe:animate-rise">
    <span className="flex min-h-14 items-center gap-3">
      <Glyph name={icon} size={28} chip />
      <span className="min-w-0 leading-5"><span className="block text-sm text-muted">{kind}</span><span className="block text-base font-semibold">{name}</span></span>
    </span>
    {children}
    <span className="mt-auto block">
      <span className="block text-3xl leading-none font-light tracking-tight tabular-nums">{figure}</span>
      <span className="mt-3 flex">{pill}</span>
    </span>
  </Link>
);

const Title = ({ children, sub, aside }: { children: React.ReactNode; sub?: React.ReactNode; aside?: React.ReactNode }) => (
  <div className="mb-5 flex min-h-11 flex-wrap items-center justify-between gap-3">
    <div className="min-w-0">
      <h2 className="text-lg font-bold">{children}</h2>
      {sub && <p className="text-sm text-muted">{sub}</p>}
    </div>
    {aside}
  </div>
);

/** A thin bar with an optional dashed marker, for one number. */
function Bar({ percent, minimum, fill = "bg-chart", label }: { percent: number; minimum?: number; fill?: string; label: string }) {
  return <div className="py-1.5"><SegMeter compact value={Math.min(100, percent)} minimum={minimum} fill={fill} label={label} /></div>;
}

export default async function Home({ searchParams }: { searchParams: Promise<{ week?: string; community?: string; sort?: string; show?: string }> }) {
  const { student, db } = await requireStudent();
  const bootstrap=dataMode()==="fastapi"?await db.prefetchDashboard?.():undefined;
  const [slots, changes, attendance, notices, fees, results, loans, books, requests, assignments, courses, events, registrations, posts, materials, progress, units, quizzes, attempts, openings, applications, documents] = await Promise.all([
    load("class_slots"), load("class_changes"), load("attendance"), load("notices"), load("fee_items"),
    load("results"), load("loans"), load("books"), load("requests"), assignmentsWithState(), currentCourses(), load("events"), load("event_registrations"),
    load("discussion_posts"), load("materials"), load("material_progress"), load("course_units"), load("quizzes"), load("quiz_attempts"),
    load("openings"), load("applications"), load("documents"),
  ]);
  const course = byId(courses);
  const book = byId(books);
  const today = dayKey();
  const nowMs = new Date().getTime();
  const query = await searchParams;
  const community = query.community === "events" ? "events" : "discussions";

  const pending = assignments.filter((a) => a.state === "pending");
  const first = pending[0];
  const publishedAttendance=dataMode() === "fastapi" ? bootstrap?bootstrap["/me/attendance"] as AttendanceReport:await studentApi<AttendanceReport>("/me/attendance") : null;
  const summaryFor=(id?:string)=>{
    const legacy=attendanceSummary(attendance.filter(a=>!id||a.course_id===id));
    if(!publishedAttendance)return legacy;
    const actual=id?publishedAttendance.courses.find(c=>c.offering_id===id):publishedAttendance.overall;
    return {...legacy,held:actual?.counted_sessions??0,attended:actual?.present??0,percent:actual?.percentage??0,low:actual?.below_minimum??false};
  };
  const presence = sortBy(courses.map((c) => ({ course: c, ...summaryFor(c.id) })), (s) => (s.low ? -1000 : 0) + s.percent);
  const overall = summaryFor();
  const published = dataMode() === "fastapi" ? bootstrap?bootstrap["/me/results"] as PublishedResult[]:await studentApi<PublishedResult[]>("/me/results") : null;
  const points = published ? (published[0]?.cgpa ?? null) : cgpa(results);

  const dueFees = sortBy(fees.filter((f) => f.status === "due"), (f) => f.due_date);
  const owed = dueFees.reduce((sum, f) => sum + f.amount, 0);
  const issued = sortBy(loans.filter((l) => !l.returned_at), (l) => l.due_date);
  const paid = sortBy(fees.filter((f) => f.status === "paid"), (f) => -time(`${f.due_date}T00:00:00Z`));

  // Monday to Saturday. On a Sunday "this week" means the one about to start.
  const asked = Number(query.week ?? 0);
  const offset = Number.isInteger(asked) ? Math.max(-8, Math.min(8, asked)) : 0;
  const weekday = weekdayOf(today);
  const monday = addDays(today, (weekday === 0 ? 1 : 1 - weekday) + offset * 7);
  const week = Array.from({ length: 6 }, (_, i) => {
    const date = addDays(monday, i);
    return { date, classes: classesOn(date, slots, changes).filter((c) => course.has(c.course_id)) };
  });
  const inWindow = (c: ClassOnDay) => clockMinutes(c.end) > DAY_START * 60 && clockMinutes(c.start) < DAY_END * 60;
  const starts = [...new Set(week.flatMap((d) => d.classes.filter(inWindow).map((c) => c.start)))].sort();
  const todays = (week.find((d) => d.date === today) ?? week[0]).classes.filter(inWindow);
  const sort = query.sort === "name" || query.sort === "due" ? query.sort : "attendance";
  const show = query.show === "low" || query.show === "due" ? query.show : "all";
  const href = (change: { week?: number; community?: string; sort?: string; show?: string }, hash = "") => {
    const params = new URLSearchParams();
    const w = change.week ?? offset;
    const c = change.community ?? community;
    const o = change.sort ?? sort;
    const f = change.show ?? show;
    if (w) params.set("week", String(w));
    if (c !== "discussions") params.set("community", c);
    if (o !== "attendance") params.set("sort", o);
    if (f !== "all") params.set("show", f);
    return `/${params.size ? `?${params}` : ""}${hash}`;
  };
  const classNote = (c: ClassOnDay) => (c.cancelled ? <Tag look="red" icon={AlertTriangle}>Cancelled</Tag> : c.changed ? <Tag look="amber" icon={AlertTriangle}>Changed</Tag> : null);

  // Results: each semester's SGPA and the CGPA over the semesters so far. Both are real records.
  const semesters = [...new Set(results.map((r) => r.semester))].sort((a, b) => a - b);
  const terms: { label: string; sgpa: number; cgpa: number }[] = semesters.flatMap((semester) => {
    const own = sgpa(results, semester);
    const running = cgpa(results.filter((r) => r.semester <= semester));
    return own === null || running === null ? [] : [{ label: `Sem ${semester}`, sgpa: Number(own), cgpa: Number(running) }];
  });
  const latest = published ? (published[0] ? {label:published[0].semester,sgpa:published[0].sgpa,cgpa:published[0].cgpa} : undefined) : terms.at(-1);
  const before = terms.at(-2);
  const change = latest && latest.sgpa !== null && before ? Number((latest.sgpa - before.sgpa).toFixed(2)) : null;

  // Community: questions from your courses, and events still to come.
  const roots = sortBy(posts.filter((p) => !p.parent_id), (p) => -time(p.created_at)).slice(0, 3);
  const upcoming = sortBy(events.filter((e) => time(e.starts_at) > nowMs), (e) => time(e.starts_at)).slice(0, 3);
  const registered = new Set(registrations.map((r) => r.event_id));

  // Academic plan and "continue": progress through each course's notes and videos, and what is due next.
  const unitAt = new Map(units.map((u) => [u.id, u.position]));
  const done = new Set(progress.map((p) => p.material_id));
  const plan = courses.map((c) => {
    const items = sortBy(materials.filter((m) => m.course_id === c.id), (m) => (unitAt.get(m.unit_id) ?? 0) * 1000 + m.title.length);
    const finished = items.filter((m) => done.has(m.id)).length;
    return { course: c, total: items.length, finished, nextItem: items.find((m) => !done.has(m.id)), nextDue: pending.find((a) => a.course_id === c.id) };
  });
  const openQuiz = (courseId: string) => quizzes.find((q) => q.course_id === courseId && time(q.opens_at) <= nowMs && time(q.closes_at) > nowMs && !attempts.some((a) => a.quiz_id === q.id && a.submitted_at && q.kind === "test"));
  const resume = plan.filter((p) => p.total > p.finished).slice(0, 4);

  // Career, requests, and the college.
  const applied = new Set(applications.map((a) => a.opening_id));
  const chance = sortBy(openings.filter((o) => time(o.closes_at) > nowMs && !applied.has(o.id)), (o) => time(o.closes_at));
  const eligible = chance.filter((o) => points === null || o.min_cgpa <= points);
  const drive = eligible[0];
  const request = sortBy(requests, (r) => -time(r.created_at))[0];
  const reupload = documents.find((d) => d.status === "rejected");
  const { people } = await chatPreview(false);
  const mentor = people.find((p) => p.role === "mentor") ?? people[0];
  const hallNotices = sortBy(notices, (n) => -time(n.published_at)).slice(0, 4);
  const next = nextClass(slots.filter((s) => course.has(s.course_id)), changes);
  const left = first ? dueStatus(first.due_at) : null;

  // What Pip says: the most urgent thing first, in plain words, each line from the student's own records.
  const lowest = presence[0];
  const tips: Tip[] = [];
  if (first && left) tips.push({ text: `${first.title} (${first.course.name}) is your most urgent task. ${left.label}. It is worth ${first.max_marks} marks, so do this one first.`, href: `/assignments/${first.id}`, action: "Open assignment" });
  if (lowest?.low) tips.push({ text: `${lowest.course.name} is at ${lowest.percent}%, below the ${MIN_ATTENDANCE}% the college asks for. Go to the next ${lowest.needed} classes to get back to ${MIN_ATTENDANCE}%.`, href: "/academics/attendance", action: "See attendance" });
  else if (overall.held) tips.push({ text: `All your subjects are above ${MIN_ATTENDANCE}%. Overall you have attended ${overall.attended} of ${overall.held} classes.`, href: "/academics/attendance", action: "See attendance" });
  if (owed > 0) tips.push({ text: `You owe ${rupees(owed)} across ${dueFees.length} ${dueFees.length === 1 ? "item" : "items"}. The earliest due date is ${fmtDate(dueFees[0].due_date)}. You can pay everything at once or one item at a time.`, href: "/fees", action: "Go to fees" });
  if (next) tips.push({ text: `Your next class is ${course.get(next.course_id)?.name} at ${fmtClock(next.start)}, in ${next.where}.`, href: "/academics/timetable", action: "Open timetable" });
  if (points !== null) tips.push({ text: `Your CGPA is ${points}. That is your average grade across every semester so far, out of 10.`, href: "/academics/results", action: "See results" });

  // Figure cards: attendance so far, CGPA, fees paid against fees raised, and where each assignment stands.
  const gap = overall.percent - MIN_ATTENDANCE;
  const raised = fees.reduce((sum, f) => sum + f.amount, 0);
  const settled = fees.filter((f) => f.status === "paid").reduce((sum, f) => sum + f.amount, 0);
  const stand = { pending: pending.length, review: assignments.filter((a) => a.state === "submitted").length, graded: assignments.filter((a) => a.state === "graded").length, missed: assignments.filter((a) => a.state === "missed").length };
  const standTotal = Math.max(1, stand.pending + stand.review + stand.graded + stand.missed);

  // Subject overview: one row per course, filtered and sorted by the query.
  const overview = sortBy(
    presence.map((s) => ({ s, due: pending.filter((a) => a.course_id === s.course.id).length, plan: plan.find((p) => p.course.id === s.course.id)! }))
      .filter((r) => (show === "low" ? r.s.low : show === "due" ? r.due > 0 : true)),
    (r) => (sort === "name" ? r.s.course.name : sort === "due" ? -r.due : r.s.percent),
  );
  const greeting = nowMinutes() < 720 ? "Good morning" : nowMinutes() < 1020 ? "Good afternoon" : "Good evening";


  return (
    <div className="flex flex-col gap-6 xl:gap-8" data-wide>
      {dataMode() === "fastapi" && <p role="status" className="mb-6 rounded-xl border border-edge bg-card p-4 text-muted">Connected to the shared database. Course-result charts, quizzes, discussions, events, documents and some service previews are not connected to this dashboard yet; empty previews for those areas do not mean no records exist.</p>}
      <header className="flex flex-col gap-4 pt-1">
        <p className="inline-flex w-fit items-center gap-2 rounded-full bg-field px-3 py-1.5 text-sm text-muted ring-1 ring-edge/30">
          <span aria-hidden className="size-2 rounded-full bg-green motion-safe:animate-pulse" />{greeting}, {student.name.split(/\s+/)[0]} · Updated <strong className="font-semibold text-ink">{fmtTime(new Date())}</strong>
        </p>
        <div>
          <h1 className="text-3xl leading-tight font-medium tracking-tight sm:text-4xl">Your day<br className="sm:hidden" /> at a glance</h1>
          <p className="mt-2 text-muted">{fmtLongDate(new Date())} · {student.program} · Semester {student.semester}</p>
        </div>
      </header>

      {/* What needs a look today, as a scrolling strip. Each item opens the place to deal with it. */}
      <section aria-label="Today at a glance" className="soft no-scrollbar -mx-3 flex snap-x items-center divide-x divide-line overflow-x-auto rounded-xl bg-card sm:mx-0">
        {next && <Chip href="/academics/timetable" look="lav" icon="clock">Next: {course.get(next.course_id)?.name}, {fmtClock(next.start)}, {next.where}</Chip>}
        {first && left && <Chip href={`/assignments/${first.id}`} look={left.tone} icon={chipIcon(left.tone)}>{first.title}: {left.label.charAt(0).toLowerCase()}{left.label.slice(1)}</Chip>}
        {owed > 0 ? <Chip href="/fees" look="amber" icon="coin">Fees due: {rupees(owed)}</Chip> : <Chip href="/fees" look="green" icon="check">Fees paid</Chip>}
        {request && <Chip href="/more/requests" look={request.status === "pending" ? "lav" : request.status === "approved" ? "green" : "red"} icon="request">Request: {request.kind}, {request.status === "pending" ? "under review" : request.status}</Chip>}
        {drive && <Chip href="/more/placements" look="lime" icon="case">Placement drive: {drive.company}, you are eligible, closes {fmtDate(drive.closes_at)}</Chip>}
        {reupload && <Chip href="/more/documents" look="red" icon="folder">Document needed: {reupload.kind}</Chip>}
      </section>

      {/* Figure cards: the four numbers that matter, each with how it is moving. */}
      <section aria-label="Key figures" className="no-scrollbar -mx-3 flex snap-x items-stretch gap-4 overflow-x-auto px-3 pb-2 sm:mx-0 sm:px-0">
        <Kpi href="/academics/attendance" icon="check" kind="Attendance" name="All subjects" figure={overall.held ? `${overall.percent}%` : "None"}
          pill={overall.held ? <Tag look={gap >= 0 ? "green" : "red"} icon={gap >= 0 ? ArrowUpRight : ArrowDownRight}>{Math.abs(gap)} {gap >= 0 ? "above" : "below"} minimum</Tag> : <Tag>No classes yet</Tag>}>
          <SegMeter value={overall.percent} minimum={MIN_ATTENDANCE} fill={overall.low ? "bg-amber-fill" : "bg-chart"} label={`Attendance ${overall.percent}% against the ${MIN_ATTENDANCE}% minimum`} />
        </Kpi>
        <Kpi href="/academics/results" icon="medal" kind="Results" name="CGPA, out of 10" figure={points ?? "None"}
          pill={latest && before && change !== null ? <Tag look={change >= 0 ? "green" : "red"} icon={change >= 0 ? ArrowUpRight : ArrowDownRight}>{change >= 0 ? "Up" : "Down"} {Math.abs(change)} from {before.label}</Tag> : <Tag>{latest ? `${latest.label} SGPA ${latest.sgpa}` : "Nothing published"}</Tag>}>
          <SegMeter value={Number(points ?? 0)} max={10} delay={120} label={`CGPA ${points ?? "none"} out of 10`} />
        </Kpi>
        <Kpi href="/fees" icon="coin" kind="Fees" name={owed > 0 ? "Amount due" : "All clear"} figure={owed > 0 ? rupees(owed) : "Paid up"}
          pill={owed > 0 ? <Tag look={dueFees[0].due_date < today ? "red" : "amber"} icon={dueFees[0].due_date < today ? AlertTriangle : Clock}>{dueFees[0].due_date < today ? "Overdue since" : "Earliest"} {fmtDate(dueFees[0].due_date)}</Tag> : <Tag look="green" icon={Check}>Nothing due</Tag>}>
          <SegMeter value={raised ? (settled / raised) * 100 : 100} delay={240} label={`${rupees(settled)} of ${rupees(raised)} paid`} />
        </Kpi>
        <Kpi href="/assignments" icon="box" kind="Assignments" name="Handed in" figure={`${stand.review + stand.graded} of ${standTotal}`}
          pill={first && left ? <Tag look={left.tone} icon={toneIcon(left.tone)}>{left.label.split(" · ")[0]}</Tag> : <Tag look="green" icon={Check}>All submitted</Tag>}>
          <SegMeter value={((stand.review + stand.graded) / standTotal) * 100} delay={360} label={`${stand.review + stand.graded} of ${standTotal} assignments handed in; ${stand.pending} still open`} />
        </Kpi>
      </section>

      {tips.length > 0 && <Buddy persona="pip" tips={tips} />}


      <section id="overview" aria-label="Subject overview" className={card}>
        <Title sub={`Tap a column to sort. The college asks for ${MIN_ATTENDANCE}% attendance.`} aside={
          <nav aria-label="Filter subjects" className="flex flex-wrap gap-1 rounded-full bg-field p-1 ring-1 ring-edge/30">
            {([["all", "All"], ["low", "Low attendance"], ["due", "Work due"]] as const).map(([key, text]) => (
              <Link key={key} href={href({ show: key }, "#overview")} scroll={false} aria-current={show === key ? "page" : undefined}
                className={`flex min-h-11 items-center rounded-full px-4 text-sm font-semibold motion-safe:transition-colors ${show === key ? "bg-lime on-lime" : "text-muted hover:bg-surface"}`}>{text}</Link>
            ))}
          </nav>
        }>Subject overview</Title>
        <div role="region" aria-label="Subject overview table" tabIndex={0} className="no-scrollbar overflow-x-auto rounded-lg ring-1 ring-line">
          <table className="w-full min-w-[40rem] border-collapse text-left">
            <caption className="sr-only">Attendance, work due and progress for each subject, {sort === "name" ? "by name" : sort === "due" ? "most work due first" : "lowest attendance first"}</caption>
            <thead>
              <tr className="border-b border-line text-sm text-muted">
                <th scope="col" className="w-14 px-4 py-2 font-normal">No</th>
                <th scope="col" aria-sort={sort === "name" ? "ascending" : "none"} className="px-4 py-2 font-normal"><Link href={href({ sort: "name" }, "#overview")} scroll={false} className="inline-flex min-h-11 items-center gap-1 hover:text-ink">Subject <span aria-hidden>↕</span></Link></th>
                <th scope="col" aria-sort={sort === "attendance" ? "ascending" : "none"} className="px-4 py-2 font-normal"><Link href={href({ sort: "attendance" }, "#overview")} scroll={false} className="inline-flex min-h-11 items-center gap-1 hover:text-ink">Attendance <span aria-hidden>↕</span></Link></th>
                <th scope="col" aria-sort={sort === "due" ? "descending" : "none"} className="px-4 py-2 font-normal"><Link href={href({ sort: "due" }, "#overview")} scroll={false} className="inline-flex min-h-11 items-center gap-1 hover:text-ink">Work due <span aria-hidden>↕</span></Link></th>
                <th scope="col" className="px-4 py-2 font-normal">Course progress</th>
              </tr>
            </thead>
            <tbody>
              {overview.length === 0 && <tr><td colSpan={5} className="px-4 py-6 text-muted">No subjects match this filter.</td></tr>}
              {overview.map(({ s, due, plan: p }, i) => (
                <tr key={s.course.id} className="border-b border-line last:border-b-0 hover:bg-surface motion-safe:transition-colors">
                  <td className="px-4 py-3 text-muted tabular-nums">#{i + 1}</td>
                  <td className="px-4 py-3"><Link href={`/academics/courses/${s.course.id}`} className="flex min-h-11 flex-col justify-center font-semibold hover:underline">{s.course.name}<span className="text-sm font-normal text-muted">{s.course.code}</span></Link></td>
                  <td className="px-4 py-3"><Tag look={s.low ? "red" : "green"} icon={s.low ? ArrowDownRight : ArrowUpRight}>{s.percent}%{s.low ? " · Low" : ""}</Tag></td>
                  <td className="px-4 py-3">{due > 0 ? <Tag look="amber" icon={Clock}>{due} to submit</Tag> : <span className="text-muted">None</span>}</td>
                  <td className="min-w-40 px-4 py-3"><Bar percent={p.total ? (p.finished / p.total) * 100 : 0} label={`${s.course.name}: ${p.finished} of ${p.total} items done`} /><span className="block text-sm text-muted">{p.finished} of {p.total} items</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {presence.filter((s) => s.low).map((s) => (
          <p key={s.course.id} className="mt-4 rounded-lg bg-amber-soft p-4 text-sm">
            <span className="mb-1 flex items-center gap-2 font-semibold text-amber"><AlertTriangle size={16} aria-hidden />Action required</span>
            {s.course.name} is at {s.percent}%. Attend the next {s.needed} classes to reach {MIN_ATTENDANCE}%.
          </p>
        ))}
      </section>

      <div className="grid gap-6 xl:grid-cols-2 xl:gap-8">
        <section aria-label="Assignments" className={card} style={wait(5)}>
          <Title sub={`${pending.length} to submit`} aside={<Link href="/assignments" className={action}>All assignments</Link>}>Assignments</Title>
          {first && (
            <div className="mb-4 rounded-lg bg-night p-4 text-white">
              <p className="text-sm text-night-muted">Time left for {first.title}</p>
              <Countdown due={first.due_at} start={nowMs} dark />
            </div>
          )}
          <ul className="flex flex-col gap-3">
            {assignments.length === 0 && <li className={`${nested} text-muted`}>No assignments yet.</li>}
            {[...pending, ...assignments.filter((a) => a.state !== "pending")].slice(0, 3).map((a) => {
              const d = dueStatus(a.due_at);
              return (
                <li key={a.id} className={`${nested} flex flex-wrap items-center gap-x-4 gap-y-2`}>
                  <span className="min-w-0 basis-full">
                    <span className="block font-semibold">{a.title}</span>
                    <span className="block text-sm text-muted">{a.course.name} · {a.max_marks} marks</span>
                  </span>
                  {a.state === "pending" ? <Tag look={d.tone} icon={toneIcon(d.tone)}>{d.label.split(" · ")[0]}</Tag>
                    : a.state === "submitted" ? <Tag icon={Clock}>Under review</Tag>
                    : a.state === "graded" ? <Tag look="green" icon={Check}>Graded{a.grade ? `: ${a.grade.marks}/${a.max_marks}` : ""}</Tag>
                    : <Tag look="red" icon={AlertTriangle}>Missed</Tag>}
                  <Link href={`/assignments/${a.id}`} className={a.state === "pending" ? primary : action}>{a.state === "pending" ? "Submit" : "Open"}</Link>
                </li>
              );
            })}
          </ul>
        </section>

        <section aria-label="Fees and library" className={card} style={wait(8)}>
          <Title>Fees and library</Title>
          <ul className="flex flex-col gap-3">
            {(dueFees.length ? dueFees.slice(0, 2) : paid.slice(0, 1)).map((f) => (
              <li key={f.id} className={`${nested} flex flex-wrap items-center gap-x-3 gap-y-2`}>
                <span className="min-w-0 flex-1 max-sm:basis-full"><span className="block font-semibold">{f.title}</span><span className="block text-sm text-muted">{rupees(f.amount)} · {f.status === "due" ? `due ${fmtDate(f.due_date)}` : "paid"}</span></span>
                {f.status === "due" ? <Tag look="amber" icon={Clock}>Due</Tag> : <Tag look="green" icon={Check}>Paid</Tag>}
                <Link href="/fees" className={f.status === "due" ? primary : action}>{f.status === "due" ? "Pay" : "Receipt"}</Link>
              </li>
            ))}
            {issued.slice(0, 2).map((l) => {
              const overdue = l.due_date < today;
              return (
                <li key={l.id} className={`${nested} flex flex-wrap items-center gap-x-3 gap-y-2`}>
                  <span className="min-w-0 flex-1 max-sm:basis-full"><span className="block font-semibold">{book.get(l.book_id)?.title}</span><span className="block text-sm text-muted">{overdue ? `Overdue since ${fmtDate(l.due_date)}` : `Due ${fmtDate(l.due_date)}`}</span></span>
                  {overdue ? <Tag look="red" icon={AlertTriangle}>Overdue</Tag> : <Tag look="amber" icon={Clock}>Due soon</Tag>}
                  {!overdue && l.renewals < 2 && <ActionButton action="renewLoan" id={l.id}>Renew</ActionButton>}
                </li>
              );
            })}
          </ul>
          <div className="mt-auto flex pt-5 flex-wrap gap-4">
            <Link href="/fees" className="inline-flex min-h-11 items-center font-semibold underline decoration-teal decoration-2 underline-offset-4">Fee details</Link>
            <Link href="/more/library" className="inline-flex min-h-11 items-center font-semibold underline decoration-teal decoration-2 underline-offset-4">Library account</Link>
          </div>
        </section>
      </div>

        <section aria-label="Timetable" className={card} style={wait(4)}>
          <Title aside={
            <div className="flex flex-wrap items-center gap-2">
              <Link href={href({ week: offset - 1 })} scroll={false} aria-label="Previous week" className="flex size-11 items-center justify-center rounded-full border border-line hover:bg-surface"><ChevronLeft size={18} aria-hidden /></Link>
              <span className="min-w-28 text-center text-sm font-semibold">{offset === 0 ? "This week" : `${fmtDate(week[0].date)} to ${fmtDate(week[5].date)}`}</span>
              <Link href={href({ week: offset + 1 })} scroll={false} aria-label="Next week" className="flex size-11 items-center justify-center rounded-full border border-line hover:bg-surface"><ChevronRight size={18} aria-hidden /></Link>
              <Link href="/academics/timetable?view=week" className={action}>Full timetable</Link>
            </div>
          }>Timetable · week of {fmtDate(week[0].date)}</Title>
          <div className="hidden overflow-x-auto md:block">
            <div role="table" aria-label={`Classes, ${DAY_START} AM to ${DAY_END - 12} PM`} className="grid min-w-[44rem] grid-cols-[4.5rem_repeat(6,minmax(0,1fr))] gap-2">
              <div role="row" className="contents">
                <span role="columnheader"><span className="sr-only">Time</span></span>
                {week.map((d) => {
                  const [name, number] = fmtDate(d.date).replace(",", "").split(" ");
                  return <span key={d.date} role="columnheader" className={`rounded-full py-1.5 text-center text-sm font-semibold ${d.date === today ? "bg-lime on-lime" : "bg-field"}`}>{name} {number}{d.date === today && <span className="sr-only">, today</span>}</span>;
                })}
              </div>
              {starts.length === 0 && <p className={`${nested} col-span-7 text-muted`}>No classes this week.</p>}
              {starts.map((start) => (
                <div key={start} role="row" className="contents">
                  <span role="rowheader" className="pt-3 text-sm font-semibold tabular-nums">{fmtClock(start).replace(" ", "")}</span>
                  {week.map((d) => {
                    const c = d.classes.find((k) => k.start === start && inWindow(k));
                    return c ? (
                      <Link key={d.date} role="cell" href="/academics/timetable?view=week" title={`${course.get(c.course_id)?.name}, ${fmtClock(c.start)} to ${fmtClock(c.end)}, room ${c.where}`}
                        className={`flex min-h-20 flex-col justify-center gap-0.5 rounded-lg p-3 text-sm hover:brightness-95 motion-safe:transition-[filter] ${d.date === today && !c.cancelled ? "bg-lime on-lime" : "bg-field"}`}>
                        <span className={`font-semibold ${c.cancelled ? "line-through" : ""}`}>{course.get(c.course_id)?.name}</span>
                        <span className="text-muted">{c.where}</span>
                        {classNote(c)}
                      </Link>
                    ) : <span key={d.date} role="cell" className="stripes flex min-h-20 items-center justify-center rounded-lg text-sm text-muted">Free</span>;
                  })}
                </div>
              ))}
            </div>
          </div>
          <ul className="flex flex-col gap-3 md:hidden">
            {todays.length === 0 && <li className={`${nested} text-muted`}>No classes today.</li>}
            {todays.map((c) => (
              <li key={c.id} className={`${nested} flex items-center gap-4`}>
                <span className="w-16 shrink-0 text-sm font-semibold tabular-nums">{fmtClock(c.start)}</span>
                <span className="min-w-0 flex-1"><span className={`block font-semibold ${c.cancelled ? "line-through" : ""}`}>{course.get(c.course_id)?.name}</span><span className="block text-sm text-muted">{c.where}</span></span>
                {classNote(c)}
              </li>
            ))}
          </ul>
          <p className="mt-4 text-sm text-muted">Rooms and changes show on each class.</p>
          <div className="mt-3 flex flex-wrap gap-3"><Link href="/academics/exams" className={action}>Exam timetable</Link></div>
        </section>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)] xl:gap-8">
        <section aria-label="Continue where you left off" className={card} style={wait(6)}>
          <Title>Continue where you left off</Title>
          <ul className="flex flex-col gap-3">
            {resume.length === 0 && <li className={`${nested} text-muted`}>You are all caught up on notes and videos.</li>}
            {resume.map((p) => {
              const quiz = openQuiz(p.course.id);
              return (
                <li key={p.course.id} className={`${nested} flex flex-col gap-2`}>
                  <span className="flex items-center justify-between gap-3"><span className="font-semibold">{p.course.name}</span><span className="text-sm text-muted">{p.finished} of {p.total} items</span></span>
                  <Bar percent={(p.finished / p.total) * 100} label={`${p.course.name}: ${p.finished} of ${p.total} items done`} />
                  <span className="flex flex-wrap items-center justify-between gap-3">
                    <span className="min-w-0 text-sm text-muted">{p.nextItem ? `Next: ${p.nextItem.title}` : "Nothing left"}</span>
                    <span className="flex gap-2">
                      {quiz && <Link href="/academics/quizzes" className={action}>Start quiz</Link>}
                      <Link href={`/academics/courses/${p.course.id}`} className={primary}>Resume</Link>
                    </span>
                  </span>
                </li>
              );
            })}
          </ul>
          <div className="mt-auto flex pt-4 flex-wrap gap-2">
            <Link href="/academics/courses" className={action}>Notes and recordings</Link>
            <Link href="/more/library" className={action}>E-books and library</Link>
          </div>
        </section>

        <section aria-label="Academic plan" className={card} style={wait(3)}>
              <Title>Academic plan · Semester {student.semester}</Title>
              <ul className="grid flex-1 auto-rows-fr gap-3 2xl:grid-cols-2">
                {plan.map((p) => (
                  <li key={p.course.id}>
                    <Link href={`/academics/courses/${p.course.id}`} className={`${nested} flex h-full flex-col justify-center hover:bg-surface motion-safe:transition-colors`}>
                      <span className="flex items-center justify-between gap-3"><span className="font-semibold">{p.course.name}</span><span className="text-sm text-muted">{p.finished} of {p.total} items</span></span>
                      <Bar percent={p.total ? (p.finished / p.total) * 100 : 0} label={`${p.course.name}: ${p.finished} of ${p.total} items done`} />
                      <span className="block text-sm text-muted">{p.nextDue ? `Next: ${p.nextDue.title} due ${fmtDate(p.nextDue.due_at)}` : p.nextItem ? `Next: ${p.nextItem.title}` : "All done for now"}</span>
                    </Link>
                  </li>
                ))}
              </ul>
              <Link href="/academics/exams" className="mt-auto inline-flex self-start pt-4 min-h-11 items-center font-semibold underline decoration-teal decoration-2 underline-offset-4">Exam timetable and full plan</Link>
            </section>
      </div>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.55fr)_minmax(0,1fr)] xl:gap-8">
        <section aria-label="Community" className={card} style={wait(1)}>
          <Title aside={<Link href="/more/discussions" className={action}>All discussions</Link>}>Community</Title>
          <h3 className="mb-2 text-sm font-semibold text-muted">Discussions</h3>
          <ul className="flex flex-col gap-3">
            {roots.length === 0 && <li className={`${nested} text-muted`}>No questions yet. Ask the first one.</li>}
            {roots.map((p) => {
              const replies = posts.filter((r) => r.parent_id === p.id).length;
              return (
                <li key={p.id}>
                  <Link href={`/more/discussions/${p.id}`} className={`${nested} flex flex-wrap items-center gap-x-4 gap-y-2 hover:bg-surface motion-safe:transition-colors`}>
                    <span className="min-w-0 flex-1 max-sm:basis-full">
                      <span className="block text-sm text-muted">{course.get(p.course_id)?.name} · asked {fmtDateTime(p.created_at)}</span>
                      <span className="block font-semibold">{p.title}</span>
                      <span className="block text-sm text-muted">{replies} {replies === 1 ? "reply" : "replies"}</span>
                    </span>
                    {replies > 0 ? <Tag look="green" icon={Check}>Has replies</Tag> : <Tag look="amber" icon={CircleDot}>Open</Tag>}
                  </Link>
                </li>
              );
            })}
          </ul>
          <h3 className="mt-6 mb-2 text-sm font-semibold text-muted">Coming up</h3>
          <ul className="flex flex-col gap-3">
            {upcoming.length === 0 && <li className={`${nested} text-muted`}>No events coming up.</li>}
            {upcoming.slice(0, 2).map((e) => {
              const [, day, month] = fmtDate(e.starts_at).replace(",", "").split(" ");
              return (
                <li key={e.id} className={`${nested} flex flex-wrap items-center gap-4`}>
                  <span aria-hidden className="on-lime flex size-14 shrink-0 flex-col items-center justify-center rounded-lg bg-lime leading-5"><span className="text-lg font-bold tabular-nums">{day}</span><span className="text-sm">{month}</span></span>
                  <span className="min-w-0 flex-1 max-sm:basis-full"><span className="block font-semibold">{e.title}</span><span className="block text-sm text-muted">{fmtTime(e.starts_at)} · {e.venue}</span></span>
                  {registered.has(e.id) ? <Tag look="green" icon={Check}>You are going</Tag> : <ActionButton action="registerEvent" id={e.id}>Join</ActionButton>}
                </li>
              );
            })}
          </ul>
          <div className="mt-auto flex flex-wrap gap-3 pt-5">
            <Link href="#ask" className={action}>Start a discussion</Link>
            <Link href="/more/campus" className={action}>All events and clubs</Link>
          </div>
        </section>

        <section id="ask" aria-label="Ask a doubt" className={card} style={wait(7)}>
          <Title sub="Replies show up in Community.">Ask a doubt</Title>
          <ActionForm form="discussion" options={{ courseId: courses.map((c) => ({ value: c.id, label: c.name })) }} />
          {mentor && <Link href={`/more/messages/${mentor.id}`} className={`${action} mt-4 self-start`}><Glyph name="chat" size={22} />Still stuck? Message {mentor.name}</Link>}
        </section>
      </div>

      <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-3 xl:gap-8">
        <section aria-label="Results" className={card} style={wait(7)}>
          <Title>Results</Title>
          <SegMeter value={Number(points ?? 0)} max={10} label={`CGPA ${points ?? "none"} out of 10`} />
          <p className="mt-5 text-4xl leading-none font-light tabular-nums">{points ?? "None"}<span className="ml-2 text-base text-muted">CGPA</span></p>
          {latest ? (
            <p className={`${nested} mt-4 text-sm`}>
              SGPA {latest.label}: <strong>{latest.sgpa}</strong>
              {before && change !== null && <span className="text-muted"> · {change < 0 ? "Down" : "Up"} {Math.abs(change)} from {before.label}</span>}
            </p>
          ) : <p className="mt-3 text-muted">Nothing published yet.</p>}
          <div className="mt-auto flex pt-4 flex-wrap items-center gap-3">
            <Link href="/academics/results" className={action}>Apply for revaluation</Link>
            <Link href="/academics/results" className="inline-flex min-h-11 items-center font-semibold underline decoration-teal decoration-2 underline-offset-4">All results</Link>
          </div>
        </section>

        <section aria-label="Career" className={card} style={wait(9)}>
          <Title sub={drive ? "1 new opportunity for you" : "Nothing new for you right now"}>Career</Title>
          <ul className="flex flex-col gap-3">
            {drive && (
              <li className={`${nested} flex flex-col gap-2`}>
                <span className="flex items-center justify-between gap-3"><span className="font-semibold">{drive.role} · {drive.company}</span><Tag look="lime">New</Tag></span>
                <span className="text-sm text-muted">Eligibility: CGPA {drive.min_cgpa} or more. You qualify. Closes {fmtDate(drive.closes_at)}.</span>
                <span><ActionButton action="applyOpening" id={drive.id}>Apply</ActionButton></span>
              </li>
            )}
            <li><Link href="/more/placements" className={`${nested} block hover:bg-surface motion-safe:transition-colors`}><span className="block font-semibold">Your applications</span><span className="block text-sm text-muted">{applications.length ? `${applications.length} so far. Track every stage.` : "Track every stage and interview here."}</span></Link></li>
            <li><Link href="/more/placements/resume" className={`${nested} block hover:bg-surface motion-safe:transition-colors`}><span className="block font-semibold">Résumé</span><span className="block text-sm text-muted">Edit your career profile</span></Link></li>
          </ul>
          <Link href="/more/placements" className="mt-auto inline-flex self-start pt-4 min-h-11 items-center font-semibold underline decoration-teal decoration-2 underline-offset-4">Placement updates</Link>
        </section>

        <section aria-label="Your faculty" className={card} style={wait(10)}>
          <Title sub={`${people.length} ${people.length === 1 ? "person" : "people"} to message`}>Your faculty</Title>
          <ul className="flex flex-col gap-3">
            {people.slice(0, 3).map((p) => (
              <li key={p.id} className={`${nested} flex items-center gap-3`}>
                <span className="min-w-0 flex-1"><span className="block font-semibold">{p.name}</span><span className="block text-sm text-muted capitalize">{p.role}</span></span>
                <Link href={`/more/messages/${p.id}`} className={action} aria-label={`Message ${p.name}`}>Message</Link>
              </li>
            ))}
          </ul>
          <Link href="/more/messages" className="mt-auto inline-flex self-start pt-4 min-h-11 items-center font-semibold underline decoration-teal decoration-2 underline-offset-4">All messages</Link>
        </section>
      </div>

      <div className="grid gap-6 md:grid-cols-2 xl:gap-8">
        <section aria-label="Requests and documents" className={card} style={wait(11)}>
          <Title>Requests and documents</Title>
          {request ? (
            <Link href="/more/requests" className={`${nested} flex flex-col gap-2 hover:bg-surface motion-safe:transition-colors`}>
              <span className="font-semibold">{request.kind}</span>
              <span className="text-sm text-muted">Raised {fmtDate(request.created_at)}</span>
              {request.status === "pending" ? <span><Tag look="lav" icon={Clock}>Under review</Tag></span> : request.status === "approved" ? <span><Tag look="green" icon={Check}>Approved</Tag></span> : <span><Tag look="red" icon={AlertTriangle}>Rejected</Tag></span>}
            </Link>
          ) : <p className={`${nested} text-muted`}>No requests yet.</p>}
          <div className="mt-4 flex flex-wrap gap-2">
            {[["Bonafide certificate", "/more/requests"], ["Leave application", "/more/requests"], ["Transcript", "/more/requests"], ["Hostel", "/more/hostel"]].map(([label, to]) => (
              <Link key={label} href={to} className={`${action} !bg-field`}>{label}</Link>
            ))}
          </div>
          <div className="mt-auto flex pt-4 flex-wrap gap-3">
            <Link href="/more/requests" className={primary}>New request</Link>
            <Link href="/more/help" className={action}>Get help</Link>
          </div>
        </section>

        <section aria-label="From the college" className={card} style={wait(12)}>
          <Title aside={<Link href="/academics/notices" className="inline-flex min-h-11 items-center font-semibold underline decoration-teal decoration-2 underline-offset-4">All announcements</Link>}>From the college</Title>
          <ul className="flex flex-col gap-3">
            {hallNotices.length === 0 && <li className={`${nested} text-muted`}>Nothing new from the college.</li>}
            {hallNotices.map((n) => (
              <li key={n.id}><Link href="/academics/notices" className={`${nested} block hover:bg-surface motion-safe:transition-colors`}>
                <span className="block text-sm text-muted">{n.source} · {fmtDate(n.published_at)}</span>
                <span className="block font-semibold">{n.title}</span>
              </Link></li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
