import csv
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import StringIO
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import Connection, text


class ClassSession(BaseModel):
    id: UUID
    offering_id: UUID
    course_code: str
    course_title: str
    title: str
    starts_at: datetime
    ends_at: datetime
    original_starts_at: datetime | None
    instructor_name: str | None
    classroom: str | None
    live_url: str | None
    status: Literal["scheduled", "rescheduled", "cancelled"]


class Timetable(BaseModel):
    timezone: str
    sessions: list[ClassSession]


class AttendanceTotals(BaseModel):
    present: int
    absent: int
    late: int
    excused: int
    counted_sessions: int
    percentage: float | None
    below_minimum: bool | None


class CourseAttendance(AttendanceTotals):
    offering_id: UUID
    course_code: str
    course_title: str


class AttendanceSummary(BaseModel):
    minimum_percentage: float | None
    overall: AttendanceTotals
    courses: list[CourseAttendance]


class AttendanceEntry(BaseModel):
    session_id: UUID
    offering_id: UUID
    course_code: str
    course_title: str
    starts_at: datetime
    class_date: date
    status: Literal["present", "absent", "late", "excused"]
    remarks: str | None


SESSION_FIELDS = """
    SELECT s.id, s.offering_id, c.code AS course_code, c.title AS course_title,
           s.title, s.starts_at, s.ends_at, s.original_starts_at, s.instructor_name,
           s.classroom, s.live_url, s.status
    FROM portal.class_sessions s
    JOIN portal.course_offerings o ON (o.institution_id, o.id) = (s.institution_id, s.offering_id)
    JOIN portal.courses c ON (c.institution_id, c.id) = (o.institution_id, o.course_id)
"""


def date_window(start: date, end: date) -> None:
    if not 1900 <= start.year <= 9998 or not 1900 <= end.year <= 9998 or not 0 <= (end - start).days < 31:
        raise HTTPException(422, "Use an inclusive date range of up to 31 days between 1900 and 9998.")


def institution_zone(connection: Connection) -> ZoneInfo:
    timezone = connection.execute(text("SELECT timezone FROM portal.academic_settings")).scalar_one_or_none() or "UTC"
    try:
        return ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(503, "Institution timetable timezone is unavailable.") from None


def timetable(connection: Connection, start: date, end: date, *, zone: ZoneInfo | None = None) -> Timetable:
    zone = zone or institution_zone(connection)
    rows = connection.execute(text(SESSION_FIELDS + """
        WHERE (s.starts_at < :end AND s.ends_at > :start)
           OR (s.original_starts_at >= :start AND s.original_starts_at < :end)
        ORDER BY s.starts_at, s.id
    """), {
        "start": datetime.combine(start, time.min, zone),
        "end": datetime.combine(end + timedelta(days=1), time.min, zone),
    }).mappings()
    return Timetable(timezone=zone.key, sessions=[ClassSession(**row) for row in rows])


def today_timetable(connection: Connection) -> Timetable:
    zone = institution_zone(connection)
    today = datetime.now(zone).date()
    return timetable(connection, today, today, zone=zone)


def timetable_csv(schedule: Timetable) -> str:
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("Course code", "Class", "Start", "End", "Original start", "Instructor", "Room", "Status"))
    zone = ZoneInfo(schedule.timezone)
    for session in schedule.sessions:
        cells = (
            session.course_code, session.title, session.starts_at.astimezone(zone).isoformat(),
            session.ends_at.astimezone(zone).isoformat(),
            session.original_starts_at.astimezone(zone).isoformat() if session.original_starts_at else "",
            session.instructor_name or "", session.classroom or "", session.status,
        )
        writer.writerow(["'" + cell if cell.lstrip().startswith(("=", "+", "-", "@")) else cell for cell in cells])
    return output.getvalue()


def calendar_text(value: str) -> str:
    cleaned = value.replace("\r\n", "\n").replace("\r", "\n")
    return cleaned.replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


def fold_calendar_line(line: str) -> str:
    parts = []
    length = 0
    for character in line:
        size = len(character.encode("utf-8"))
        if length + size > 75:
            parts.append("\r\n ")
            length = 1
        parts.append(character)
        length += size
    return "".join(parts)


def timetable_icalendar(schedule: Timetable) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//ABH Tech Solutions//Student Timetable//EN"]
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    for session in schedule.sessions:
        starts = session.starts_at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
        ends = session.ends_at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
        status = "CANCELLED" if session.status == "cancelled" else "CONFIRMED"
        lines.extend((
            "BEGIN:VEVENT", f"UID:{session.id}", f"DTSTAMP:{stamp}", f"DTSTART:{starts}", f"DTEND:{ends}",
            "SUMMARY:" + calendar_text(f"{session.course_code} · {session.title}"), f"STATUS:{status}",
        ))
        if session.classroom:
            lines.append("LOCATION:" + calendar_text(session.classroom))
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(map(fold_calendar_line, lines)) + "\r\n"


