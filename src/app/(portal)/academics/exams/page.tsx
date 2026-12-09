import { dataMode } from "@/lib/data/mode";
import { SharedExams } from "@/features/portal/screens";
import type { Metadata } from "next";
import Link from "next/link";
import { ActionButton } from "@/components/client";
import { button, ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { byId, load, sortBy, time } from "@/features/data";
import { fmtClock, fmtDate, fmtDateTime } from "@/lib/domain/dates";
import { rupees } from "@/lib/domain/money";

export const metadata: Metadata = { title: "Exams" };

export default async function Exams() {
  if(dataMode() === "fastapi")return <SharedExams/>;
  const [exams, registrations, seats, fees, courses, results] = await Promise.all([
    load("exams"), load("exam_registrations"), load("seat_allocations"), load("fee_items"), load("courses"), load("results"),
  ]);
  const course = byId(courses);
  const registered = new Set(registrations.map((r) => r.exam_id));
  // A supplementary exam is offered only for a course with no passing attempt.
  const eligible = sortBy(exams, (e) => e.date).filter((e) => {
    if (e.kind === "regular") return true;
    const attempts = results.filter((r) => r.course_code === course.get(e.course_id)?.code);
    return attempts.length > 0 && attempts.every((r) => r.grade_points === 0);
  });
  const now = new Date().getTime();

  const row = (e: (typeof exams)[number]) => {
    const fee = fees.find((f) => f.source_id === e.id);
    const seat = seats.find((s) => s.exam_id === e.id);
    const open = time(e.registration_closes_at) > now;
    return (
      <Row key={e.id} title={course.get(e.course_id)?.name}
        meta={<>{fmtDate(e.date)}, {fmtClock(e.start_time)} to {fmtClock(e.end_time)} · Fee {rupees(e.fee)}
          <span className="block">{seat ? `${seat.hall}, seat ${seat.seat}` : registered.has(e.id) ? "Seat not allotted yet" : `Register by ${fmtDateTime(e.registration_closes_at)}`}</span></>}
        status={registered.has(e.id)
          ? fee?.status === "paid" ? <Status tone="green">Registered · Fee paid</Status> : <Status tone="amber">Registered · Fee due</Status>
          : open ? <Status tone="neutral">Not registered</Status> : <Status tone="red">Registration closed</Status>}>
        {!registered.has(e.id) && open && <ActionButton action="registerExam" id={e.id}>Register</ActionButton>}
        {registered.has(e.id) && fee?.status === "due" && <Link href="/fees" className={button.text}>Pay fee</Link>}
      </Row>
    );
  };

  return (
    <>
      <PageHeader title="Exams" back={{ href: "/academics", label: "Academics" }} />
      {registrations.length > 0 && <p className="mb-6"><Link href="/academics/exams/hall-ticket" className={button.primary}>View hall ticket</Link></p>}
      <Section title="Semester exams"><ListOr items={eligible.filter((e) => e.kind === "regular")} empty="No exams scheduled" render={row} /></Section>
      <Section title="Supplementary exams"><ListOr items={eligible.filter((e) => e.kind === "supplementary")} empty="You have no courses to retake" render={row} /></Section>
      <Section title="Revaluation" action={{ href: "/academics/results", label: "Go to results" }}>
        <p className="text-muted">Request revaluation from your latest results.</p>
      </Section>
    </>
  );
}
