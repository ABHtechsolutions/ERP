import {dataMode} from "@/lib/data/mode";
import {SharedExams} from "@/features/portal/screens";
import type { Metadata } from "next";
import { PrintButton } from "@/components/client";
import { Details, Empty, List, Notice, PageHeader, Row } from "@/components/ui";
import { byId, load, sortBy } from "@/features/data";
import { requireStudent } from "@/lib/auth";
import { fmtClock, fmtDate } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Hall ticket" };

export default async function HallTicket() {
  if(dataMode() === "fastapi")return <SharedExams/>;
  const [{ student }, exams, registrations, seats, fees, courses] = await Promise.all([
    requireStudent(), load("exams"), load("exam_registrations"), load("seat_allocations"), load("fee_items"), load("courses"),
  ]);
  const course = byId(courses);
  const paid = new Set(fees.filter((f) => f.status === "paid").map((f) => f.source_id));
  const registered = sortBy(exams.filter((e) => registrations.some((r) => r.exam_id === e.id)), (e) => e.date);
  const listed = registered.filter((e) => paid.has(e.id));
  const unpaid = registered.length - listed.length;

  return (
    <>
      <PageHeader title="Hall ticket" back={{ href: "/academics/exams", label: "Exams" }} actions={listed.length > 0 && <PrintButton />} />
      {unpaid > 0 && <Notice tone="amber" title={`${unpaid} exam${unpaid > 1 ? "s" : ""} left off`}><p>Pay the exam fee to add it to the hall ticket.</p></Notice>}
      {listed.length === 0 ? <Empty title="No hall ticket yet">Register for an exam and pay its fee.</Empty> : (
        <section aria-label="Hall ticket" className="max-w-xl rounded-md border border-edge p-6">
          <p className="mb-4 text-lg font-semibold">Sample College · Hall ticket (sample)</p>
          <Details items={[["Name", student.name], ["College ID", student.college_id], ["Program", student.program], ["Semester", String(student.semester)]]} />
          <div className="mt-4">
            <List>
              {listed.map((e) => {
                const seat = seats.find((s) => s.exam_id === e.id);
                return <Row key={e.id} title={`${course.get(e.course_id)?.code} ${course.get(e.course_id)?.name}`}
                  meta={`${fmtDate(e.date)}, ${fmtClock(e.start_time)} · ${seat ? `${seat.hall}, seat ${seat.seat}` : "Seat not allotted yet"}`} />;
              })}
            </List>
          </div>
          <p className="mt-4 text-sm text-muted">Carry your college ID card. Sample document, not valid for an examination.</p>
        </section>
      )}
    </>
  );
}
