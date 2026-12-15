import base64
import os
import secrets
from datetime import datetime, timedelta
from hashlib import sha256
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from app.core.database import make_engine, set_identity
from app.main import create_app
from scripts.seed_demo import seed as seed_demo
from scripts.seed_students import seed


@pytest.fixture(scope="module")
def portal():
    owner_url = os.getenv("PORTAL_TEST_OWNER_URL")
    runtime_url = os.getenv("PORTAL_TEST_RUNTIME_URL")
    if not owner_url or not runtime_url:
        pytest.fail("Set PORTAL_TEST_OWNER_URL and PORTAL_TEST_RUNTIME_URL for a migrated PostgreSQL test database")
    owner, runtime = make_url(owner_url), make_url(runtime_url)
    assert owner.database == runtime.database == "student_portal_test"
    assert (owner.host, owner.port) == (runtime.host, runtime.port)
    owner_engine = create_engine(owner)
    runtime_engine = make_engine(runtime_url)
    password = secrets.token_urlsafe(18)
    accounts = seed(owner_engine, f"test-{secrets.token_hex(4)}", password)
    try:
        with TestClient(create_app(runtime_url, secrets.token_urlsafe(48))) as client:
            yield client, runtime_engine, owner_engine, accounts, password
    finally:
        runtime_engine.dispose()
        owner_engine.dispose()


def sign_in(client, account, password, identifier=None):
    return client.post("/api/v1/auth/login", json={
        "institution": account.institution,
        "identifier": identifier or account.roll,
        "password": password,
    })


