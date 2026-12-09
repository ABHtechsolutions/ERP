import type { Metadata } from "next";
import { GlassBar } from "@/components/charts";
import { ListOr, PageHeader, Row, Section } from "@/components/ui";
import { currentCourses, load } from "@/features/data";
import { requireStudent } from "@/lib/auth";

export const metadata: Metadata = { title: "Courses" };

export default async function Courses() {
  const [{ student }, all, current, materials, progress] = await Promise.all([requireStudent(), load("courses"), currentCourses(), load("materials"), load("material_progress")]);
  const done = new Set(progress.map((p) => p.material_id));
  const row = (c: (typeof all)[number]) => {
    const items = materials.filter((m) => m.course_id === c.id);
    const count = items.filter((m) => done.has(m.id)).length;
    const percent = items.length ? Math.round((count / items.length) * 100) : 0;
    return (
      <Row key={c.id} href={`/academics/courses/${c.id}`} title={c.name} meta={`${c.code} · ${c.faculty} · ${c.credits ?? "Unrecorded"} credits`} figure={`${percent}% done`}>
        <GlassBar compact percent={percent} label={`${c.name}: ${count} of ${items.length} items done`} />
      </Row>
    );
  };
  const earlier = all.filter((c) => c.semester !== student.semester);
  return (
    <>
      <PageHeader title="Courses" subtitle={`Semester ${student.semester}`} back={{ href: "/academics", label: "Academics" }} />
      <ListOr items={current} empty="No courses this semester" render={row} />
      {earlier.length > 0 && <div className="mt-8"><Section title="Not yet passed"><ListOr items={earlier} empty="" render={row} /></Section></div>}
    </>
  );
}
