"""Page and export reports under the caller's active Staff role."""

import csv
from dataclasses import dataclass
from io import StringIO
from typing import Literal
from uuid import UUID

from fastapi import HTTPException, Response
from sqlalchemy import Connection, text

from app.modules.management_analytics import csv_label

Report = Literal["course-performance", "mentee-progress", "faculty-allocations"]
PAGE_SIZE = 25


@dataclass(frozen=True)
class ReportDefinition:
    title: str
    roles: tuple[str, ...]
    source: str
    order: str
    fields: tuple[tuple[str, str], ...]


REPORTS = {
    "course-performance": ReportDefinition(
        "Course performance", ("management", "professor", "assistant_professor", "hod", "academic_coordinator"),
        "portal.staff_course_performance(:offering)", "course,term,offering_id",
        (("course", "Course"), ("term", "Term"), ("enrolled", "Enrolled students"),
         ("attendance_percent", "Published attendance (%)"), ("assignments_due", "Assignments due across roster"),
         ("assignments_submitted", "Submitted work for due assignments"), ("quizzes_scored", "Scored student quizzes"),
         ("quiz_percent", "Mean best quiz score (%)")),
    ),
    "mentee-progress": ReportDefinition(
        "Mentee progress", ("mentor",), "portal.staff_mentor_report()", "program,semester,roll_number,student_id",
        (("student", "Student"), ("roll_number", "Roll number"), ("program", "Program"),
         ("semester", "Semester"), ("attendance_percent", "Published attendance (%)"),
         ("overdue_assignments", "Overdue assignments"), ("attendance_risk", "Attendance risk"),
         ("assignment_risk", "Assignment risk")),
    ),
    "faculty-allocations": ReportDefinition(
        "Faculty allocations", ("management",), "portal.staff_faculty_report()", "course,term,offering_id,faculty,role,user_id",
        (("course", "Course"), ("term", "Term"), ("faculty", "Faculty member"), ("role", "Role")),
    ),
}


def report_query(report: Report, offering: UUID | None, semester: int | None) -> tuple[str, dict]:
    parameters = {}
    source = REPORTS[report].source
    if offering is not None and report == "mentee-progress":
        raise HTTPException(422, "Offering is unavailable for this report")
    if semester is not None and report != "mentee-progress":
        raise HTTPException(422, "Semester is unavailable for this report")
    if report == "course-performance":
        parameters["offering"] = offering
    if report == "faculty-allocations" and offering is not None:
        source += " WHERE offering_id=:offering"
        parameters["offering"] = offering
    if semester is not None:
        source += " WHERE semester=:semester"
        parameters["semester"] = semester
    return f"SELECT * FROM {source}", parameters


def page(connection: Connection, report: Report, offering: UUID | None, semester: int | None, offset: int) -> dict:
    definition = REPORTS[report]
    query, params = report_query(report, offering, semester)
    result = connection.execute(text(f"""
        WITH report AS MATERIALIZED ({query}), report_page AS (
            SELECT * FROM report ORDER BY {definition.order} LIMIT :limit OFFSET :offset
        )
        SELECT (SELECT count(*) FROM report) AS total,
               coalesce(jsonb_agg(to_jsonb(report_page) ORDER BY {definition.order}), '[]'::jsonb) AS items
        FROM report_page
    """), {**params, "limit": PAGE_SIZE, "offset": offset}).mappings().one()
    fields = [key for key, _ in definition.fields]
    if report == "faculty-allocations":
        fields.append("offering_id")
    return {
        "title": definition.title,
        "fields": [{"key": key, "label": label} for key, label in definition.fields],
        "total": result["total"],
        "page_size": PAGE_SIZE,
        "items": [{key: row[key] for key in fields} for row in result["items"]],
    }


def export(connection: Connection, report: Report, offering: UUID | None, semester: int | None) -> Response:
    definition = REPORTS[report]
    query, params = report_query(report, offering, semester)
    rows = connection.execute(text(f"{query} ORDER BY {definition.order}"), params).mappings()
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([label for _, label in definition.fields])
    for row in rows:
        writer.writerow([csv_label(row[key]) if isinstance(row[key], str) else row[key]
                         for key, _ in definition.fields])
    connection.execute(text("SELECT portal.audit_staff_reporting(:report,:offering)"),
                       {"report": report, "offering": offering})
    return Response(output.getvalue(), media_type="text/csv", headers={
        "Cache-Control": "no-store",
        "Content-Disposition": f'attachment; filename="{report}.csv"',
        "X-Content-Type-Options": "nosniff",
    })