def bearer(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def test_health_and_authentication(portal):
    client, _, _, accounts, password = portal
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/api/v1/me/profile").status_code == 401
    assert sign_in(client, accounts[0], "incorrect").status_code == 401
    assert sign_in(client, accounts[2], password, accounts[0].email).status_code == 401
    for account in accounts[:3]:
        login = sign_in(client, account, password, account.email.upper())
        assert login.status_code == 200
        assert login.headers["Cache-Control"] == "no-store"
        profile = client.get("/api/v1/me/profile", headers=bearer(login.json()))
        assert profile.status_code == 200
        assert profile.json()["id"] == str(account.student_id)


def test_profile_only_accepts_editable_fields(portal):
    client, _, _, accounts, password = portal
    headers = bearer(sign_in(client, accounts[1], password).json())
    result = client.patch("/api/v1/me/profile", headers=headers, json={"mobile": "+91 9000000000"})
    assert result.status_code == 200
    assert result.json()["mobile"] == "+91 9000000000"
    assert client.patch("/api/v1/me/profile", headers=headers, json={"semester": 6}).status_code == 422
    assert client.get("/api/v1/me/profile", headers=headers).json()["semester"] == 1
    cleared = client.patch("/api/v1/me/profile", headers=headers, json={"mobile": None})
    assert cleared.json()["mobile"] is None


def test_refresh_rotation_and_logout(portal):
    client, _, _, accounts, password = portal
    tokens = sign_in(client, accounts[0], password).json()
    rotated = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert rotated.status_code == 200
    new_tokens = rotated.json()
    assert new_tokens["refresh_token"] != tokens["refresh_token"]
    assert client.get("/api/v1/me/profile", headers=bearer(new_tokens)).status_code == 200
    replay = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert replay.status_code == 401
    assert client.get("/api/v1/me/profile", headers=bearer(new_tokens)).status_code == 401
    fresh = sign_in(client, accounts[0], password).json()
    assert client.post("/api/v1/auth/logout", headers=bearer(fresh)).status_code == 204
    assert client.get("/api/v1/me/profile", headers=bearer(fresh)).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": fresh["refresh_token"]}).status_code == 401


def test_login_is_throttled_without_account_disclosure(portal):
    client, _, _, accounts, _ = portal
    unknown = "unknown-" + secrets.token_hex(6)
    for _ in range(8):
        result = sign_in(client, accounts[0], "wrong", unknown)
        assert result.status_code == 401
    limited = sign_in(client, accounts[0], "wrong", unknown)
    assert limited.status_code == 429


def test_row_security_is_enforced_by_runtime_role(portal):
    _, runtime, _, accounts, _ = portal
    account = accounts[0]
    with runtime.connect() as connection:
        with connection.begin():
            assert connection.execute(text("SELECT id FROM portal.students")).scalars().all() == []
            set_identity(connection, account.institution_id, account.user_id)
            assert connection.execute(text("SELECT id FROM portal.students")).scalars().all() == [account.student_id]
            changed = connection.execute(
                text("UPDATE portal.students SET mobile = '999999' WHERE id IN (:near, :far)"),
                {"near": accounts[1].student_id, "far": accounts[2].student_id},
            )
            assert changed.rowcount == 0
        with connection.begin():
            assert connection.execute(text("SELECT id FROM portal.students")).scalars().all() == []


def test_cross_institution_program_reference_is_rejected(portal):
    _, _, owner, accounts, _ = portal
    local, _, remote, _ = accounts
    with pytest.raises(IntegrityError) as rejected, owner.begin() as connection:
        program = connection.execute(text("""
            SELECT id FROM portal.programs WHERE institution_id = :institution
        """), {"institution": remote.institution_id}).scalar_one()
        connection.execute(text("""
            UPDATE portal.students SET program_id = :program WHERE id = :student
        """), {"program": program, "student": local.student_id})
    assert rejected.value.orig.sqlstate == "23503"


def test_assignment_upload_validation_needs_no_database():
    app = create_app(
        "postgresql+psycopg://portal_app@127.0.0.1/student_portal_test", secrets.token_urlsafe(48)
    )
    path = "/api/v1/me/assignments/34cfaf72-cd3f-4a74-8a23-7638ed86a049/submission"
    headers = {"Authorization": "Bearer placeholder", "Content-Type": "application/pdf"}
    with TestClient(app) as client:
        assert client.put(path, params={"filename": "work.pdf"}).status_code == 401
        for name, content in (
            ("work.txt", b"%PDF-1.4\n%%EOF\n"),
            ("../work.pdf", b"%PDF-1.4\n%%EOF\n"),
            ("work.pdf", b"plain text"),
        ):
            assert client.put(path, params={"filename": name}, headers=headers, content=content).status_code == 422
        assert client.put(
            path, params={"filename": "work.pdf"}, headers=headers, content=b"x" * (5 * 1024 * 1024 + 1)
        ).status_code == 413


def test_assignment_openapi_documents_receipt_and_marks():
    app = create_app(
        "postgresql+psycopg://portal_app@127.0.0.1/student_portal_test", secrets.token_urlsafe(48)
    )
    api = app.openapi()
    submission = api["paths"]["/api/v1/me/assignments/{assignment_id}/submission"]["put"]
    assert submission["requestBody"]["content"]["application/pdf"]["schema"]["format"] == "binary"
    schemas = api["components"]["schemas"]
    assert schemas["Receipt"]["properties"]["receipt_id"]["format"] == "uuid"
    assert schemas["Receipt"]["properties"]["attempt_number"]["type"] == "integer"
    detail_schema = schemas["AssignmentDetail"]["properties"]
    assert detail_schema["can_submit"]["type"] == "boolean"
    assert detail_schema["previous_submissions"]["type"] == "array"
    mark_types = schemas["Assignment"]["properties"]["maximum_marks"]["anyOf"]
    assert {item["type"] for item in mark_types} == {"integer", "null"}


def test_leave_validation_rejects_bad_dates_and_proofs_before_database_access():
    app = create_app(
        "postgresql+psycopg://portal_app@127.0.0.1/student_portal_test", secrets.token_urlsafe(48)
    )
    url = "/api/v1/me/leave-requests"
    headers = {"Authorization": "Bearer placeholder"}
    payload = {
        "submission_key": str(uuid4()), "starts_on": "2026-12-07",
        "ends_on": "2026-12-08", "reason": "Synthetic test reason",
    }
    with TestClient(app) as client:
        assert client.post(url, json=payload).status_code == 401
        assert client.post(url, headers=headers, json={**payload, "ends_on": "2026-12-06"}).status_code == 422
        assert client.post(url, headers=headers, json={**payload, "status": "approved"}).status_code == 422
        for data in ("not base64", base64.b64encode(b"not a pdf").decode()):
            invalid = client.post(url, headers=headers, json={**payload, "proof": {"filename": "proof.pdf", "data": data}})
            assert invalid.status_code == 422


def test_leave_requests_and_notifications_are_private_and_retry_safe(portal):
    client, _, _, accounts, password = portal
    owner, classmate, remote = [
        bearer(sign_in(client, account, password).raise_for_status().json()) for account in accounts[:3]
    ]
    leave = "/api/v1/me/leave-requests"
    inbox = "/api/v1/me/notifications"
    payload = {
        "submission_key": str(uuid4()), "starts_on": "2026-12-07", "ends_on": "2026-12-08",
        "reason": "Synthetic test reason",
        "proof": {"filename": "proof.pdf", "data": base64.b64encode(b"%PDF-1.4\n%%EOF\n").decode()},
    }
    saved = client.post(leave, headers=owner, json=payload).raise_for_status().json()
    assert saved["status"] == "pending" and saved["proof_filename"] == "proof.pdf"
    assert "proof_data" not in saved
    assert client.post(leave, headers=owner, json=payload).raise_for_status().json() == saved
    assert client.post(leave, headers=owner, json={**payload, "reason": "Changed"}).status_code == 409
    notices = client.get(inbox, headers=owner).raise_for_status().json()
    assert len(notices) == 1 and notices[0]["leave_request_id"] == saved["id"] and notices[0]["read_at"] is None
    notification = notices[0]["id"]
    for outsider in (classmate, remote):
        assert client.get(f"{leave}/{saved['id']}", headers=outsider).status_code == 404
        assert client.get(inbox, headers=outsider).raise_for_status().json() == []
        assert client.put(f"{inbox}/{notification}/read", headers=outsider).status_code == 404
    assert client.put(f"{inbox}/{notification}/read", headers=owner).status_code == 204
    assert client.get(inbox, headers=owner).raise_for_status().json()[0]["read_at"]


def test_demo_learning_persists_without_cross_institution_access(portal):
    _, runtime, owner, _, password = portal
    prefix = f"test-demo-{secrets.token_hex(4)}"
    north = f"{prefix}-north"
    south = f"{prefix}-south"
    campuses = ((north, "Fictional North", ("Test Student", "Another Student")),
                (south, "Fictional South", ("Separate Student",)))
    seed_demo(owner, password, campuses)
    seed_demo(owner, password, campuses)
    runtime_url = runtime.url.render_as_string(hide_password=False)
    secret = secrets.token_urlsafe(48)

    def demo_login(client, institution, roll="CSE001"):
        return client.post("/api/v1/auth/login", json={
            "institution": institution, "identifier": roll, "password": password,
        })

    with TestClient(create_app(runtime_url, secret, demo_enabled=True)) as demo:
        assert demo.get("/demo").status_code == 200
        page = demo.get("/demo").raise_for_status()
        for name in ("portal.css", "portal.js"):
            asset = f"/demo/assets/{name}"
            content = demo.get(asset).raise_for_status().content
            versioned_url = f"{asset}?v={sha256(content).hexdigest()[:16]}"
            assert versioned_url in page.text
            assert demo.get(versioned_url).raise_for_status().content == content
        assert demo.get("/api/v1/me/dashboard").status_code == 401
        tokens = demo_login(demo, north).raise_for_status().json()
        headers = bearer(tokens)
        before = demo.get("/api/v1/me/dashboard", headers=headers).raise_for_status().json()
        assert before["student"]["institution"] == "Fictional North"
        assert len(before["courses"]) == 2
        assert before["upcoming_quizzes"] and before["upcoming_quizzes"][0]["score"] is None
        dbms = next(item for item in before["courses"] if item["code"] == "CS205")
        assert (dbms["completed"], dbms["total"]) == (0, 2)
        course_path = f"/api/v1/me/courses/{dbms['id']}"
        course = demo.get(course_path, headers=headers).raise_for_status().json()
        lesson_path = f"{course_path}/lessons/{course['lessons'][0]['id']}"
        lesson = demo.get(lesson_path, headers=headers).raise_for_status().json()
        assert course["lessons"][0]["materials"] == lesson["materials"]
        assert lesson["next_lesson_id"] == course["lessons"][1]["id"]
        last_lesson = demo.get(f"{course_path}/lessons/{lesson['next_lesson_id']}", headers=headers)
        assert last_lesson.raise_for_status().json()["next_lesson_id"] is None
        notes_path = f"{lesson_path}/materials/{lesson['materials'][0]['id']}"
        notes = demo.get(notes_path, headers=headers)
        assert notes.status_code == 200 and "Normalization" in notes.text
        assert "attachment" in notes.headers["Content-Disposition"]
        for _ in range(2):
            assert demo.put(lesson_path + "/completion", headers=headers).raise_for_status().json()["completed"]
        after = demo.get(course_path, headers=headers).raise_for_status().json()
        assert (after["completed"], after["total"]) == (1, 2)

        assignments = demo.get("/api/v1/me/assignments", headers=headers).raise_for_status().json()
        assert len(assignments) == 1 and assignments[0]["status"] == "Pending"
        assert [(item["id"], item["course_title"]) for item in before["upcoming_assignments"]] == [
            (assignments[0]["id"], assignments[0]["course_title"])
        ]
        assert assignments[0]["maximum_marks"] == 20
        assignment_path = f"/api/v1/me/assignments/{assignments[0]['id']}"
        submit = assignment_path + "/submission"
        pdf = b"%PDF-1.4\n%%EOF\n"
        upload = {"headers": headers, "params": {"filename": "work.pdf"}, "content": pdf}
        receipt = demo.put(submit, **upload).raise_for_status().json()
        assert receipt["filename"] == "work.pdf" and receipt["submitted_at"]
        assert UUID(receipt["receipt_id"]).version == 4
        assert receipt["attempt_number"] == 1
        assert demo.put(submit, **upload).raise_for_status().json() == receipt
        revised = {**upload, "content": b"%PDF-1.7\n%%EOF\n"}
        second = demo.put(submit, **revised).raise_for_status().json()
        assert second["attempt_number"] == 2 and second["receipt_id"] != receipt["receipt_id"]
        assert demo.put(submit, **revised).raise_for_status().json() == second
        assignment = demo.get(assignment_path, headers=headers).raise_for_status().json()
        assert assignment["status"] == "Submitted" and assignment["submission"] == second
        assert assignment["can_submit"] and assignment["previous_submissions"] == [receipt]
        assert len(demo.get("/api/v1/me/assignments", headers=headers).raise_for_status().json()) == 1

        classmate = bearer(demo_login(demo, north, "CSE002").raise_for_status().json())
        their_assignment = demo.get(assignment_path, headers=classmate).raise_for_status().json()
        assert their_assignment["submission"] is None and not their_assignment["previous_submissions"]
        with owner.begin() as connection:
            connection.execute(text("""
                UPDATE portal.assignments SET due_at = statement_timestamp() - interval '1 minute'
                WHERE id = :id
            """), {"id": assignments[0]["id"]})
        assert demo.get(assignment_path, headers=classmate).raise_for_status().json()["status"] == "Overdue"
        assert demo.put(submit, **{**upload, "headers": classmate}).status_code == 409
        assert demo.put(submit, **upload).raise_for_status().json() == receipt
        assert demo.put(submit, **{**upload, "params": {"filename": "third.pdf"}}).status_code == 409
        assert not demo.get(assignment_path, headers=headers).raise_for_status().json()["can_submit"]
        remote = bearer(demo_login(demo, south).raise_for_status().json())
        assert demo.get(assignment_path, headers=remote).status_code == 404
        assert demo.put(submit, **{**upload, "headers": remote}).status_code == 404

        for other_headers in (
            classmate, remote,
        ):
            assert demo.get(course_path, headers=other_headers).status_code == 404
            assert demo.get(notes_path, headers=other_headers).status_code == 404
            assert demo.put(lesson_path + "/completion", headers=other_headers).status_code == 404
        other = demo.get("/api/v1/me/dashboard", headers=other_headers).raise_for_status().json()
        assert other["student"]["institution"] == "Fictional South"
        assert all(item["completed"] == 0 for item in other["courses"])

    with TestClient(create_app(runtime_url, secret, demo_enabled=False)) as production:
        assert production.get("/demo").status_code == 404
        assert demo_login(production, north).status_code == 401
        assert production.get("/api/v1/me/dashboard", headers=headers).status_code == 401


def test_published_academic_records_are_student_scoped(portal):
    _, runtime, owner, _, password = portal
    slug = f"test-academic-{secrets.token_hex(4)}"
    other_slug = f"{slug}-other"
    seed_demo(owner, password, ((slug, "Academic North", ("First", "Second")),
                                (other_slug, "Academic South", ("Third",))))
    before = datetime.now(ZoneInfo("Asia/Kolkata")).date() - timedelta(days=2)
    bounds = {"start": str(before), "end": str(before + timedelta(days=8))}
    with TestClient(create_app(runtime.url.render_as_string(hide_password=False),
                               secrets.token_urlsafe(48), demo_enabled=True)) as client:
        def login(campus, roll):
            return bearer(client.post("/api/v1/auth/login", json={
                "institution": campus, "identifier": roll, "password": password,
            }).raise_for_status().json())

        first, second, remote = login(slug, "CSE001"), login(slug, "CSE002"), login(other_slug, "CSE001")
        exams = client.get("/api/v1/me/exams", headers=first).raise_for_status().json()
        assert [exam["eligibility"] for exam in exams] == ["eligible"]
        assert exams[0]["hall_ticket_available"]
        ticket_url = f"/api/v1/me/exams/{exams[0]['id']}/hall-ticket"
        assert client.get(ticket_url).status_code == 401
        ticket = client.get(ticket_url, headers=first).raise_for_status()
        assert ticket.headers["Content-Type"] == "application/pdf"
        assert ticket.headers["Cache-Control"] == "no-store"
        assert ticket.headers["Content-Disposition"].startswith("attachment;")
        assert ticket.content.startswith(b"%PDF-") and b"Academic North" in ticket.content
        assert not client.get("/api/v1/me/exams", headers=second).json()[0]["hall_ticket_available"]
        for outsider in (second, remote):
            assert client.get(ticket_url, headers=outsider).status_code == 404
        exam_id = {"id": exams[0]["id"]}
        with owner.begin() as connection:
            connection.execute(text("UPDATE portal.exam_sessions SET status = 'cancelled' WHERE id = :id"), exam_id)
        assert client.get(ticket_url, headers=first).status_code == 404
        with owner.begin() as connection:
            connection.execute(text("UPDATE portal.exam_sessions SET status = 'scheduled' WHERE id = :id"), exam_id)
            connection.execute(text("UPDATE portal.exam_registrations SET eligibility = 'ineligible' WHERE exam_id = :id"), exam_id)
        assert client.get(ticket_url, headers=first).status_code == 404
        with owner.begin() as connection:
            connection.execute(text("UPDATE portal.exam_registrations SET eligibility = 'eligible' WHERE exam_id = :id"), exam_id)
            connection.execute(text("UPDATE portal.exam_sessions SET published_at = NULL WHERE id = :id"), exam_id)
        assert client.get(ticket_url, headers=first).status_code == 404
        with owner.begin() as connection:
            connection.execute(text("UPDATE portal.exam_sessions SET published_at = statement_timestamp() WHERE id = :id"), exam_id)
            connection.execute(text("UPDATE portal.hall_tickets SET revoked_at = statement_timestamp() WHERE exam_id = :id"), exam_id)
        assert client.get(ticket_url, headers=first).status_code == 404
        assert not client.get("/api/v1/me/exams", headers=first).json()[0]["hall_ticket_available"]
        result = client.get("/api/v1/me/results", headers=first).raise_for_status().json()[0]
        result_url = "/api/v1/me/results/" + result["id"]
        assert len(client.get(result_url, headers=first).raise_for_status().json()["courses"]) == 2
        for outsider in (second, remote):
            assert client.get(result_url, headers=outsider).status_code == 404
        with owner.begin() as connection:
            connection.execute(text("UPDATE portal.term_results SET published_at = NULL WHERE id = :id"), {"id": result["id"]})
        assert client.get(result_url, headers=first).status_code == 404
        path = "/api/v1/me/timetable"
        session_list = client.get(path, headers=first, params=bounds).raise_for_status().json()
        assert session_list["timezone"] == "Asia/Kolkata"
        assert {s["status"] for s in session_list["sessions"]} == {"scheduled", "rescheduled", "cancelled"}
        moved = next(s for s in session_list["sessions"] if s["status"] == "rescheduled")
        assert moved["original_starts_at"]
        dbms = next(s for s in session_list["sessions"] if s["course_code"] == "CS205")
        assert client.get(f"{path}/{dbms['id']}", headers=first).status_code == 200
        assert client.get(f"{path}/{dbms['id']}", headers=second).status_code == 404
        assert client.get(f"{path}/{dbms['id']}", headers=remote).status_code == 404
        export = client.get(path + "/export", params=bounds, headers=first).raise_for_status()
        assert "attachment" in export.headers["Content-Disposition"] and "rescheduled" in export.text

        attendance = "/api/v1/me/attendance"
        summary = client.get(attendance, headers=first).raise_for_status().json()
        assert summary["minimum_percentage"] == 75 and summary["overall"]["percentage"] == 100
        other = client.get(attendance, headers=second).raise_for_status().json()
        assert other["overall"]["percentage"] == 0 and other["overall"]["below_minimum"]
        history = client.get(attendance + "/history", headers=first, params={"limit": 1}).raise_for_status().json()
        assert len(history) == 1 and history[0]["status"] == "present"
        record = history[0]

        with pytest.raises(IntegrityError) as duplicate, owner.begin() as connection:
            connection.execute(text("""
                INSERT INTO portal.attendance_marks
                SELECT * FROM portal.attendance_marks WHERE session_id = :session_id
            """), record)
        assert duplicate.value.orig.sqlstate == "23505"
        with owner.begin() as connection:
            connection.execute(text("""
                UPDATE portal.class_sessions SET attendance_published_at = NULL WHERE id = :session_id
            """), record)
        remaining = client.get(attendance + "/history", headers=first).raise_for_status().json()
        assert all(item["session_id"] != record["session_id"] for item in remaining)


def test_assignment_drafts_review_resubmission_and_quiz_attempts(portal):
    from io import BytesIO
    from zipfile import ZipFile

    _, runtime, owner, _, password = portal
    slug = f"test-assess-{secrets.token_hex(4)}"
    other = f"{slug}-outside"
    seed_demo(owner, password, ((slug, "Assessment North", ("First", "Second")),
                                (other, "Assessment South", ("Third",))))
    with TestClient(create_app(runtime.url.render_as_string(hide_password=False),
                               secrets.token_urlsafe(48), demo_enabled=True)) as client:
        def login(campus, identifier):
            return bearer(client.post("/api/v1/auth/login", json={
                "institution": campus, "identifier": identifier, "password": password,
            }).raise_for_status().json())

        first, second = login(slug, "CSE001"), login(slug, "CSE002")
        reviewer, remote_reviewer = login(slug, "demo-reviewer"), login(other, "demo-reviewer")
        teacher, remote_teacher = login(slug, "demo-teacher"), login(other, "demo-teacher")
        permissions = "/api/v1/staff/student-services"
        assessments = "/api/v1/staff/assessments"
        assert client.get(permissions, headers=first).json() == []
        assert client.get(permissions, headers=teacher).json() == ["assignment_review"]
        assert client.get(assessments, headers=first).status_code == 403
        assert client.get("/api/v1/staff/hall-tickets/eligible", headers=teacher).status_code == 403
        teacher_courses = client.get(assessments, headers=teacher).raise_for_status().json()["courses"]
        other_courses = client.get(assessments, headers=remote_teacher).raise_for_status().json()["courses"]
        assert [course["title"] for course in teacher_courses] == ["Database Management Systems"]
        assert [course["title"] for course in other_courses] == ["Database Management Systems"]
        assert teacher_courses[0]["id"] != other_courses[0]["id"]
        teacher_assignment = uuid4()
        draft_path = f"/api/v1/staff/assignments/{teacher_assignment}"
        teacher_draft = {
            "offering_id": teacher_courses[0]["id"], "title": "Database design", "instructions": "Design a schema",
            "due_at": (datetime.now(ZoneInfo("UTC")) + timedelta(days=90)).isoformat(),
            "maximum_marks": 20, "file_types": ["pdf"],
        }
        for forbidden_course in (
            other_courses[0],
            client.get(assessments, headers=reviewer).raise_for_status().json()["courses"][0],
        ):
            assert client.put(draft_path + "/draft", headers=teacher, json={
                **teacher_draft, "offering_id": forbidden_course["id"],
            }).status_code == 404
        assert client.put(draft_path + "/draft", headers=teacher, json=teacher_draft).status_code == 204
        student_assignment = f"/api/v1/me/assignments/{teacher_assignment}"
        assert client.get(student_assignment, headers=first).status_code == 404
        assert client.put(draft_path + "/publish", headers=remote_teacher).status_code == 404
        assert client.put(draft_path + "/publish", headers=teacher).status_code == 204
        assert client.get(student_assignment, headers=first).raise_for_status().json()["title"] == "Database design"
        queue = "/api/v1/staff/assignment-reviews"
        assert client.get(queue, headers=first).status_code == 403
        assignment = client.get("/api/v1/me/assignments", headers=first).raise_for_status().json()[0]
        assert assignment["file_types"] == ["pdf", "docx", "zip"]
        path = f"/api/v1/me/assignments/{assignment['id']}"
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("solution.txt", "Binary search tree solution")
        encoded = base64.b64encode(buffer.getvalue()).decode()
        draft_body = {"comment": "Original draft", "attachment": {"filename": "solution.zip", "data": encoded}}
        assert client.put(path + "/draft", json=draft_body, headers=first).raise_for_status().json()["filename"] == "solution.zip"
        assert client.get(path, headers=first).json()["status"] == "Draft saved"
        assert client.get(path, headers=second).json()["draft"] is None
        assert client.get(queue, headers=reviewer).json() == []
        body = {"comment": "Submitted answer"}
        receipt = client.post(path + "/submission", json=body, headers=first).raise_for_status().json()
        download = path + "/receipts/" + receipt["receipt_id"] + "/file"
        assert client.get(download, headers=first).content == buffer.getvalue()
        assert client.get(download, headers=second).status_code == 404
        assert client.get(download, headers=remote_reviewer).status_code == 404
        assert client.get(download.replace(assignment["id"], str(uuid4())), headers=first).status_code == 404
        assert receipt["comment"] == body["comment"]
        assert client.post(path + "/submission", json=body, headers=first).json() == receipt
        assert client.get(path, headers=first).json()["draft"] is None
        review_url = f"{queue}/{receipt['receipt_id']}"
        assert client.get(queue, headers=remote_reviewer).json() == []
        assert client.get(review_url + "/file", headers=remote_reviewer).status_code == 404
        assert client.get(review_url + "/file", headers=reviewer).content == buffer.getvalue()
        assert client.post(review_url, headers=first, json={"state": "Under review"}).status_code == 404
        assert client.post(review_url, headers=reviewer, json={"state": "Under review"}).status_code == 204
        assert client.get(path, headers=first).json()["status"] == "Under review"
        assert client.put(path + "/draft", headers=first, json=draft_body).status_code == 409
        with owner.begin() as connection:
            connection.execute(text("UPDATE portal.assignments SET due_at = now() - interval '1 minute' WHERE id = :id"),
                               {"id": assignment["id"]})
        deadline = (datetime.now(ZoneInfo("UTC")) + timedelta(days=1)).isoformat()
        reopen = {"state": "Resubmit", "feedback": "Please add the traversal.", "resubmit_until": deadline}
        assert client.post(review_url, headers=reviewer, json=reopen).status_code == 204
        reopened = client.get(path, headers=first).json()
        assert (reopened["status"], reopened["can_submit"], reopened["feedback"]) == ("Resubmit", True, reopen["feedback"])
        revised = client.post(path + "/submission", headers=first, json=draft_body).raise_for_status().json()
        assert revised["attempt_number"] == 2
        assert client.post(review_url, headers=reviewer, json={"state": "Graded", "score": 10}).status_code == 404
        final_url = f"{queue}/{revised['receipt_id']}"
        assert client.post(final_url, headers=reviewer, json={"state": "Graded", "score": 21}).status_code == 422
        grade = {"state": "Graded", "score": 17, "feedback": "Correct traversal."}
        assert client.post(final_url, headers=reviewer, json=grade).status_code == 204
        assert client.post(final_url, headers=reviewer, json=grade).status_code == 204
        graded = client.get(path, headers=first).json()
        assert (graded["status"], graded["score"], graded["feedback"], graded["can_submit"]) == (
            "Graded", 17, "Correct traversal.", False)
        assert client.get(path, headers=second).json()["score"] is None

        quiz = client.get("/api/v1/me/quizzes", headers=first).raise_for_status().json()[0]
        start = f"/api/v1/me/quizzes/{quiz['id']}/attempts"
        attempt = client.post(start, headers=first).raise_for_status().json()
        assert client.post(start, headers=first).json()["id"] == attempt["id"]
        assert len(attempt["questions"]) == 3
        assert all(set(question) == {"position", "prompt", "choices"} for question in attempt["questions"])
        attempt_url = f"/api/v1/me/quiz-attempts/{attempt['id']}"
        assert client.get(attempt_url, headers=second).status_code == 404
        assert client.put(attempt_url, headers=first, json={"answers": {"10": 1}}).status_code == 422
        answers = {"answers": {"1": 2, "2": 2, "3": 2}}
        result = client.put(attempt_url, headers=first, json=answers).raise_for_status().json()
        assert (result["score"], result["maximum_marks"], result["questions"]) == (2, 3, [])
        assert client.put(attempt_url, headers=first, json=answers).json() == result
        assert client.put(attempt_url, headers=first, json={"answers": {}}).status_code == 409
        final = client.post(start, headers=first).raise_for_status().json()
        assert final["attempt_number"] == 2
        with owner.begin() as connection:
            connection.execute(text("""
                UPDATE portal.quiz_attempts SET started_at = now() - interval '2 minutes',
                    expires_at = now() - interval '1 minute' WHERE id = :id
            """), {"id": final["id"]})
        assert client.put(f"/api/v1/me/quiz-attempts/{final['id']}", headers=first, json=answers).status_code == 409
        assert client.post(start, headers=first).status_code == 409


def test_student_services_decisions_and_published_documents(portal):
    _, runtime, owner, _, password = portal
    north = f"test-services-{secrets.token_hex(4)}"
    south = f"{north}-other"
    seed_demo(owner, password, ((north, "Services North", ("First", "Second")),
                                (south, "Services South", ("Third",))))
    with TestClient(create_app(runtime.url.render_as_string(hide_password=False),
                               secrets.token_urlsafe(48), demo_enabled=True)) as client:
        def session(campus, identifier):
            return bearer(client.post("/api/v1/auth/login", json={
                "institution": campus, "identifier": identifier, "password": password,
            }).raise_for_status().json())

        first, second = session(north, "CSE001"), session(north, "CSE002")
        reviewer, remote = session(north, "demo-reviewer"), session(south, "demo-reviewer")
        approver = session(north, "demo-approver")
        result = client.get("/api/v1/me/results", headers=first).raise_for_status().json()[0]
        path = f"/api/v1/me/results/{result['id']}"
        for pdf_path in (path + "/marksheet", "/api/v1/me/results/transcript"):
            pdf = client.get(pdf_path, headers=first).raise_for_status()
            assert pdf.content.startswith(b"%PDF") and b"Services North" in pdf.content
            assert pdf.headers["Cache-Control"] == "no-store"
        assert client.get(path + "/marksheet", headers=second).status_code == 404
        offering = client.get(path, headers=first).json()["courses"][0]["offering_id"]
        request = client.post(path + "/revaluations", headers=first,
                              json={"offering_id": offering, "reason": "Check totaling."}).raise_for_status().json()
        review_path = f"/api/v1/staff/revaluations/{request['id']}"
        proposal = {"note": "Verified", "correction": {"internal_marks": 30, "external_marks": 55, "grade": "A",
                    "sgpa": 8.2, "cgpa": 8.1, "promotion_status": "Promoted"}}
        assert client.put(review_path + "/proposal", headers=remote, json=proposal).status_code == 404
        assert client.put(review_path + "/proposal", headers=reviewer, json=proposal).status_code == 204
        decision = {"approve": True, "note": "Approved after verification."}
        assert client.put(review_path + "/decision", headers=reviewer, json=decision).status_code == 403
        assert client.put(review_path + "/decision", headers=approver, json=decision).status_code == 204
        assert client.put(review_path + "/decision", headers=approver, json=decision).status_code == 204
        revised = client.get("/api/v1/me/results", headers=first).raise_for_status().json()[0]
        assert revised["version"] == 2 and revised["id"] != result["id"]
        assert client.get(path, headers=first).json()["version"] == 1
        assert client.get(path + "/revaluations", headers=first).json()[0]["corrected_result_id"] == revised["id"]
        transcript = client.get("/api/v1/me/results/transcript", headers=first).raise_for_status()
        assert b"Revision 2" in transcript.content and b"Revision 1" not in transcript.content

        day = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
        leave = client.post("/api/v1/me/leave-requests", headers=first, json={
            "submission_key": str(uuid4()), "starts_on": day, "ends_on": day, "reason": "Medical leave",
        }).raise_for_status().json()
        decision_path = f"/api/v1/staff/leave-requests/{leave['id']}/decision"
        decision = {"status": "approved", "note": "Approved by student services"}
        assert client.put(decision_path, headers=second, json=decision).status_code == 403
        assert client.put(decision_path, headers=remote, json=decision).status_code == 404
        assert client.get("/api/v1/staff/leave-requests", headers=reviewer).json()[0]["id"] == leave["id"]
        for _ in range(2):
            assert client.put(decision_path, headers=reviewer, json=decision).status_code == 204
        with owner.connect() as connection:
            audit = connection.execute(text("SELECT actor_id,before_status,after_status FROM portal.legacy_decision_audit WHERE record_id=:id"), {"id":leave["id"]}).one()
            assert audit.before_status == "pending" and audit.after_status == "approved"
        assert client.get("/api/v1/staff/audit/legacy-decisions", headers=reviewer).status_code == 401
        notifications = client.get("/api/v1/me/notifications", headers=first).json()
        assert [item["kind"] for item in notifications].count("leave_decision") == 1
        assert client.get("/api/v1/me/leave-requests/" + leave["id"], headers=first).json()["review_note"] == decision["note"]

        candidate = client.get("/api/v1/staff/hall-tickets/eligible", headers=reviewer).raise_for_status().json()[0]
        issue_path = f"/api/v1/staff/exams/{candidate['exam_id']}/hall-tickets/{candidate['user_id']}"
        ticket = b"%PDF-1.4\n%%EOF\n"
        assert client.put(issue_path, headers=remote, content=ticket).status_code == 404
        for _ in range(2):
            assert client.put(issue_path, headers=reviewer, content=ticket).status_code == 204
        download = f"/api/v1/me/exams/{candidate['exam_id']}/hall-ticket"
        assert client.get(download, headers=second).raise_for_status().content == ticket

        calendar = client.get("/api/v1/staff/attendance", headers=reviewer).raise_for_status().json()
        mark = next(item for item in calendar if item["student"] == "First")
        correct = f"/api/v1/staff/attendance/{mark['session_id']}/{mark['student_id']}"
        adjustment = {"operation_id": str(uuid4()), "status": "excused", "credit": None, "reason": "Correction reviewed"}
        assert client.put(correct, headers=remote, json=adjustment).status_code == 404
        for _ in range(2):
            assert client.put(correct, headers=reviewer, json=adjustment).status_code == 204
        with owner.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM portal.attendance_corrections WHERE id = :id"),
                               {"id": adjustment["operation_id"]}) == 1

        ticket = client.post("/api/v1/me/support", headers=first, json={
            "id": str(uuid4()), "category": "academic", "subject": "Schedule help", "body": "Please explain the tutorial.",
            "attachment": {"filename": "proof.pdf", "data": base64.b64encode(b"%PDF-1.4\n%%EOF\n").decode()},
        }).raise_for_status().json()
        ticket_path = "/api/v1/me/support/" + ticket["id"]
        assert client.get(ticket_path, headers=second).status_code == 404
        assert client.get(ticket_path + "/attachment", headers=remote).status_code == 404
        assert client.get(ticket_path + "/attachment", headers=reviewer).content.startswith(b"%PDF")
        assert client.post(ticket_path + "/actions", headers=first, json={
            "id": str(uuid4()), "action": "resolved", "detail": "No staff permission",
        }).status_code == 409
        for action, actor in (("reply", reviewer), ("resolved", reviewer), ("closed", first), ("feedback", first)):
            response = client.post(ticket_path + "/actions", headers=actor, json={
                "id": str(uuid4()), "action": action, "detail": "Recorded successfully",
            }).raise_for_status().json()
        assert response["status"] == "closed" and response["feedback"]
        course = client.get("/api/v1/me/courses", headers=first).json()[0]
        doubt = client.post("/api/v1/me/support", headers=first, json={
            "id": str(uuid4()), "category": "doubt", "offering_id": course["id"],
            "subject": "Course question", "body": "How is a balanced tree different?",
        }).raise_for_status().json()
        doubt_path = "/api/v1/me/support/" + doubt["id"]
        assert client.get(doubt_path, headers=reviewer).status_code == 200
        assert client.get(doubt_path, headers=approver).status_code == 404

        with owner.begin() as connection:
            connection.execute(text("""INSERT INTO portal.student_service_staff (institution_id,user_id,permission)
                SELECT l.institution_id,l.user_id,'support' FROM portal.student_logins l
                JOIN portal.institutions i ON i.id = l.institution_id
                WHERE i.slug = :campus AND l.identifier = 'demo-approver'
            """), {"campus": north})
        with owner.begin() as connection:
            connection.execute(text("""
                INSERT INTO portal.support_category_routes (institution_id,category,assignee_id)
                SELECT l.institution_id,'fees',l.user_id FROM portal.student_logins l
                JOIN portal.institutions i ON i.id=l.institution_id
                WHERE i.slug=:campus AND l.identifier='demo-approver'
                ON CONFLICT DO NOTHING
            """), {"campus": north})
            connection.execute(text("""
                DELETE FROM portal.support_category_routes r USING portal.institutions i,portal.student_logins l
                WHERE i.slug=:campus AND r.institution_id=i.id AND r.category='fees'
                  AND (l.institution_id,l.user_id)=(r.institution_id,r.assignee_id) AND l.identifier='demo-reviewer'
            """), {"campus": north})
        routed = client.post("/api/v1/me/support", headers=first, json={
            "id": str(uuid4()), "category": "fees", "subject": "Configured queue", "body": "Check category routing.",
        }).raise_for_status().json()
        routed_path = "/api/v1/me/support/" + routed["id"]
        assert client.get(routed_path, headers=approver).status_code == 200
        assert client.get(routed_path, headers=reviewer).status_code == 404
        assert client.get(routed_path, headers=remote).status_code == 404

        transferred = client.post("/api/v1/me/support", headers=first, json={
            "id": str(uuid4()), "category": "technical", "subject": "Transfer test", "body": "Check the responder.",
        }).raise_for_status().json()
        transfer_path = "/api/v1/me/support/" + transferred["id"]
        with_reviewer = client.get(transfer_path, headers=reviewer).status_code == 200
        original, recipient = (reviewer, approver) if with_reviewer else (approver, reviewer)
        candidates = client.get(transfer_path, headers=original).raise_for_status().json()["assignees"]
        assert len(candidates) == 1
        transfer = {"id": str(uuid4()), "action": "assigned", "assignee_id": candidates[0]["user_id"],
                    "detail": "Internal routing note"}
        assert client.post(transfer_path + "/actions", headers=first, json=transfer).status_code == 404
        assert client.post(transfer_path + "/actions", headers=remote, json=transfer).status_code == 404
        assert client.post(transfer_path + "/actions", headers=original,
                           json={**transfer, "assignee_id": str(uuid4())}).status_code == 422
        for _ in range(2):
            assert client.post(transfer_path + "/actions", headers=original, json=transfer).json()["reassigned"]
        assert client.get(transfer_path, headers=original).status_code == 404
        assert client.get(transfer_path, headers=recipient).raise_for_status().json()["messages"][0]["action"] == "assigned"
        assert client.get(transfer_path, headers=first).json()["messages"][0]["detail"] != transfer["detail"]

        announcement = {"id": str(uuid4()), "title": "Exam schedule reminder", "body": "Review the published schedule."}
        staff_announcements = "/api/v1/staff/announcements"
        assert client.post(staff_announcements, headers=reviewer, json=announcement).status_code == 204
        assert not client.get("/api/v1/me/announcements", headers=first).json()
        approval = staff_announcements + "/" + announcement["id"] + "/decision"
        assert client.put(approval, headers=approver, json={"approve": True, "note": "Verified for publication"}).status_code == 204
        assert client.get("/api/v1/me/announcements", headers=first).json()[0]["id"] == announcement["id"]
        outside_student = session(south, "CSE001")
        assert client.get("/api/v1/me/announcements", headers=outside_student).json() == []
        params = {"announcement_id": announcement["id"]}
        assert client.get("/api/v1/me/announcements", headers=first, params=params).json()[0]["id"] == announcement["id"]
        assert client.get("/api/v1/me/announcements", headers=outside_student, params=params).json() == []

        pdf_bytes = b"%PDF-1.4\n%%EOF\n"
        deadline = (datetime.now(ZoneInfo("UTC")) + timedelta(days=1)).isoformat()
        fees_url = "/api/v1/me/fees"
        fee_overview = client.get(fees_url, headers=first).raise_for_status().json()
        invoice = fee_overview["invoices"][0]
        assert fee_overview["total_paise"] == invoice["amount_paise"] and fee_overview["paid_paise"] == 0
        assert fee_overview["next_due_on"] == invoice["due_on"]
        structure = client.get(fees_url + "/structure", headers=first).raise_for_status()
        assert structure.headers["Cache-Control"] == "no-store"
        assert b"Fee structure and invoice schedule" in structure.content and b"First" in structure.content
        assert b"Second" not in structure.content and b"Services South" not in structure.content
        assert client.get(fees_url + "/structure").status_code == 401
        payment = str(uuid4())
        start = f"{fees_url}/invoices/{invoice['id']}/payments/{payment}?method=upi"
        assert client.put(start, headers=second).status_code == 404
        for _ in range(2):
            assert client.put(start, headers=first).status_code == 204
        receipt = f"{fees_url}/receipts/{payment}"
        assert client.get(receipt, headers=first).status_code == 404
        callback = f"{fees_url}/sandbox/{payment}"
        for _ in range(2):
            assert client.put(callback, headers=first, json={"settled": True}).status_code == 204
        assert client.put(callback, headers=first, json={"settled": False}).status_code == 409
        settled_overview = client.get(fees_url, headers=first).json()
        assert settled_overview["outstanding_paise"] == 0 and settled_overview["paid_paise"] == invoice["amount_paise"]
        assert settled_overview["next_due_on"] is None
        assert b"Sandbox receipt" in client.get(receipt, headers=first).raise_for_status().content
        assert client.get(receipt, headers=second).status_code == 404
        other_invoice = client.get(fees_url, headers=second).json()["invoices"][0]
        failed = str(uuid4())
        start_failed = f"{fees_url}/invoices/{other_invoice['id']}/payments/{failed}?method=card"
        assert client.put(start_failed, headers=second).status_code == 204
        assert client.put(f"{fees_url}/sandbox/{failed}", headers=second, json={"settled": False}).status_code == 204
        assert client.get(fees_url, headers=second).json()["outstanding_paise"] == other_invoice["amount_paise"]
        offline = str(uuid4())
        offline_path = f"{fees_url}/invoices/{other_invoice['id']}/payments/{offline}?method=bank_transfer"
        assert client.put(offline_path, headers=second, content=pdf_bytes).status_code == 204
        reconcile = f"/api/v1/staff/fees/offline/{offline}/decision"
        assert client.put(reconcile, headers=remote, json={"settled": True, "note": "Verified"}).status_code == 404
        assert client.put(reconcile, headers=reviewer, json={"settled": True, "note": "Verified"}).status_code == 204
        assert client.get(fees_url, headers=second).json()["outstanding_paise"] == 0

        document = str(uuid4())
        doc_path = "/api/v1/me/documents/" + document
        doc = {"comment": "Please issue a bonafide certificate", "attachment":
               {"filename": "proof.pdf", "data": base64.b64encode(pdf_bytes).decode()}}
        assert client.put(doc_path + "?kind=bonafide", headers=first, json={**doc, "attachment": {
            "filename": "proof.pdf", "data": base64.b64encode(b"invalid PDF").decode(),
        }}).status_code == 422
        assert client.put(doc_path + "?kind=bonafide", headers=first, json=doc).status_code == 204
        assert client.get(doc_path + "/download", headers=second).status_code == 404
        proof_path = f"/api/v1/staff/documents/{document}/attachment"
        assert client.get(proof_path, headers=remote).status_code == 404
        assert client.get(proof_path, headers=reviewer).content == pdf_bytes
        with owner.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM portal.legacy_download_audit WHERE record_id=:id"),
                                     {"id": document}) == 1
        issue_document = f"/api/v1/staff/documents/{document}/decision?decision=issued"
        assert client.put(issue_document, headers=remote, json=doc).status_code == 404
        assert client.put(issue_document, headers=reviewer, json=doc).status_code == 204
        assert client.put(issue_document, headers=reviewer, json=doc).status_code == 204
        with owner.connect() as connection:
            audit = connection.execute(text("SELECT before_status,after_status FROM portal.legacy_decision_audit WHERE record_id=:id"), {"id":document}).one()
            assert audit.before_status == "pending" and audit.after_status == "issued"
        events = client.get("/api/v1/me/notifications", headers=first).raise_for_status().json()
        for kind, record in (("payment_outcome", payment), ("document_decision", document)):
            event, = [item for item in events if item["kind"] == kind and item["record_id"] == record]
            assert event["read_at"] is None
        assert client.get(doc_path + "/download?issued=true", headers=first).content == pdf_bytes
        assert client.get(doc_path + "/download?issued=true", headers=second).status_code == 404
        assert client.get(doc_path + "/download?issued=true", headers=outside_student).status_code == 404

        quiz_id = str(uuid4())
        author_path = "/api/v1/staff/quizzes/" + quiz_id
        quiz = {"offering_id": course["id"], "title": "New draft quiz", "due_at": deadline,
                "duration_minutes": 5, "attempt_limit": 2,
                "questions": [{"prompt": "How many nodes?", "choices": ["One", "Two"], "answer": 2}]}
        assert client.put(author_path, headers=remote, json=quiz).status_code == 404
        assert client.put(author_path, headers=reviewer, json=quiz).status_code == 204
        assert all(item["id"] != quiz_id for item in client.get("/api/v1/me/quizzes", headers=first).json())
        assert any(item["id"] == quiz_id for item in client.get("/api/v1/staff/assessments", headers=reviewer).json()["quizzes"])
        assert client.put(author_path + "/publish", headers=reviewer).status_code == 204
        assert client.put(author_path, headers=reviewer, json=quiz).status_code == 409
        attempt = client.post("/api/v1/me/quizzes/" + quiz_id + "/attempts", headers=first).raise_for_status().json()
        assert "answer" not in attempt["questions"][0]
        assignment = client.get("/api/v1/me/assignments", headers=first).json()[0]
        policy = f"/api/v1/staff/assignments/{assignment['id']}/policy"
        assert client.put(policy, headers=reviewer, json={"attempt_limit": 1}).status_code == 204
        submit = f"/api/v1/me/assignments/{assignment['id']}/submission"
        assert client.put(submit, headers=first, params={"filename": "first.pdf"}, content=pdf_bytes).status_code == 200
        assert client.put(submit, headers=first, params={"filename": "second.pdf"}, content=pdf_bytes).status_code == 409


