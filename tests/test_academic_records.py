from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.modules.academic_records import (
    ClassSession,
    Timetable,
    attendance_totals,
    date_window,
    timetable_csv,
    timetable_icalendar,
)


def test_attendance_calculation_uses_policy_and_unrounded_value():
    counts = {"present": 2, "absent": 1, "late": 0, "excused": 1, "counted_sessions": 3}
    result = attendance_totals(counts, Decimal(2), Decimal("66.67"))
    assert result.percentage == 66.67
    assert result.below_minimum is True
    assert result.excused == 1
    assert attendance_totals(counts, Decimal(2), None).below_minimum is None
    empty = attendance_totals({key: 0 for key in counts}, Decimal(0), Decimal(75))
    assert empty.percentage is None and empty.below_minimum is None


def test_timetable_date_window_allows_whole_month_and_rejects_invalid_ranges():
    date_window(date(2026, 12, 1), date(2026, 12, 31))
    for start, end in (
        (date(2026, 12, 2), date(2026, 12, 1)),
        (date(2026, 12, 1), date(2027, 1, 1)),
        (date(9999, 12, 31), date(9999, 12, 31)),
    ):
        with pytest.raises(HTTPException) as invalid:
            date_window(start, end)
        assert invalid.value.status_code == 422


@pytest.fixture
def sample_schedule():
    return Timetable(timezone="Asia/Kolkata", sessions=[ClassSession(
        id=uuid4(), offering_id=uuid4(), course_code="CS204", course_title="Data Structures",
        title="Workshop", starts_at=datetime(2026, 12, 1, 5, tzinfo=timezone.utc),
        ends_at=datetime(2026, 12, 1, 6, tzinfo=timezone.utc), original_starts_at=None,
        instructor_name=" =2+2", classroom="Room 1", live_url=None, status="scheduled",
    )])


def test_timetable_csv_has_local_times_and_escapes_instructor_cells(sample_schedule):
    exported = timetable_csv(sample_schedule)
    assert "2026-12-01T10:30:00+05:30" in exported
    assert "' =2+2" in exported


def test_calendar_uses_stable_event_ids_and_folds_multibyte_text(sample_schedule):
    session = sample_schedule.sessions[0]
    session.title = "Résumé, seminar; " + "é" * 100
    session.classroom = "Room 1\nNorth wing"
    session.status = "cancelled"
    calendar = timetable_icalendar(sample_schedule)
    assert f"UID:{session.id}\r\n" in calendar
    assert "DTSTART:20261201T050000Z\r\n" in calendar
    assert "STATUS:CANCELLED\r\n" in calendar
    assert "LOCATION:Room 1\\nNorth wing" in calendar
    assert all(len(line.encode()) <= 75 for line in calendar.split("\r\n"))
    assert "Résumé\\, seminar\\;" in calendar.replace("\r\n ", "")

