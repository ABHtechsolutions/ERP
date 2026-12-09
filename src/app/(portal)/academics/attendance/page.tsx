import { dataMode } from "@/lib/data/mode";
import { SharedAttendance } from "@/features/portal/screens";
import type { Metadata } from "next";
import { Metric, SegMeter } from "@/components/charts";
import { ActionForm } from "@/components/client";
import { Buddy, type Tip } from "@/components/pixel";
import { Disclosure, ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { byId, currentCourses, load, sortBy, time } from "@/features/data";
import { attendanceSummary, MIN_ATTENDANCE } from "@/lib/domain/academics";
import { fmtDate } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Attendance" };

export default async function Attendance() {
  if(dataMode() === "fastapi")return <SharedAttendance/>;
  const [courses, attendance, corrections] = await Promise.all([currentCourses(), load("attendance"), load("attendance_corrections")]);
  const course = byId(courses);
  const records = byId(attendance);
  const requested = new Set(corrections.map((c) => c.attendance_id));
  const columns = courses.map((c) => ({ id: c.id, name: c.name, ...attendanceSummary(attendance.filter((a) => a.course_id === c.id)) }));
  const overall = attendanceSummary(attendance.filter((a) => course.has(a.course_id)));
  const absences = sortBy(attendance.filter((a) => a.status === "absent" && !requested.has(a.id) && course.has(a.course_id)), (a) => a.date).reverse();

  const worst = sortBy(columns, (c) => c.percent)[0];
  const tips: Tip[] = [
    { text: `Attendance is the share of classes you went to: classes attended divided by classes held. The college asks for at least ${MIN_ATTENDANCE}% in every subject.${overall.held ? ` Overall you are at ${overall.percent}%.` : ""}` },
    ...(worst ? [worst.low
      ? { text: `${worst.name} is at ${worst.percent}% (${worst.attended} of ${worst.held} classes). Go to the next ${worst.needed} classes in a row to reach ${MIN_ATTENDANCE}%.` }
      : { text: `Every subject is above ${MIN_ATTENDANCE}%. The lowest is ${worst.name} at ${worst.percent}%.` }] : []),
    ...(absences.length ? [{ text: `You have ${absences.length} ${absences.length === 1 ? "absence" : "absences"} you have not queried. If you were present, use "Request a correction" lower on this page and faculty will review it.` }] : []),
  ];

  return (
    <>
      <PageHeader title="Attendance" subtitle={`Minimum ${MIN_ATTENDANCE}% in each subject`} back={{ href: "/academics", label: "Academics" }} />
      <div className="mb-8"><Buddy persona="sage" tips={tips} /></div>
      {overall.held > 0 && (
        <section aria-label="Attendance graphs" className="mb-8 grid items-stretch gap-4 md:grid-cols-2 2xl:grid-cols-4">
          <div className="soft rounded-xl bg-card p-6 motion-safe:animate-rise md:col-span-2 2xl:col-span-4 sm:p-8">
            <Metric title="This semester" aside={overall.low ? <Status tone="amber">Low attendance</Status> : <Status tone="green">On track</Status>}
              meter={<div className="max-w-2xl"><SegMeter value={overall.percent} minimum={MIN_ATTENDANCE} fill={overall.low ? "bg-amber-fill" : "bg-chart"} label={`Overall attendance ${overall.percent}%, minimum ${MIN_ATTENDANCE}%`} /></div>}
              figure={`${overall.percent}%`} caption={`${overall.attended} of ${overall.held} classes attended. The dashed line is the ${MIN_ATTENDANCE}% minimum.`} />
          </div>
          {sortBy(columns, (c) => c.percent).map((c, i) => (
            <div key={c.id} className="soft rounded-xl bg-card p-6 motion-safe:animate-rise" style={{ animationDelay: `${(i + 1) * 70}ms` }}>
              <Metric title={c.name} aside={c.low ? <Status tone="amber">Low</Status> : undefined}
                meter={<SegMeter value={c.percent} minimum={MIN_ATTENDANCE} delay={(i + 1) * 120} fill={c.low ? "bg-amber-fill" : "bg-chart"} label={`${c.name}: ${c.percent}% attendance, ${c.attended} of ${c.held} classes`} />}
                figure={`${c.percent}%`} caption={`${c.attended} of ${c.held} classes`} />
            </div>
          ))}
        </section>
      )}

      <ListOr items={courses} empty="No attendance recorded" render={(c) => {
        const rows = sortBy(attendance.filter((a) => a.course_id === c.id), (a) => a.date).reverse();
        const s = attendanceSummary(rows);
        return (
          <Row key={c.id} title={c.name}
            meta={`${s.attended} of ${s.held} classes. ${s.low ? `Attend the next ${s.needed} to reach ${MIN_ATTENDANCE}%.` : s.canMiss ? `You can miss ${s.canMiss} more and stay above ${MIN_ATTENDANCE}%.` : "Do not miss the next class."}`}
            status={s.low ? <Status tone="amber">Low attendance</Status> : <Status tone="green">On track</Status>}
            figure={`${s.percent}%`}>
            <Disclosure label="Class-by-class record">
              <ul className="grid grid-cols-2 gap-x-4 text-sm sm:grid-cols-4">
                {rows.map((r) => <li key={r.id} className={r.status === "absent" ? "font-semibold text-red" : "text-muted"}>{fmtDate(r.date)}: {r.status === "absent" ? "Absent" : "Present"}</li>)}
              </ul>
            </Disclosure>
          </Row>
        );
      }} />

      <div className="mt-8">
        <Section title="Correction requests">
          <ListOr items={sortBy(corrections, (c) => -time(c.created_at))} empty="No requests" render={(c) => {
            const record = records.get(c.attendance_id)!;
            return <Row key={c.id} title={`${course.get(record.course_id)?.name}, ${fmtDate(record.date)}`} meta={c.reason}
              status={<Status tone={c.status === "approved" ? "green" : c.status === "rejected" ? "red" : "amber"}>{c.status === "pending" ? "Waiting for faculty" : c.status === "approved" ? "Approved" : "Rejected"}</Status>} />;
          }} />
          {absences.length > 0 && (
            <Disclosure label="Request a correction">
              <ActionForm form="correction" options={{ attendanceId: absences.map((a) => ({ value: a.id, label: `${course.get(a.course_id)!.name}, ${fmtDate(a.date)}` })) }} />
            </Disclosure>
          )}
        </Section>
      </div>
    </>
  );
}
