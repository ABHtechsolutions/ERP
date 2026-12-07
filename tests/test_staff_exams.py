import os
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import create_app
from scripts.seed_demo import seed
from scripts.seed_staff_demo import add_staff


def test_exam_schedule_eligibility_and_hall_ticket_lifecycle():
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    campus = "exam-admin-" + secrets.token_hex(4)
    remote = campus + "-remote"
    seed(owner, password, ((campus, "Exam College", ("Learner One", "Learner Two")),
                           (remote, "Outside College", ("Other Learner",))))
    with owner.begin() as connection:
        offering, institution, dept = connection.execute(text("""
            SELECT o.id,i.id,c.department_id FROM portal.institutions i
            JOIN portal.course_offerings o ON o.institution_id=i.id
            JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
            WHERE i.slug=:campus AND o.published ORDER BY c.code LIMIT 1
        """), {"campus": campus}).one()
        foreign = connection.scalar(text("SELECT id FROM portal.institutions WHERE slug=:campus"), {"campus": remote})
        exam_staff = add_staff(connection,institution,"exam-staff","Exam Officer",password,("exam_cell","professor"))
        add_staff(connection,foreign,"exam-staff","Outside Officer",password,("exam_cell",))
        connection.execute(text("""
            INSERT INTO portal.student_logins(institution_id,user_id,identifier) VALUES(:campus,:user,'legacy-officer')
        """), {"campus":institution,"user":exam_staff})
        connection.execute(text("""
            INSERT INTO portal.student_service_staff(institution_id,user_id,permission) VALUES(:campus,:user,'exam')
        """), {"campus":institution,"user":exam_staff})
        connection.execute(text("""
            INSERT INTO portal.staff_department_scope(institution_id,user_id,binding_id,department_id)
            SELECT institution_id,user_id,id,:dept FROM portal.staff_role_bindings
            WHERE (institution_id,user_id,role)=(:campus,:user,'exam_cell')
        """), {"dept":dept,"campus":institution,"user":exam_staff})

    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"],secrets.token_urlsafe(48),demo_enabled=True)) as client:
        def login(location, identifier, role=None):
            base = "/api/v1/staff/auth" if role else "/api/v1/auth"
            token = client.post(base+"/login",json={"institution":location,"identifier":identifier,
                                                       "password":password}).raise_for_status().json()["access_token"]
            headers = {"Authorization":f"Bearer {token}"}
            if role:
                roles = client.get("/api/v1/staff/workspace",headers=headers).raise_for_status().json()["roles"]
                binding = next(r["id"] for r in roles if r["code"]==role)
                selected = client.put("/api/v1/staff/workspace/role",headers=headers,
                                      json={"binding_id":binding}).raise_for_status().json()["access_token"]
                headers = {"Authorization":f"Bearer {selected}"}
            return headers

        officer = login(campus,"exam-staff","exam_cell")
        wrong_role = login(campus,"exam-staff","professor")
        outside = login(remote,"exam-staff","exam_cell")
        student = login(campus,"CSE001")
        other_student = login(campus,"CSE002")
        legacy = login(campus,"legacy-officer")
        assert client.get("/api/v1/staff/hall-tickets/eligible",headers=legacy).status_code==403
        assert client.get("/api/v1/staff/exam-cell/offerings",headers=outside).json()==[]
        exam_id = str(uuid4())
        prefix = f"/api/v1/staff/exam-cell/offerings/{offering}/exams"
        exam = prefix+"/"+exam_id
        starts = datetime.now(UTC)+timedelta(days=45)
        ends = starts+timedelta(hours=2)
        draft = {"title":"Synthetic exam","starts_at":starts.isoformat(),
                 "ends_at":ends.isoformat(),"room":"H-402"}
        assert client.put(exam,json=draft,headers=outside).status_code==404
        assert client.put(exam,json=draft,headers=wrong_role).status_code==403
        assert client.put(exam,json=draft,headers=officer).status_code==204
        assert exam_id not in {r["id"] for r in client.get("/api/v1/me/exams",headers=student).json()}
        published = {**draft,"published":True}
        assert client.put(exam,json=published,headers=officer).status_code==204
        assert client.put(prefix+"/"+str(uuid4()),json=published,headers=officer).status_code==409
        roster_path = f"/api/v1/staff/exam-cell/exams/{exam_id}/roster"
        rows = client.get(roster_path,headers=officer).raise_for_status().json()
        learner = next(r for r in rows if r["roll_number"]=="CSE001")
        assert learner["eligibility"]=="pending"
        assert client.get(roster_path,headers=outside).json()==[]
        eligibility = f"/api/v1/staff/exam-cell/exams/{exam_id}/eligibility/{learner['user_id']}"
        issue = f"/api/v1/staff/exam-cell/exams/{exam_id}/hall-tickets/{learner['user_id']}"
        download = f"/api/v1/me/exams/{exam_id}/hall-ticket"
        assert client.put(issue,headers=officer).status_code==404
        decision = {"eligibility":"eligible","reason":"Synthetic exam eligibility"}
        assert client.put(eligibility,json=decision,headers=outside).status_code==404
        assert client.put(eligibility,json=decision,headers=officer).status_code==204
        assert client.put(issue,headers=officer).status_code==204
        assert client.put(issue,headers=officer).status_code==204
        assert client.get(download,headers=other_student).status_code==404
        first_pdf = client.get(download,headers=student).raise_for_status().content
        assert first_pdf.startswith(b"%PDF")
        notices = client.get("/api/v1/me/notifications",headers=student).raise_for_status().json()
        assert sum(n["kind"]=="hall_ticket_ready" and n["record_id"]==exam_id for n in notices)==1
        moved = {**published,"starts_at":(starts+timedelta(days=1)).isoformat(),
                 "ends_at":(ends+timedelta(days=1)).isoformat()}
        assert client.put(exam,json=moved,headers=officer).status_code==204
        assert client.get(download,headers=student).status_code==404
        assert client.put(issue,headers=officer).status_code==204
        assert client.get(download,headers=student).raise_for_status().content!=first_pdf
        assert client.put(eligibility,json={**decision,"eligibility":"ineligible"},headers=officer).status_code==204
        assert client.get(download,headers=student).status_code==404
        assert client.put(eligibility,json=decision,headers=officer).status_code==204
        assert client.put(issue,headers=officer).status_code==204
        assert client.put(exam,json={**moved,"status":"cancelled"},headers=officer).status_code==204
        assert client.get(download,headers=student).status_code==404
        assert client.put(issue,headers=officer).status_code==404
    with owner.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM portal.hall_ticket_history WHERE exam_id=:id"),
                                 {"id":exam_id})==2
    runtime = create_engine(os.environ["PORTAL_TEST_RUNTIME_URL"])
    with runtime.connect() as connection:
        assert not connection.scalar(text("""
            SELECT has_column_privilege(current_user,'portal.exam_registrations','eligibility_note','SELECT')
        """))
    runtime.dispose()
    owner.dispose()
