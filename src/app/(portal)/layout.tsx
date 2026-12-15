import { BottomBar } from "@/components/nav";
import { cookies } from "next/headers";
import { Sidebar, TopBar } from "@/components/shell";
import { assignmentsWithState, byId, currentCourses, load } from "@/features/data";
import { requireStudent } from "@/lib/auth";
import { nextClass } from "@/lib/domain/academics";

export default async function PortalLayout({ children }: { children: React.ReactNode }) {
  const { student, institution, db } = await requireStudent();
  // Avoid a navigation-request burst racing the home page on a bounded DB pool.
  await db.prefetchDashboard?.();
  // The open sidebar is the default; the slim icon rail is a choice, kept in a cookie.
  const jar = await cookies();
  const collapsed = jar.get("sidebar")?.value === "collapsed";
  const theme = jar.get("theme")?.value === "light" ? "light" : "dark";
  const [notifications, assignments, fees, courses, slots, changes] = await Promise.all([
    load("notifications"), assignmentsWithState(), load("fee_items"), currentCourses(), load("class_slots"), load("class_changes"),
  ]);
  const names = student.name.split(/\s+/);
  const course = byId(courses);
  const pending = assignments.filter((a) => a.state === "pending").length;
  const unread = notifications.filter((n) => !n.read_at).length;
  const counts = { "/assignments": pending, "/fees": fees.filter((f) => f.status === "due").length, "/notifications": unread };
  const upcoming = nextClass(slots.filter((s) => course.has(s.course_id)), changes);
  return (
    <div className="stage min-h-dvh pb-24 lg:pb-0 print:p-0">
      <a href="#content" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-30 focus:rounded-md focus:bg-card focus:p-3">Skip to content</a>
      <div className="frame mx-auto flex min-h-dvh w-full max-w-[120rem] gap-6 p-3 sm:p-5 lg:p-6 print:p-0">
        <Sidebar institution={institution} counts={counts} collapsed={collapsed} name={student.name} email={student.email} initials={names.map((part) => part[0]).slice(0, 2).join("")} />
        <div className="min-w-0 flex-1">
          <TopBar institution={institution} theme={theme} initials={names.map((part) => part[0]).slice(0, 2).join("")} unread={unread}
            now={new Date().getTime()} next={upcoming ? { at: Date.parse(`${upcoming.date}T${upcoming.start}:00+05:30`), name: course.get(upcoming.course_id)!.name } : null} />
          <main id="content">{children}</main>
        </div>
      </div>
      <BottomBar />
    </div>
  );
}
