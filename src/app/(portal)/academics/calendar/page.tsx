import {dataMode} from "@/lib/data/mode";
import {SharedAcademicCalendar} from "@/features/portal/academic-calendar";
import type { Metadata } from "next";
import { ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { load, sortBy } from "@/features/data";
import { dayKey, fmtDate } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Calendar" };
const kinds = { academic: "Academic", holiday: "Holiday", exam: "Exams" };

export default async function Calendar({searchParams}:{searchParams:Promise<{year?:string;event?:string}>}) {
  if(dataMode() === "fastapi")return <SharedAcademicCalendar {...await searchParams}/>;
  const events = sortBy(await load("calendar_events"), (e) => e.date);
  const today = dayKey();
  const row = (e: (typeof events)[number]) => (
    <Row key={e.id} title={e.title} meta={e.end_date ? `${fmtDate(e.date)} to ${fmtDate(e.end_date)}` : fmtDate(e.date)}
      status={<Status tone={e.kind === "holiday" ? "green" : "neutral"}>{kinds[e.kind]}</Status>} />
  );
  const upcoming = events.filter((e) => (e.end_date ?? e.date) >= today);
  return (
    <>
      <PageHeader title="Calendar" subtitle="Sample dates" back={{ href: "/academics", label: "Academics" }} />
      <Section title="Upcoming"><ListOr items={upcoming} empty="Nothing scheduled" render={row} /></Section>
      <Section title="Holidays"><ListOr items={upcoming.filter((e) => e.kind === "holiday")} empty="No upcoming holidays" render={row} /></Section>
    </>
  );
}