def test_account_recovery_expiration_reuse_and_setup(portal, tmp_path, monkeypatch):
    _, runtime, owner, _, password = portal
    slug = f"test-recover-{secrets.token_hex(4)}"
    seed_demo(owner, password, ((slug, "Recovery North", ("First",)),))
    monkeypatch.setenv("PORTAL_DEMO_RECOVERY_DIRECTORY", str(tmp_path))
    with TestClient(create_app(runtime.url.render_as_string(hide_password=False),
                               secrets.token_urlsafe(48), demo_enabled=True)) as client:
        account = {"institution": slug, "identifier": "CSE001"}
        login_url = "/api/v1/auth/login"
        recovery_url = "/api/v1/auth/recovery"
        token = client.post(login_url, json={**account, "password": password}).raise_for_status().json()
        with owner.begin() as connection:
            connection.execute(text("""
                UPDATE portal.users u SET must_change_password = true FROM portal.student_logins l
                JOIN portal.institutions i ON i.id = l.institution_id
                WHERE i.slug = :slug AND l.identifier = 'cse001' AND u.id = l.user_id
            """), {"slug": slug})
        assert client.get("/api/v1/auth/setup", headers=bearer(token)).json()["must_change_password"]
        assert client.get("/api/v1/me/dashboard", headers=bearer(token)).status_code == 403
        for current, proposed in ((password, "short"), ("incorrect", "new-first-login-password")):
            assert client.put("/api/v1/auth/password", headers=bearer(token), json={
                "current_password": current, "password": proposed,
            }).status_code == 422
        assert client.put("/api/v1/auth/password", headers=bearer(token), json={
            "current_password": password, "password": "new-first-login-password",
        }).status_code == 204
        assert client.get("/api/v1/me/dashboard", headers=bearer(token)).status_code == 401
        assert client.post(login_url, json={**account, "password": "new-first-login-password"}).status_code == 200

        challenge = client.post(recovery_url, json=account).raise_for_status().json()["challenge"]
        code = (tmp_path / (challenge + ".txt")).read_text().strip()
        reset = {"challenge": challenge, "code": code, "password": "reset-password-for-testing"}
        with owner.begin() as connection:
            connection.execute(text("UPDATE portal.password_recovery SET expires_at = now() WHERE id = :id"), {"id": challenge})
        assert client.post(recovery_url + "/reset", json=reset).status_code == 422
        challenge = client.post(recovery_url, json=account).raise_for_status().json()["challenge"]
        code = (tmp_path / (challenge + ".txt")).read_text().strip()
        reset.update(challenge=challenge, code=code)
        wrong = f"{(int(code) + 1) % 1000000:06d}"
        assert client.post(recovery_url + "/reset", json={**reset, "code": wrong}).status_code == 422
        assert client.post(recovery_url + "/reset", json=reset).status_code == 204
        assert client.post(recovery_url + "/reset", json=reset).status_code == 422
        seed_demo(owner, password, ((slug, "Recovery North", ("First",)),))
        assert client.post(login_url, json={**account, "password": password}).status_code == 401
        new_login = client.post(login_url, json={**account, "password": reset["password"]}).raise_for_status().json()
        headers = bearer(new_login)
        assert client.patch("/api/v1/me/profile", headers=headers, json={"email_notifications": True}).raise_for_status().json()["email_notifications"]


