import base64
import os
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import create_app
from scripts.seed_demo import seed
from scripts.run_mentor_worker import APPLICANT_BODY, APPLICANT_SUBJECT, demo_delivery, run_applicant_updates
from scripts.seed_staff_demo import add_staff


def test_admissions_offer_payment_and_enrollment_share_student_records(tmp_path):
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    campus = "admissions-" + secrets.token_hex(4)
    foreign = campus + "-outside"
    seed(owner, password, ((campus, "Test Admissions College", ("Existing Student",)),
                           (foreign, "Outside Test College", ("Outside Student",))))
    with owner.begin() as connection:
        campus_id, program = connection.execute(text("""
            SELECT i.id,p.id FROM portal.institutions i JOIN portal.programs p ON p.institution_id=i.id
            WHERE i.slug=:slug ORDER BY p.id LIMIT 1
        """), {"slug": campus}).one()
        foreign_id = connection.scalar(text("SELECT id FROM portal.institutions WHERE slug=:slug"), {"slug": foreign})
        offering, department = connection.execute(text("""
            SELECT o.id,c.department_id FROM portal.course_offerings o
            JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
            WHERE o.institution_id=:campus AND o.published ORDER BY o.id LIMIT 1
        """), {"campus": campus_id}).one()
        counselor_id = add_staff(connection, campus_id, "counselor", "Counselor", password, ("admissions","management"))
        add_staff(connection, campus_id, "other", "Other Counselor", password, ("admissions",))
        add_staff(connection, campus_id, "manager", "Manager", password, ("management",))
        add_staff(connection, campus_id, "finance", "Accountant", password, ("finance",))
        coordinator = add_staff(connection, campus_id, "coordinator", "Coordinator", password, ("academic_coordinator",))
        add_staff(connection, foreign_id, "manager", "Outside Manager", password, ("management",))
        connection.execute(text("""
            INSERT INTO portal.staff_department_scope(institution_id,user_id,binding_id,department_id)
            SELECT institution_id,user_id,id,:department FROM portal.staff_role_bindings
              WHERE (institution_id,user_id,role)=(:campus,:user,'academic_coordinator')
        """), {"campus": campus_id, "user": coordinator, "department": department})

    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secrets.token_urlsafe(48),
                               demo_enabled=True)) as client:
        def select(user, role, institution=campus):
            session = client.post("/api/v1/staff/auth/login", json={
                "institution": institution, "identifier": user, "password": password,
            }).raise_for_status().json()["access_token"]
            headers = {"Authorization": f"Bearer {session}"}
            roles = client.get("/api/v1/staff/workspace", headers=headers).raise_for_status().json()["roles"]
            binding = next(row["id"] for row in roles if row["code"] == role)
            access = client.put("/api/v1/staff/workspace/role", headers=headers,
                                json={"binding_id": binding}).raise_for_status().json()["access_token"]
            return {"Authorization": f"Bearer {access}"}

        counselor = select("counselor","admissions")
        other = select("other","admissions")
        manager = select("manager","management")
        self_manager = select("counselor","management")
        outsider = select("manager","management",foreign)
        finance = select("finance","finance")
        coordinator_headers = select("coordinator","academic_coordinator")
        base = "/api/v1/staff/admissions"
        counselors = client.get(base + "/counselors", headers=manager).raise_for_status().json()
        assert str(counselor_id) in {row["id"] for row in counselors}
        assert client.get(base + "/counselors", headers=counselor).status_code == 403
        assert client.get(base + "/counselors", headers=outsider).json() == []
        course_plan = f"/api/v1/staff/admission-programs/{program}/offerings"
        plans = client.get(course_plan, headers=coordinator_headers).raise_for_status().json()
        assert any(row["offering_id"] == str(offering) and not row["enabled"] for row in plans)
        assert client.get(course_plan, headers=manager).status_code == 403
        assert client.get(f"/api/v1/staff/admission-programs/{uuid4()}/offerings",
                          headers=coordinator_headers).json() == []
        admission_id = str(uuid4())
        path = f"{base}/{admission_id}"
        public = f"/api/v1/admissions/{admission_id}"
        body = {"id": admission_id, "program_id": str(program), "full_name": "Synthetic Applicant",
                "email": "Applicant@example.test", "source": "Campus inquiry"}
        assert client.post(base, headers=counselor, json=body).status_code == 204
        assert client.post(base, headers=counselor, json=body).status_code == 204
        assert client.post(base, headers=counselor, json={**body, "id": str(uuid4())}).status_code == 409
        assert client.get(base, headers=other).json() == []
        assert client.get(base, headers=outsider).json() == []
        assert client.get(base, headers=finance).json() == []
        assert client.put(path + "/stage", headers=outsider,
                          json={"stage": "selected", "note": "Outside"}).status_code == 404

        def move(stage, headers=counselor, expected=204):
            result = client.put(path + "/stage", headers=headers, json={"stage": stage, "note": "Synthetic review"})
            assert result.status_code == expected, result.text

        move("applied", expected=409)
        for stage in ("contacted","counseled","applied"):
            move(stage)
        move("documents_verified", expected=409)
        files = {"attachment": {"filename": "proof.pdf",
                                 "data": base64.b64encode(b"%PDF-1.4\n%%EOF\n").decode()}}
        assert client.put(path+f"/documents/{uuid4()}?kind=identity", json={}, headers=counselor).status_code == 422
        for kind in ("identity","prior_marksheet"):
            document = path + f"/documents/{uuid4()}"
            assert client.put(document, params={"kind": kind}, json=files, headers=counselor).status_code == 204
            assert client.get(document, headers=other).status_code == 404
            assert client.get(document, headers=counselor).content.startswith(b"%PDF")
            assert client.put(document+"/review", json={"state":"verified"}, headers=counselor).status_code == 204
        move("documents_verified")
        starts = datetime.now(UTC) + timedelta(hours=1)
        detail = {"starts_at": starts.isoformat(), "ends_at": (starts+timedelta(minutes=30)).isoformat(),
                  "location": "Synthetic Room"}
        interview = path+"/interview"
        assert client.put(interview,headers=other,json=detail).status_code == 404
        assert client.put(interview,headers=counselor,json=detail).status_code == 204
        assert client.put(interview,headers=counselor,json={**detail,"location":"New synthetic room"}).status_code == 204
        assert client.get(interview,headers=manager).json()["location"] == "New synthetic room"
        assert client.get(interview,headers=outsider).json() is None
        from scripts.run_admission_calendar import SyntheticCalendar, run as sync_calendar
        provider = SyntheticCalendar(tmp_path / "calendar")
        assert sync_calendar(owner, foreign, provider, synthetic=True) == 0
        assert sync_calendar(owner, campus, provider, synthetic=True) == 1
        assert sync_calendar(owner, campus, provider, synthetic=True) == 0
        [synced_file] = list((tmp_path / "calendar").glob("*.ics"))
        assert synced_file.read_text().count("BEGIN:VEVENT") == 1
        sync_status = client.get(path + "/calendar-status", headers=counselor).raise_for_status().json()
        assert sync_status["synced_sequence"] == 1 and sync_status["delivered_at"]
        assert client.get(path + "/calendar-status", headers=other).status_code == 404
        assert client.get(path + "/calendar-status", headers=outsider).status_code == 404
        # A revised interview updates its existing calendar resource.
        revised = {**detail, "location": "Third synthetic room"}
        assert client.put(interview, headers=counselor, json=revised).status_code == 204
        assert sync_calendar(owner, campus, provider, synthetic=True) == 1
        assert len(list((tmp_path / "calendar").glob("*.ics"))) == 1
        assert "Third synthetic room" in synced_file.read_text()
        # Preserve the baseline calendar assertions below.
        assert client.put(interview, headers=counselor, json={**detail, "location": "New synthetic room"}).status_code == 204
        assert sync_calendar(owner, campus, provider, synthetic=True) == 1
        calendar = client.get(interview+".ics",headers=counselor).raise_for_status()
        assert "BEGIN:VCALENDAR" in calendar.text and "LOCATION:New synthetic room" in calendar.text
        assert "SEQUENCE:3" in calendar.text
        assert client.put(interview,headers=counselor,json={**detail,"location":"New synthetic room"}).status_code == 204
        assert client.get(interview+".ics",headers=counselor).content == calendar.content
        assert client.get(interview+".ics",headers=outsider).status_code == 404
        code_path = path + "/status-code"
        assert client.put(code_path,headers=other).status_code == 404
        earlier_code = client.put(code_path,headers=counselor).raise_for_status().json()["token"]
        status_code = client.put(code_path,headers=counselor).raise_for_status().json()["token"]
        assert client.post(public+"/status", json={"token":earlier_code}).status_code == 404
        public_status = client.post(public+"/status", json={"token":status_code}).raise_for_status().json()
        assert public_status["stage"] == "documents_verified" and public_status["interview_location"] == "New synthetic room"
        assert "email" not in public_status
        move("interviewed")
        move("selected", self_manager, 409)
        move("selected", manager)
        offer = client.put(path+"/offer", headers=counselor, json={"roll_number":"ADM-001","fee_paise":9500})
        assert offer.status_code == 200
        token = offer.json()["token"]
        assert client.get(path+"/offer.pdf",headers=outsider).status_code == 404
        letter = client.get(path+"/offer.pdf",headers=counselor).raise_for_status()
        assert letter.content.startswith(b"%PDF") and b"Admission Offer" in letter.content
        assert token.encode() not in letter.content
        assert client.post(public+"/accept", json={"token":secrets.token_urlsafe(32)}).status_code == 404
        assert client.post(public+"/accept", json={"token":token}).status_code == 204
        assert client.post(public+"/accept", json={"token":token}).status_code == 404
        [entry] = client.get(base, headers=finance).json()
        assert entry["stage"] == "accepted" and entry["fees_due_paise"] == 9500 and entry["email"] is None
        assert client.put(path+"/enrollment", headers=counselor).status_code == 409

        adjustment = str(uuid4())
        assert client.post("/api/v1/staff/finance/adjustments", headers=finance, json={
            "id":adjustment,"invoice_id":entry["invoice_id"],"kind":"concession",
            "amount_paise":1500,"reason":"Synthetic admission scholarship"}).status_code == 204
        assert client.put(f"/api/v1/staff/finance/adjustments/{adjustment}/decision", headers=manager,
                          json={"outcome":"approved","reason":"Synthetic independent approval"}).status_code == 204
        assert client.get(base, headers=finance).json()[0]["fees_due_paise"] == 8000

        payment = str(uuid4())
        assert client.put(path+f"/transfers/{payment}", headers=counselor, json=files).status_code == 403
        assert client.put(path+f"/transfers/{payment}", headers=finance, json=files).status_code == 204
        assert client.put(path+f"/transfers/{payment}", headers=finance, json=files).status_code == 204
        assert client.get("/api/v1/staff/fees/offline", headers=finance).json()[0]["amount_paise"] == 8000
        assert client.put(f"/api/v1/staff/fees/offline/{payment}/decision", headers=finance,
                          json={"settled":True,"note":"Synthetic bank transfer"}).status_code == 204
        assert client.put(path+"/enrollment", headers=counselor).status_code == 409
        readiness = client.get(path + "/readiness", headers=counselor).raise_for_status().json()
        assert readiness["payment_settled"] and readiness["published_courses"] == 0 and not readiness["can_enroll"]
        assert client.get(path + "/readiness", headers=other).status_code == 404
        assert client.get(path + "/readiness", headers=outsider).status_code == 404
        assert "Academic Coordination" in client.put(path + "/enrollment", headers=counselor).json()["detail"]
        plan = f"/api/v1/staff/admission-programs/{program}/offerings/{offering}"
        assert client.put(plan, headers=manager, json={"enabled":True}).status_code == 403
        assert client.put(plan, headers=coordinator_headers, json={"enabled":True}).status_code == 204
        assert client.get(path + "/readiness", headers=counselor).json()["can_enroll"]
        assert next(row for row in client.get(course_plan, headers=coordinator_headers).json()
                    if row["offering_id"] == str(offering))["enabled"]
        first = client.put(path+"/enrollment", headers=counselor).raise_for_status().json()["token"]
        activation = client.put(path+"/enrollment", headers=counselor).raise_for_status().json()["token"]
        new_password = secrets.token_urlsafe(24)
        credentials = {"institution":campus,"identifier":"adm-001","password":new_password}
        assert client.post("/api/v1/auth/login", json=credentials).status_code == 401
        assert client.post(public+"/claim", json={"token":first,"password":new_password}).status_code == 404
        assert client.post(public+"/claim", json={"token":activation,"password":new_password}).status_code == 204
        assert client.post(public+"/claim", json={"token":activation,"password":new_password}).status_code == 404
        assert client.put(path+"/enrollment", headers=counselor).status_code == 409
        signed_in = client.post("/api/v1/auth/login", json=credentials).raise_for_status().json()
        student_headers = {"Authorization":f"Bearer {signed_in['access_token']}"}
        profile = client.get("/api/v1/me/profile", headers=student_headers).raise_for_status().json()
        assert profile["name"] == "Synthetic Applicant"
        assert client.get(f"/api/v1/me/courses/{offering}", headers=student_headers).status_code == 200
        [entry] = client.get(base, headers=manager).raise_for_status().json()
        assert entry["stage"] == "enrolled" and entry["fees_due_paise"] == 0 and entry["claimed"]
        assert entry["id"] == admission_id
        assert client.post(public+"/status", json={"token":status_code}).json()["stage"] == "enrolled"
        audit = client.get("/api/v1/staff/audit", headers=manager).raise_for_status().json()
        assert sum(row["module"]=="admissions" and row["action"]=="enroll" for row in audit) == 1
        assert sum(row["action"]=="download_offer" for row in audit) == 1
        assert sum(row["after_state"]=="application_document" for row in audit) == 2
        assert sum(row["after_state"]=="interview_calendar" for row in audit) == 2

        route = base + f"/public-routes/{program}"
        public_base = "/api/v1/public/admissions/"
        settings = {"enabled":True,"counselor_id":str(counselor_id)}
        assert client.put(route,headers=outsider,json=settings).status_code == 404
        assert client.put(route,headers=manager,json=settings).status_code == 204
        assert client.get(public_base+campus+"/programs").json()[0]["id"] == str(program)
        assert client.get(public_base+foreign+"/programs").json() == []
        inquiry = {"id":str(uuid4()),"program_id":str(program),"full_name":"New inquiry","email":"inquiry@example.test"}
        assert client.post(public_base+foreign+"/inquiries",json=inquiry).status_code == 404
        for _ in range(2):
            assert client.post(public_base+campus+"/inquiries",json=inquiry).status_code == 202
        entries = client.get(base,headers=counselor).json()
        assert sum(row["source"]=="website" and row["stage"]=="inquiry" for row in entries) == 1
        assert client.put(route,headers=manager,json={"enabled":False}).status_code == 204
        assert client.get(public_base+campus+"/programs").json() == []

        communications = path + "/communications"
        log = {"id":str(uuid4()),"method":"phone","details":"Confirmed general availability"}
        assert client.post(communications,headers=outsider,json=log).status_code == 403
        assert client.post(communications,headers=other,json=log).status_code == 404
        for _ in range(2):
            assert client.post(communications,headers=counselor,json=log).status_code == 204
        assert client.get(communications,headers=outsider).json() == []
        queued = client.get(communications,headers=manager).raise_for_status().json()
        assert sum(row["kind"]=="manual" for row in queued) == 1
        assert sum(row["kind"]=="interview" for row in queued) == 4
        assert any(row["kind"]=="stage" and row["note"]=="enrolled" for row in queued)
        def fail(*args):
            raise OSError("Synthetic failure")
        assert run_applicant_updates(owner,fail,synthetic=True) == 0
        retrying = client.get(communications,headers=manager).json()
        assert all(row["status"]=="retrying" for row in retrying if row["kind"]!="manual")
        with owner.begin() as connection:
            connection.execute(text("UPDATE portal.admission_communications SET retry_at=now() WHERE institution_id=:id"),
                               {"id":campus_id})
        deliver = demo_delivery(tmp_path,subject=APPLICANT_SUBJECT,body=APPLICANT_BODY)
        assert run_applicant_updates(owner,deliver,synthetic=True) >= 1
        assert run_applicant_updates(owner,deliver,synthetic=True) == 0
        assert all("Application ID" not in entry.read_text() for entry in tmp_path.glob("*.eml"))
        delivered = client.get(communications,headers=manager).json()
        assert all(row["status"]=="delivered" for row in delivered if row["kind"]!="manual")

    owner.dispose()
