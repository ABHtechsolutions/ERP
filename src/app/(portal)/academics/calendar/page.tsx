import {dataMode} from "@/lib/data/mode";
import {UnavailableScreen} from "@/features/portal/unavailable";
import type { Metadata } from "next";
import { ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { load, sortBy } from "@/features/data";
import { dayKey, fmtDate } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Calendar" };
const kinds = { academic: "Academic", holiday: "Holiday", exam: "Exams" };

export default async function Calendar() {
  if(dataMode() === "fastapi")return <UnavailableScreen title="Academic calendar" reason="Academic dates and holidays are not exposed by the shared backend. The class timetable is connected under Academics \u2192 Timetable."/>;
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