def test_faculty_publication_gradebook_and_notification_isolation(portal):
    _, runtime, owner, _, password = portal
    north = "test-publish-" + secrets.token_hex(4)
    south = north + "-south"
    seed_demo(owner, password, ((north, "Publish North", ("Learner One", "Learner Two")),
                                (south, "Publish South", ("Learner Three",))))
    with TestClient(create_app(runtime.url.render_as_string(hide_password=False),
                               secrets.token_urlsafe(48), demo_enabled=True)) as client:
        def login(campus, identifier):
            return bearer(client.post("/api/v1/auth/login", json={
                "institution": campus, "identifier": identifier, "password": password,
            }).raise_for_status().json())

        faculty = login(north, "demo-reviewer")
        remote_faculty = login(south, "demo-reviewer")
        first, second, remote = login(north, "CSE001"), login(north, "CSE002"), login(south, "CSE001")
        offering = client.get("/api/v1/staff/assessments", headers=faculty).raise_for_status().json()["courses"][0]["id"]
        assignment_id = str(uuid4())
        staff = f"/api/v1/staff/assignments/{assignment_id}"
        student = f"/api/v1/me/assignments/{assignment_id}"
        grades_path = f"/api/v1/me/courses/{offering}/grades"
        draft = {"offering_id": offering, "title": "Publication test", "instructions": "Upload a PDF.",
                 "due_at": (datetime.now(ZoneInfo("UTC")) + timedelta(days=2)).isoformat(),
                 "maximum_marks": 20, "file_types": ["pdf"]}
        assert client.put(staff + "/draft", headers=first, json=draft).status_code == 404
        assert client.put(staff + "/draft", headers=remote_faculty, json=draft).status_code == 404
        assert client.put(staff + "/draft", headers=faculty, json=draft).status_code == 204
        assert client.get(student, headers=first).status_code == 404
        assert client.get(grades_path, headers=remote).status_code == 404
        for _ in range(2):
            assert client.put(staff + "/publish", headers=faculty).status_code == 204
        assert client.get(student, headers=first).raise_for_status().json()["status"] == "Pending"
        assert client.put(staff + "/draft", headers=faculty, json=draft).status_code == 409
        submitted = client.post(student + "/submission", headers=first, json={"attachment": {
            "filename": "work.pdf", "data": base64.b64encode(b"%PDF-1.4\n%%EOF\n").decode(),
        }}).raise_for_status().json()
        review = "/api/v1/staff/assignment-reviews/" + submitted["receipt_id"]
        assert client.post(review, headers=faculty, json={
            "state": "Under review", "feedback": "Private draft comment",
        }).status_code < 300
        assert client.get(student, headers=first).json()["feedback"] is None
        assert client.post(review, headers=faculty, json={
            "state": "Graded", "score": 16, "feedback": "Published comment",
        }).status_code < 300

        def row(headers):
            return next(item for item in client.get(grades_path, headers=headers).raise_for_status().json()["assignments"]
                        if item["id"] == assignment_id)
        assert row(first)["score"] == 16 and row(first)["feedback"] == "Published comment"
        assert row(second)["score"] is None and row(second)["feedback"] is None
        inbox = client.get("/api/v1/me/notifications", headers=first).raise_for_status().json()
        assert sum(item["kind"] == "assignment_published" and item["assignment_id"] == assignment_id for item in inbox) == 1
        feedback = next(item for item in inbox if item["kind"] == "assignment_feedback")
        mark_read = "/api/v1/me/notifications/" + feedback["id"] + "/read"
        assert client.put(mark_read, headers=second).status_code == 404
        assert client.put(mark_read, headers=first).status_code == 204

        with owner.begin() as connection:
            session_id = str(connection.scalar(text("""
                INSERT INTO portal.class_sessions (institution_id,offering_id,reference,title,starts_at,ends_at,published)
                SELECT institution_id,id,'WORKFLOW-TEST','Workflow class', now()-interval '2 hours',
                       now()-interval '1 hour', true FROM portal.course_offerings WHERE id=:id RETURNING id
            """), {"id": offering}))
        path = "/api/v1/staff/attendance-drafts"
        roster = client.get(path, headers=faculty, params={"session_id": session_id}).raise_for_status().json()[0]["roster"]
        assert len(roster) == 2
        assert client.get(path, headers=first, params={"session_id": session_id}).status_code == 404
        assert client.get(path, headers=remote_faculty, params={"session_id": session_id}).status_code == 404
        publish = f"{path}/{session_id}/publish"
        assert client.put(publish, headers=faculty).status_code == 422
        mark = {"status": "present", "credit": "1"}
        for member in roster:
            mark_path = f"{path}/{session_id}/marks/{member['student_id']}"
            assert client.put(mark_path, headers=faculty, json=mark).status_code == 204
        history = "/api/v1/me/attendance/history"
        assert client.get(history, headers=first, params={"session_id": session_id}).json() == []
        for _ in range(2):
            assert client.put(publish, headers=faculty).status_code == 204
        assert client.put(mark_path, headers=faculty, json=mark).status_code == 409
        assert client.get(history, headers=first, params={"session_id": session_id}).json()[0]["status"] == "present"
        assert client.get(history, headers=remote, params={"session_id": session_id}).json() == []
        inbox = client.get("/api/v1/me/notifications", headers=first).json()
        assert sum(item["kind"] == "attendance_published" and item["record_id"] == session_id for item in inbox) == 1


