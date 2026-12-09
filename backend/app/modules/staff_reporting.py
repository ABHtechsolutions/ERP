"""Page and export reports under the caller's active Staff role."""

import csv
from dataclasses import dataclass
from io import StringIO
from typing import Annotated, Literal

from fastapi import HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app.modules.management_analytics import csv_label

Report = Literal["course-performance", "mentee-progress", "faculty-allocations", "student-batches",
                 "batch-students", "student-academics", "course-students", "mentor-alerts", "mentee-course-history"]
PAGE_SIZE = 25
COURSE_ROLES = ("management", "professor", "assistant_professor", "hod", "academic_coordinator")
STUDENT_COURSE_FIELDS = (
    ("student", "Student"), ("roll_number", "Roll number"), ("course", "Course"), ("term", "Term"),
    ("attendance_percent", "Published attendance (%)"), ("assignments_due", "Assignments due"),
    ("assignments_submitted", "Submitted work for due assignments"), ("quizzes_scored", "Scored quizzes"),
    ("quiz_percent", "Mean best quiz score (%)"), ("low_quizzes", "Quizzes below threshold"),
    ("marks_percent", "Latest published marks (%)"),
)
MENTOR_FIELDS = (
    ("student", "Student"), ("roll_number", "Roll number"), ("program", "Program"),
    ("semester", "Semester"), ("attendance_percent", "Published attendance (%)"),
    ("overdue_assignments", "Overdue assignments"), ("attendance_risk", "Attendance risk"),
    ("assignment_risk", "Assignment risk"), ("overdue_fee", "Overdue fees"),
    ("low_quizzes", "Quizzes below threshold"), ("low_marks", "Published course marks below threshold"),
)


class AcademicAlertPolicy(BaseModel):
    quiz_percent: Annotated[int, Field(strict=True, ge=0, le=100)]
    marks_percent: Annotated[int, Field(strict=True, ge=0, le=100)]


@dataclass(frozen=True)
class ReportDefinition:
    title: str
    roles: tuple[str, ...]
    source: str
    order: str
    fields: tuple[tuple[str, str], ...]


REPORTS = {
    "course-performance": ReportDefinition(
        "Course performance", COURSE_ROLES,
        "portal.staff_course_performance(:offering)", "course,term,offering_id",
        (("course", "Course"), ("term", "Term"), ("enrolled", "Enrolled students"),
         ("attendance_percent", "Published attendance (%)"), ("assignments_due", "Assignments due across roster"),
         ("assignments_submitted", "Submitted work for due assignments"), ("quizzes_scored", "Scored student quizzes"),
         ("quiz_percent", "Mean best quiz score (%)")),
    ),
    "mentee-progress": ReportDefinition(
        "Mentee progress", ("mentor",), "portal.staff_mentor_indicators(NULL)",
        "program,semester,roll_number,student_id", MENTOR_FIELDS,
    ),
    "mentor-alerts": ReportDefinition(
        "Mentee fee and academic alerts", ("mentor",), "portal.staff_mentor_indicators(NULL)",
        "program,semester,roll_number,student_id", MENTOR_FIELDS,
    ),
    "student-batches": ReportDefinition(
        "Student batches by program and semester", ("management",), "portal.management_student_batches()",
        "program,semester,program_id", (("program", "Program"), ("semester", "Semester"), ("students", "Students")),
    ),
    "batch-students": ReportDefinition(
        "Students in batch", ("management",), "portal.management_batch_students(:program,:semester)",
        "roll_number,student_id", (("student", "Student"), ("roll_number", "Roll number"),
                                  ("program_name", "Program"), ("semester", "Semester")),
    ),
    "student-academics": ReportDefinition(
        "Student course history", ("management",), "portal.staff_student_courses(NULL,:student)",
        "course,term,offering_id", STUDENT_COURSE_FIELDS,
    ),
    "mentee-course-history": ReportDefinition(
        "Mentee course history", ("mentor",), "portal.staff_student_courses(NULL,:student)",
        "course,term,offering_id", STUDENT_COURSE_FIELDS,
    ),
    "course-students": ReportDefinition(
        "Student performance in offering", COURSE_ROLES, "portal.staff_student_courses(:offering,NULL)",
        "roll_number,student_id", STUDENT_COURSE_FIELDS,
    ),
    "faculty-allocations": ReportDefinition(
        "Faculty allocations", ("management",), "portal.staff_faculty_report()", "course,term,offering_id,faculty,role,user_id",
        (("course", "Course"), ("term", "Term"), ("faculty", "Faculty member"), ("role", "Role")),
    ),
}


