import {dataMode} from "@/lib/data/mode";
import {UnavailableScreen} from "@/features/portal/unavailable";
import type { Metadata } from "next";
import { ActionForm } from "@/components/client";
import { Disclosure, ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { currentCourses, load, sortBy, time } from "@/features/data";
import { requireStudent } from "@/lib/auth";
import type { Status as State } from "@/lib/schema";
import { fmtDateTime } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Registration" };
const tone = (s: State) => (s === "approved" ? "green" : s === "rejected" ? "red" : "amber");

export default async function Registration() {
  if(dataMode() === "fastapi")return <UnavailableScreen title="Registration" reason="Elective selection and Student course-change requests need matching shared-backend workflows."/>;
  const [{ student }, courses, electives, requests] = await Promise.all([requireStudent(), currentCourses(), load("electives"), load("enrolment_requests")]);
  const next = student.semester + 1;
  const enrolled = requests.some((r) => r.kind === "semester" && r.subject === `Semester ${next} enrolment`);
  const hasElective = requests.some((r) => r.kind === "elective" && r.status !== "rejected");
  const now = new Date().getTime();
  const open = electives.filter((e) => time(e.closes_at) > now);

  return (
    <>
      <PageHeader title="Registration" back={{ href: "/academics", label: "Academics" }} />
      <Section title={`Semester ${next} enrolment`}>
        {enrolled ? <p><Status tone="green">Request sent</Status></p> : <ActionForm form="semesterEnrolment" />}
      </Section>
      <Section title="Electives">
        <ListOr items={electives} empty="No electives offered" render={(e) => (
          <Row key={e.id} title={e.name} meta={`${e.code} · ${e.credits} credits · ${e.faculty} · ${e.seats} seats · Closes ${fmtDateTime(e.closes_at)}`} />
        )} />
        {!hasElective && open.length > 0 && (
          <Disclosure label="Choose an elective">
            <ActionForm form="elective" secondary options={{ electiveId: open.map((e) => ({ value: e.id, label: e.name })) }} />
          </Disclosure>
        )}
      </Section>
      <Section title="This semester's courses">
        <ListOr items={courses} empty="No courses" render={(c) => <Row key={c.id} title={c.name} meta={`${c.code} · ${c.credits} credits`} />} />
        <Disclosure label="Add or drop a course"><ActionForm form="courseChange" secondary /></Disclosure>
      </Section>
      <Section title="Your requests">
        <ListOr items={sortBy(requests, (r) => -time(r.created_at))} empty="No requests yet" render={(r) => (
          <Row key={r.id} title={r.kind === "add" ? `Add ${r.subject}` : r.kind === "drop" ? `Drop ${r.subject}` : r.subject} meta={r.reason}
            status={<Status tone={tone(r.status)}>{r.status === "pending" ? "Waiting for approval" : r.status === "approved" ? "Approved" : "Rejected"}</Status>} />
        )} />
      </Section>
    </>
  );
}