def test_original_ui_bootstrap_reuses_scoped_services_without_cross_tenant_cache(portal):
    _, runtime, owner, _, password = portal
    prefix = "bootstrap-" + secrets.token_hex(4)
    seed_demo(owner, password, ((prefix, "Synthetic dashboard", ("First", "Second")),
                                (prefix + "-other", "Other dashboard", ("Other",))))
    with TestClient(create_app(runtime.url.render_as_string(hide_password=False), secrets.token_urlsafe(48), demo_enabled=True)) as client:
        path = "/api/v1/me/ui-bootstrap?anchor=2026-12-10"
        assert client.get(path).status_code == 401
        projections = []
        for institution in (prefix, prefix + "-other"):
            tokens = client.post("/api/v1/auth/login", json={"institution": institution,"identifier": "CSE001","password": password}).raise_for_status().json()
            headers = bearer(tokens)
            response = client.get(path, headers=headers).raise_for_status()
            assert response.headers["cache-control"] == "no-store"
            data = response.json()
            assert "/me/notifications" in data  # The shared layout must not need an extra inbox request.
            # Every bundled projection must have exactly the same scoped contents as its normal API.
            for key, value in data.items():
                assert value == client.get("/api/v1" + key, headers=headers).raise_for_status().json(), key
            projections.append(data)
            assert client.get(path.replace("2026-12-10", "0001-01-01"), headers=headers).status_code == 422
        first_courses = {row["id"] for row in projections[0]["/me/courses"]}
        assert first_courses and first_courses.isdisjoint({row["id"] for row in projections[1]["/me/courses"]})
