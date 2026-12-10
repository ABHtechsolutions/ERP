import {dataMode} from "@/lib/data/mode";
import {SharedTimetable} from "@/features/portal/timetable";
import type { Metadata } from "next";
import { Empty, List, PageHeader, Row, Section, Status, Tabs, button } from "@/components/ui";
import { currentCourses, load } from "@/features/data";
import { classesOn, type ClassOnDay } from "@/lib/domain/academics";
import { addDays, dayKey, fmtClock, fmtLongDate, weekdayOf } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Timetable" };

export default async function Timetable({ searchParams }: { searchParams: Promise<{ view?: string;month?:string }> }) {
  const params=await searchParams,selected=params.view;
  if(dataMode()==="fastapi")return <SharedTimetable view={selected} month={params.month}/>;
  const view = selected === "week" ? "week" : "day";
  const [slots, changes, courses] = await Promise.all([load("class_slots"), load("class_changes"), currentCourses()]);
  const course = new Map(courses.map((c) => [c.id, c]));
  const today = dayKey();
  // Week view shows the next seven days, so upcoming changes are always visible.
  const days = Array.from({ length: view === "week" ? 7 : 1 }, (_, i) => addDays(today, i)).filter((d) => view === "day" || weekdayOf(d) !== 0);

  const row = (c: ClassOnDay) => (
    <Row key={`${c.date}-${c.id}`} title={<span className={c.cancelled ? "line-through" : ""}>{course.get(c.course_id)?.name}</span>}
      meta={<>{fmtClock(c.start)} to {fmtClock(c.end)} · Room {c.where} · {course.get(c.course_id)?.faculty}{c.note && <span className="block">{c.note}</span>}</>}
      status={c.cancelled ? <Status tone="red">Cancelled</Status> : c.changed ? <Status tone="amber">Changed</Status> : undefined}>
      {c.join_url && !c.cancelled && <a href={c.join_url} target="_blank" rel="noreferrer" className={button.text}>Class link (sample)</a>}
    </Row>
  );

  return (
    <>
      <PageHeader title="Timetable" back={{ href: "/academics", label: "Academics" }} />
      <Tabs label="Timetable view" current={view} items={[{ key: "day", href: "/academics/timetable", label: "Today" }, { key: "week", href: "/academics/timetable?view=week", label: "Next 7 days" }]} />
      {days.map((date) => {
        const classes = classesOn(date, slots, changes).filter((c) => course.has(c.course_id));
        return (
          <Section key={date} title={fmtLongDate(date)}>
            {classes.length ? <List>{classes.map(row)}</List> : <Empty title="No classes" />}
          </Section>
        );
      })}
    </>
  );
}
