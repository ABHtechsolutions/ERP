import { dataMode } from "@/lib/data/mode";
import { SharedCourse } from "@/features/portal/screens";
import { Download, ExternalLink } from "lucide-react";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { GlassBar } from "@/components/charts";
import { ActionButton } from "@/components/client";
import { button, List, PageHeader, Row, Section, Status } from "@/components/ui";
import { load, sortBy } from "@/features/data";

export const metadata: Metadata = { title: "Course" };
const kinds = { note: "Notes", video: "Video", recording: "Recorded lecture" };

export default async function Course({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if(dataMode() === "fastapi")return <SharedCourse id={id}/>;
  const [courses, units, materials, progress] = await Promise.all([load("courses"), load("course_units"), load("materials"), load("material_progress")]);
  const course = courses.find((c) => c.id === id);
  if (!course) notFound();
  const done = new Set(progress.map((p) => p.material_id));
  const mine = materials.filter((m) => m.course_id === id);
  const count = mine.filter((m) => done.has(m.id)).length;

  return (
    <>
      <PageHeader title={course.name} subtitle={`${course.code} · ${course.faculty} · ${course.credits ?? "Unrecorded"} credits`} back={{ href: "/academics/courses", label: "Courses" }} />
      <div className="mb-6 max-w-md"><p className="mb-1">{count} of {mine.length} items done</p>
        <GlassBar percent={mine.length ? (count / mine.length) * 100 : 0} label={`Course progress: ${count} of ${mine.length} items done`} />
      </div>
      {sortBy(units.filter((u) => u.course_id === id), (u) => u.position).map((unit) => (
        <Section key={unit.id} title={`Unit ${unit.position}: ${unit.title}`}>
          <p className="mb-2 text-muted">{unit.summary}</p>
          <List>
            {mine.filter((m) => m.unit_id === unit.id).map((m) => (
              <Row key={m.id} title={m.title} meta={`${kinds[m.kind]}${m.minutes ? ` · ${m.minutes} min` : ""}`} status={done.has(m.id) ? <Status tone="green">Done</Status> : undefined}>
                <div className="flex flex-wrap items-center gap-4">
                  {m.body && <a href={`/api/files/material/${m.id}`} className={button.text}><Download size={20} strokeWidth={1.5} aria-hidden /> Download</a>}
                  {m.url && <a href={m.url} target="_blank" rel="noreferrer" className={button.text}><ExternalLink size={20} strokeWidth={1.5} aria-hidden /> Watch (sample link)</a>}
                  <ActionButton action="toggleMaterial" id={m.id} variant="text">{done.has(m.id) ? "Mark as not done" : "Mark as done"}</ActionButton>
                </div>
              </Row>
            ))}
          </List>
        </Section>
      ))}
    </>
  );
}
