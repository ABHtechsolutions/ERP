"""Management reports and spreadsheet-safe aggregate exports."""

import csv
from io import StringIO
from typing import Literal

from fastapi import HTTPException, Response
from sqlalchemy import Connection, text

Topic = Literal["students", "teaching", "staffing", "admissions", "fees", "results", "risk", "activity"]

REPORTS = {
    "students": ("Students by program", "Program", "Semester", (
        ("students", "Student records"),
    )),
    "teaching": ("Teaching by department", "Department", "Course", (
        ("published_offerings", "Published offerings"), ("unpublished_offerings", "Unpublished offerings"),
        ("enrollments", "Published offering enrollments"), ("attendance_due", "Attendance rosters due"),
    )),
    "staffing": ("Active staffing by role", "Role", None, (
        ("active_staff", "Active staff"), ("course_allocations", "Course allocations"),
        ("mentee_allocations", "Mentee allocations"),
    )),
    "admissions": ("Admissions pipeline", "Current stage", "Program", (
        ("applications", "Applications"),
    )),
    "fees": ("Fee position and aging", "Payment status", "Program", (
        ("invoices", "Invoices"), ("face_paise", "Invoice value (paise)"),
        ("credits_paise", "Credits (paise)"), ("refunds_paise", "Refunds (paise)"),
        ("net_paid_paise", "Net paid (paise)"), ("outstanding_paise", "Outstanding (paise)"),
    )),
    "results": ("Published results by term", "Academic term", "Program", (
        ("published_results", "Latest published results"), ("results_with_sgpa", "Results with SGPA"),
        ("mean_percent_of_gpa_scale", "Mean SGPA as % of its scale"),
    )),
    "risk": ("Open mentor risks by program", "Program", None, (
        ("students_at_risk", "Students with open risks"), ("attendance_risk", "Attendance risk"),
        ("assignments_risk", "Overdue assignment risk"),
    )),
    "activity": ("Monthly activity", "Month (UTC)", None, (
        ("applications_created", "Applications created"), ("student_records_created", "Student records created"),
        ("gross_settlements_paise", "Gross fees settled (paise)"),
    )),
}


def parameters(topic: Topic, group: str | None) -> dict:
    if group is not None and REPORTS[topic][2] is None:
        raise HTTPException(422, "This report has no second-level breakdown")
    return {"topic": topic, "group": group}


def page(connection: Connection, topic: Topic, group: str | None, limit: int, offset: int) -> dict:
    parameters_for_query = parameters(topic, group)
    title, grouping, drilldown, fields = REPORTS[topic]
    data = connection.execute(text("""
        WITH report AS MATERIALIZED (
            SELECT * FROM portal.management_analytics(:topic,:group)
        ), page AS (
            SELECT * FROM report ORDER BY label,group_key LIMIT :limit OFFSET :offset
        )
        SELECT (SELECT count(*) FROM report) AS total,
               coalesce((SELECT jsonb_agg(to_jsonb(p) ORDER BY p.label,p.group_key) FROM page p),'[]'::jsonb) AS items
    """), {**parameters_for_query, "limit": limit, "offset": offset}).mappings().one()
    return {
        "title": title,
        "grouping": grouping if group is None else drilldown,
        "drilldown": drilldown if group is None else None,
        "fields": [{"key": key, "label": label} for key, label in fields],
        **data,
    }


def csv_label(value: str) -> str:
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def export(connection: Connection, topic: Topic, group: str | None) -> Response:
    params = parameters(topic, group)
    _, grouping, drilldown, fields = REPORTS[topic]
    rows = connection.execute(text("""
        SELECT label,metrics FROM portal.management_analytics(:topic,:group) ORDER BY label,group_key
    """), params).mappings()
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([grouping if group is None else drilldown, *(label for _, label in fields)])
    for row in rows:
        writer.writerow([csv_label(row["label"]), *(row["metrics"].get(key) for key, _ in fields)])
    return Response(output.getvalue(), media_type="text/csv", headers={
        "Cache-Control": "no-store",
        "Content-Disposition": f'attachment; filename="management-{topic}.csv"',
        "X-Content-Type-Options": "nosniff",
    })
