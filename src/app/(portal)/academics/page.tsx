import { dataMode } from "@/lib/data/mode";
import {studentApi,type PublishedResult,type AttendanceReport} from "@/lib/portal/student-api";
import type { Metadata } from "next";
import { Tiles } from "@/components/tiles";
import { PageHeader } from "@/components/ui";
import { currentCourses, dashboardLoad as load } from "@/features/data";
import { attendanceSummary, cgpa, classesOn } from "@/lib/domain/academics";
import { dayKey } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Academics" };

export default async function Academics() {
  const [courses, slots, changes, attendance, results] = await Promise.all([currentCourses(), load("class_slots"), load("class_changes"), load("attendance"), load("results")]);
  const classes = classesOn(dayKey(), slots, changes).filter((c) => !c.cancelled && courses.some((x) => x.id === c.course_id)).length;
  const report=dataMode() === "fastapi"?await studentApi<AttendanceReport>("/me/attendance"):null;
  const published=dataMode() === "fastapi"?await studentApi<PublishedResult[]>("/me/results"):null;
  const low = report?report.courses.filter(c=>c.below_minimum).length: courses.filter((c) => attendanceSummary(attendance.filter((a) => a.course_id === c.id)).low).length;
  const points = published?(published[0]?.cgpa??null):cgpa(results);

  return (
    <>
      <PageHeader title="Academics" />
      <Tiles items={[
        { href: "/academics/timetable", title: "Timetable", meta: "Rooms, changes and class links", chip: `${classes} ${classes === 1 ? "class" : "classes"} today` },
        { href: "/academics/courses", title: "Courses", meta: "Syllabus, notes and videos", chip: `${courses.length} this semester` },
        { href: "/academics/attendance", title: "Attendance", meta: "Record and corrections", chip: low ? `${low} below minimum` : "On track", alert: low > 0 },
        { href: "/academics/results", title: "Results", meta: "Marks, semesters and GPA", chip: points === null ? undefined : `CGPA ${points}` },
        { href: "/academics/notices", title: "Announcements", meta: "College and course notices" },
        { href: "/academics/calendar", title: "Calendar", meta: "Academic dates and holidays" },
        { href: "/academics/quizzes", title: "Quizzes", meta: "Tests, practice and scores" },
        { href: "/academics/exams", title: "Exams", meta: "Hall ticket, seating, revaluation" },
        { href: "/academics/registration", title: "Registration", meta: "Enrolment and electives" },
      ]} />
    </>
  );
}
