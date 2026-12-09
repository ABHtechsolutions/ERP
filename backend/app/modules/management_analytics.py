"""Management reports and spreadsheet-safe aggregate exports."""

import csv
from io import BytesIO, StringIO
from typing import Literal

from fastapi import HTTPException, Response
from sqlalchemy import Connection, text
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

from app.core.pdf import text_pdf

ExportFormat = Literal["csv", "pdf", "xlsx"]
Topic = Literal["students", "teaching", "staffing", "admissions", "fees", "results", "risk", "activity", "faculty_workload"]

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
    "faculty_workload": ("Faculty workload", "Faculty member", None, (
        ("courses", "Allocated offerings"), ("upcoming_classes", "Upcoming classes"),
        ("attendance_due", "Attendance rosters due"),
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


def report_source(topic: Topic) -> str:
    if topic == "faculty_workload":
        return "portal.management_faculty_workload()"
    return "portal.management_analytics(:topic,:group)"


def page(connection: Connection, topic: Topic, group: str | None, limit: int, offset: int) -> dict:
    parameters_for_query = parameters(topic, group)
    title, grouping, drilldown, fields = REPORTS[topic]
    data = connection.execute(text(f"""
        WITH report AS MATERIALIZED (
            SELECT * FROM {report_source(topic)}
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


def export(connection: Connection, topic: Topic, group: str | None, format: ExportFormat = "csv") -> Response:
    params = parameters(topic, group)
    title, grouping, drilldown, fields = REPORTS[topic]
    rows = connection.execute(text(f"""
        SELECT label,metrics FROM {report_source(topic)} ORDER BY label,group_key
    """), params).mappings()
    headings = [grouping if group is None else drilldown, *(label for _, label in fields)]
    records = ([row["label"], *(row["metrics"].get(key) for key, _ in fields)] for row in rows)
    if format == "pdf":
        content = text_pdf([title, "", *(
            line for record in records for line in (
                str(record[0]), *(f"{label} - {value}" for label, value in zip(headings[1:], record[1:])), ""
            )
        )])
        media_type = "application/pdf"
    elif format == "xlsx":
        workbook = Workbook(write_only=True)
        sheet = workbook.create_sheet("Report")
        sheet.append(headings)
        for record in records:
            cells = []
            for value in record:
                cell = WriteOnlyCell(sheet, value=value)
                if isinstance(value, str):
                    cell.data_type = "s"
                cells.append(cell)
            sheet.append(cells)
        output = BytesIO()
        workbook.save(output)
        content = output.getvalue()
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        output = StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(headings)
        for label, *values in records:
            writer.writerow([csv_label(label), *values])
        content = output.getvalue()
        media_type = "text/csv"
    return Response(content, media_type=media_type, headers={
        "Cache-Control": "no-store",
        "Content-Disposition": f'attachment; filename="management-{topic}.{format}"',
        "X-Content-Type-Options": "nosniff",
    })