def class_detail(connection: Connection, session_id: UUID) -> ClassSession:
    row = connection.execute(text(SESSION_FIELDS + " WHERE s.id = :id"), {"id": session_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Class session not found")
    return ClassSession(**row)


def attendance_totals(counts: dict, credits: Decimal, minimum: Decimal | None) -> AttendanceTotals:
    total = counts["counted_sessions"]
    raw = credits * 100 / total if total else None
    percentage = raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if raw is not None else None
    return AttendanceTotals(
        **counts,
        percentage=float(percentage) if percentage is not None else None,
        below_minimum=raw < minimum if raw is not None and minimum is not None else None,
    )


def attendance(connection: Connection) -> AttendanceSummary:
    minimum = connection.execute(text("SELECT minimum_attendance FROM portal.academic_settings")).scalar_one_or_none()
    rows = connection.execute(text("""
        SELECT o.id AS offering_id, c.code AS course_code, c.title AS course_title,
               count(m.status) FILTER (WHERE m.status = 'present') AS present,
               count(m.status) FILTER (WHERE m.status = 'absent') AS absent,
               count(m.status) FILTER (WHERE m.status = 'late') AS late,
               count(m.status) FILTER (WHERE m.status = 'excused') AS excused,
               count(m.credit) AS counted_sessions, coalesce(sum(m.credit), 0) AS credits
        FROM portal.course_offerings o
        JOIN portal.courses c ON (c.institution_id, c.id) = (o.institution_id, o.course_id)
        LEFT JOIN portal.attendance_marks m ON (m.institution_id, m.offering_id) = (o.institution_id, o.id)
        GROUP BY o.id, c.code, c.title ORDER BY c.code, o.id
    """)).mappings().all()
    fields = ("present", "absent", "late", "excused", "counted_sessions")
    overall = attendance_totals(
        {field: sum(row[field] for row in rows) for field in fields},
        sum((row["credits"] for row in rows), Decimal(0)), minimum,
    )
    courses = [
        CourseAttendance(
            offering_id=row["offering_id"], course_code=row["course_code"], course_title=row["course_title"],
            **attendance_totals({field: row[field] for field in fields}, row["credits"], minimum).model_dump(),
        )
        for row in rows
    ]
    return AttendanceSummary(minimum_percentage=minimum, overall=overall, courses=courses)


def attendance_history(connection: Connection, limit: int, offset: int, session_id: UUID | None = None) -> list[AttendanceEntry]:
    zone = institution_zone(connection)
    rows = connection.execute(text("""
        SELECT s.id AS session_id, o.id AS offering_id, c.code AS course_code, c.title AS course_title,
               s.starts_at, m.status, m.remarks
        FROM portal.attendance_marks m
        JOIN portal.class_sessions s
          ON (s.institution_id, s.offering_id, s.id) = (m.institution_id, m.offering_id, m.session_id)
        JOIN portal.course_offerings o ON (o.institution_id, o.id) = (s.institution_id, s.offering_id)
        JOIN portal.courses c ON (c.institution_id, c.id) = (o.institution_id, o.course_id)
        WHERE CAST(:session_id AS uuid) IS NULL OR s.id = :session_id
        ORDER BY s.starts_at DESC, s.id DESC
        LIMIT :limit OFFSET :offset
    """), {"limit": limit, "offset": offset, "session_id": session_id}).mappings()
    return [AttendanceEntry(**row, class_date=row["starts_at"].astimezone(zone).date()) for row in rows]


class DraftMark(BaseModel):
    status: Literal["present", "absent", "late", "excused"]
    credit: Decimal | None = Field(default=None, ge=0, le=1, decimal_places=4)
    remarks: str = Field(default="", max_length=1000)


class BulkDraftMark(DraftMark):
    student_id: UUID


class BulkAttendanceDraft(BaseModel):
    marks: list[BulkDraftMark] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def one_mark_per_student(self):
        if len({mark.student_id for mark in self.marks}) != len(self.marks):
            raise ValueError("Provide one mark per student.")
        return self


def attendance_drafts(connection: Connection, session_id: UUID | None) -> list[dict]:
    rows = connection.execute(text("SELECT * FROM portal.attendance_draft_queue(:id)"),
                              {"id": session_id}).mappings().all()
    if session_id is not None and not rows:
        raise HTTPException(404, "Attendance draft not found")
    return [dict(row) for row in rows]


def write_attendance_draft(connection: Connection, session_id: UUID, student_id: UUID | None = None,
                           mark: DraftMark | None = None) -> None:
    values = mark.model_dump(include={"status", "credit", "remarks"}) if mark else dict(status=None, credit=None, remarks=None)
    outcome = connection.scalar(text("""
        SELECT portal.mutate_attendance_draft(:session,:student,:status,:credit,:remarks,:publish)
    """), {"session": session_id, "student": student_id, "publish": mark is None, **values})
    if outcome != "ok":
        errors = {"missing": (404, "Session or student not found in your assigned courses"),
                  "closed": (409, "Attendance is published. Use the correction workflow."),
                  "invalid": (422, "Save an attendance mark for each enrolled student before publishing.")}
        raise HTTPException(*errors[outcome])


def write_bulk_attendance_draft(connection: Connection, session_id: UUID, body: BulkAttendanceDraft) -> None:
    # The existing mutation locks the session. Any rejected row rolls back the whole batch.
    for mark in body.marks:
        write_attendance_draft(connection, session_id, mark.student_id, mark)