def report_query(report: Report, filters: dict) -> tuple[str, dict]:
    required = {
        "batch-students": {"program", "semester"},
        "student-academics": {"student"}, "mentee-course-history": {"student"},
        "course-students": {"offering"},
    }.get(report, set())
    optional = {
        "course-performance": {"offering"}, "faculty-allocations": {"offering"},
        "mentee-progress": {"semester"}, "mentor-alerts": {"semester"},
    }.get(report, set())
    if not required <= filters.keys() <= required | optional:
        raise HTTPException(422, "The filters do not match this report")
    parameters = dict(filters)
    if report == "course-performance":
        parameters.setdefault("offering", None)
    conditions = []
    if report == "faculty-allocations" and "offering" in filters:
        conditions.append("offering_id=:offering")
    if report in ("mentee-progress", "mentor-alerts") and "semester" in filters:
        conditions.append("semester=:semester")
    if report == "mentor-alerts":
        conditions.append("(overdue_fee OR low_quizzes>0 OR low_marks>0)")
    source = REPORTS[report].source
    predicate = " WHERE " + " AND ".join(conditions) if conditions else ""
    return f"SELECT * FROM {source}{predicate}", parameters


def page(connection: Connection, report: Report, filters: dict, offset: int) -> dict:
    definition = REPORTS[report]
    query, params = report_query(report, filters)
    result = connection.execute(text(f"""
        WITH report AS MATERIALIZED ({query}), report_page AS (
            SELECT * FROM report ORDER BY {definition.order} LIMIT :limit OFFSET :offset
        )
        SELECT (SELECT count(*) FROM report) AS total,
               coalesce(jsonb_agg(to_jsonb(report_page) ORDER BY {definition.order}), '[]'::jsonb) AS items
        FROM report_page
    """), {**params, "limit": PAGE_SIZE, "offset": offset}).mappings().one()
    fields = [key for key, _ in definition.fields]
    fields.extend({
        "course-performance": ("offering_id",), "faculty-allocations": ("offering_id",),
        "student-batches": ("program_id",), "batch-students": ("student_id",),
        "mentor-alerts": ("student_id",), "mentee-progress": ("student_id",), "course-students": ("student_id",),
    }.get(report, ()))
    return {
        "title": definition.title,
        "fields": [{"key": key, "label": label} for key, label in definition.fields],
        "total": result["total"],
        "page_size": PAGE_SIZE,
        "items": [{key: row[key] for key in fields} for row in result["items"]],
    }


def export(connection: Connection, report: Report, filters: dict) -> Response:
    definition = REPORTS[report]
    query, params = report_query(report, filters)
    rows = connection.execute(text(f"{query} ORDER BY {definition.order}"), params).mappings()
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([label for _, label in definition.fields])
    for row in rows:
        writer.writerow([csv_label(row[key]) if isinstance(row[key], str) else row[key]
                         for key, _ in definition.fields])
    target = filters.get("offering") or filters.get("student") or filters.get("program")
    if report in ("course-performance", "mentee-progress", "faculty-allocations"):
        connection.execute(text("SELECT portal.audit_staff_reporting(:report,:target)"),
                           {"report": report, "target": target})
    else:
        connection.execute(text("SELECT portal.audit_student_reporting(:report,:target)"),
                           {"report": report, "target": target})
    return Response(output.getvalue(), media_type="text/csv", headers={
        "Cache-Control": "no-store",
        "Content-Disposition": f'attachment; filename="{report}.csv"',
        "X-Content-Type-Options": "nosniff",
    })
