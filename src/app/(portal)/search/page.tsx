import { dataMode } from "@/lib/data/mode";
import type { Metadata } from "next";
import { button, Empty, List, PageHeader, Row } from "@/components/ui";
import { dashboardLoad as load } from "@/features/data";

export const metadata: Metadata = { title: "Search" };

export default async function Search({ searchParams }: { searchParams: Promise<{ q?: string }> }) {
  const q = ((await searchParams).q ?? "").trim().slice(0, 80);
  const [courses, assignments, notices, materials, books, events] = await Promise.all([
    load("courses"), load("assignments"), load("notices"), load("materials"), load("books"), load("events"),
  ]);
  const everything = [
    ...courses.map((x) => ({ title: x.name, kind: "Course", href: `/academics/courses/${x.id}`, text: `${x.code} ${x.faculty}` })),
    ...assignments.map((x) => ({ title: x.title, kind: "Assignment", href: `/assignments/${x.id}`, text: "" })),
    ...notices.map((x) => ({ title: x.title, kind: "Announcement", href: "/academics/notices", text: x.body })),
    ...materials.map((x) => ({ title: x.title, kind: "Study material", href: `/academics/courses/${x.course_id}`, text: "" })),
    ...books.map((x) => ({ title: x.title, kind: "Library book", href: "/more/library", text: `${x.author} ${x.isbn}` })),
    ...events.map((x) => ({ title: x.title, kind: "Event", href: "/more/campus", text: x.venue })),
    ...[["Timetable", "/academics/timetable"], ["Attendance", "/academics/attendance"], ["Results", "/academics/results"], ["Exams and hall ticket", "/academics/exams"], ["Fees", "/fees"], ["Certificates and leave", "/more/requests"], ["Help", "/more/help"]]
      .map(([title, href]) => ({ title, kind: "Page", href, text: "" })),
  ];
  const needle = q.toLowerCase();
  const found = needle ? everything.filter((x) => `${x.title} ${x.kind} ${x.text}`.toLowerCase().includes(needle)).slice(0, 40) : [];

  return (
    <>
      {dataMode() === "fastapi" && <p className="mb-4 text-muted">Search covers connected course, assignment, notice, lesson and library records. Campus events are not connected.</p>}
      <PageHeader title="Search" back={{ href: "/", label: "Home" }} />
      <form role="search" action="/search" className="mb-6 flex max-w-md gap-2">
        <label htmlFor="q" className="sr-only">Search the portal</label>
        <input id="q" name="q" type="search" defaultValue={q} placeholder="Course, assignment, book…" className="h-12 min-w-0 flex-1 rounded-full border border-edge bg-field px-5" />
        <button type="submit" className={button.primary}>Search</button>
      </form>
      {q && (found.length
        ? <List>{found.map((x, i) => <Row key={i} href={x.href} title={x.title} meta={x.kind} />)}</List>
        : <Empty title={`No results for “${q}”`}>Try a shorter word.</Empty>)}
    </>
  );
}
