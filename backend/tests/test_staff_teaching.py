import csv
import os
import secrets
from io import BytesIO, StringIO
from uuid import uuid4

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine, text

from app.main import create_app
from scripts.seed_demo import seed
from scripts.seed_staff_demo import add_staff


def test_curriculum_attendance_and_course_discussions():
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    campus = "teaching-" + secrets.token_hex(4)
    seed(owner,password,((campus,"Teaching College",("Student One","Student Two")),))
    with owner.begin() as connection:
        offering, institution, dept = connection.execute(text("""
            SELECT o.id,i.id,c.department_id FROM portal.institutions i JOIN portal.course_offerings o ON o.institution_id=i.id
            JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
            WHERE i.slug=:campus AND o.published ORDER BY c.code LIMIT 1
        """), {"campus":campus}).one()
        reviewer = add_staff(connection,institution,"head","Head",password,("hod",))
        faculty = add_staff(connection,institution,"teacher","Teacher",password,("professor","hod"))
        add_staff(connection,institution,"other","Other Teacher",password,("professor",))
        add_staff(connection,institution,"manager","Manager",password,("management",))
        connection.execute(text("""
            INSERT INTO portal.staff_department_scope
              SELECT institution_id,user_id,id,:dept FROM portal.staff_role_bindings
              WHERE institution_id=:campus AND user_id IN (:reviewer,:faculty) AND role='hod'
        """), {"dept":dept,"campus":institution,"reviewer":reviewer,"faculty":faculty})
        connection.execute(text("""
            INSERT INTO portal.staff_offering_scope
              SELECT institution_id,user_id,id,:offering FROM portal.staff_role_bindings
              WHERE institution_id=:campus AND user_id=:faculty AND role='professor'
        """), {"offering":offering,"campus":institution,"faculty":faculty})

        connection.execute(text("""
            INSERT INTO portal.programs(institution_id,code,name) VALUES(:campus,'=1+1','Synthetic formula label')
        """), {"campus": institution})
        connection.execute(text("""
            INSERT INTO portal.admissions(institution_id,id,counselor_id,program_id,full_name,email,source)
            SELECT :campus,:id,:counselor,program_id,'Synthetic Applicant','analytics@example.test','walk-in'
            FROM portal.students WHERE institution_id=:campus AND roll_number='CSE001'
        """), {"campus": institution, "id": uuid4(), "counselor": faculty})

        mentor_user = add_staff(connection, institution, "mentor", "Mentor", password, ("mentor",))
        pupil, student_id = connection.execute(text("""
            SELECT user_id,id FROM portal.students WHERE institution_id=:campus AND roll_number='CSE002'
        """), {"campus": institution}).one()
        scope = {"campus": institution, "mentor": mentor_user, "pupil": pupil, "offering": offering}
        connection.execute(text("""
            INSERT INTO portal.staff_mentee_scope(institution_id,user_id,binding_id,student_user_id)
            SELECT institution_id,user_id,id,:pupil FROM portal.staff_role_bindings
            WHERE institution_id=:campus AND user_id=:mentor AND role='mentor'
        """), scope)
        invoice = connection.scalar(text("""
            INSERT INTO portal.fee_invoices(institution_id,user_id,reference,description,due_on,amount_paise)
            VALUES (:campus,:pupil,'REPORT-DUE','Synthetic tuition',current_date-3,40000) RETURNING id
        """), scope)
        quiz = connection.scalar(text("""
            INSERT INTO portal.quizzes(institution_id,offering_id,code,title,due_at,published,duration_minutes,attempt_limit)
            VALUES (:campus,:offering,'REPORT-QUIZ','Analytics quiz',now()+interval '1 day',true,10,2) RETURNING id
        """), scope)
        connection.execute(text("""
            INSERT INTO portal.quiz_attempts(institution_id,offering_id,quiz_id,user_id,attempt_number,
                started_at,expires_at,submitted_at,answers,score,maximum_marks)
            VALUES (:campus,:offering,:quiz,:pupil,1,now()-interval '5 minutes',now()+interval '5 minutes',now(),'{}',2,10)
        """), {**scope, "quiz": quiz})
        connection.execute(text("""
            UPDATE portal.term_result_lines l SET internal_limit=40,external_limit=60,
                internal_marks=10,external_marks=25,total_marks=35
            WHERE (l.institution_id,l.user_id,l.offering_id)=(:campus,:pupil,:offering)
        """), scope)

        session_id = connection.scalar(text("""
            INSERT INTO portal.class_sessions(institution_id,offering_id,reference,title,starts_at,ends_at,published)
            VALUES(:campus,:offering,'BULK-TEST','Bulk attendance workshop',
                   now()-interval '2 hours',now()-interval '1 hour',true)
            RETURNING id
        """), {"campus": institution, "offering": offering})

    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"],secrets.token_urlsafe(48),
                               demo_enabled=True)) as client:
        def login(name,role=None):
            prefix="/api/v1/staff/auth" if role else "/api/v1/auth"
            tokens=client.post(prefix+"/login",json={"institution":campus,"identifier":name,
                "password":password}).raise_for_status().json()
            headers={"Authorization":f"Bearer {tokens['access_token']}"}
            if role:
                given=client.get("/api/v1/staff/workspace",headers=headers).raise_for_status().json()["roles"]
                binding=next(b["id"] for b in given if b["code"]==role)
                tokens=client.put("/api/v1/staff/workspace/role",headers=headers,json={"binding_id":binding}).raise_for_status().json()
                headers={"Authorization":f"Bearer {tokens['access_token']}"}
            return headers

        teacher=login("teacher","professor")
        self_review=login("teacher","hod")
        head=login("head","hod")
        outside=login("other","professor")
        student=login("CSE001")
        manager=login("manager","management")
        with owner.begin() as connection:
            add_staff(connection, institution, "approver", "Independent Manager", password, ("management",))
        approver = login("approver","management")
        policies = "/api/v1/staff/action-policy"
        catalog = client.get(policies + "/catalog", headers=manager).raise_for_status().json()
        assert any(item["id"] == "teaching_assessments" for item in catalog)
        restriction = {"id": str(uuid4()), "role": "professor", "capability": "teaching_assessments",
                       "blocked": True, "reason": "Synthetic workload policy"}
        vote = {"approve": True, "note": "Independent review"}
        assert client.post(policies, headers=manager, json={**restriction, "role": "hr"}).status_code == 422
        assert client.post(policies, headers=manager, json=restriction).status_code == 204
        decision = policies + "/" + restriction["id"] + "/decision"
        assert client.put(decision, headers=manager, json=vote).status_code == 409
        assert client.put(decision, headers=approver, json=vote).status_code == 204
        assessment = "/api/v1/staff/assessments"
        authored_id = str(uuid4())
        quiz_path = f"/api/v1/staff/quizzes/{authored_id}"
        authored = {"offering_id": str(offering), "title": "Scoped authored quiz",
                    "due_at": "2099-01-01T00:00:00Z", "duration_minutes": 15, "attempt_limit": 1,
                    "questions": [{"prompt": "Which is FIFO?", "choices": ["Queue", "Stack"], "answer": 1}]}
        denied = client.put(quiz_path, headers=teacher, json=authored)
        assert denied.status_code == 403 and "institution policy" in denied.json()["detail"]
        restore = {**restriction, "id": str(uuid4()), "blocked": False}
        assert client.post(policies, headers=manager, json=restore).status_code == 204
        assert client.put(policies + "/" + restore["id"] + "/decision", headers=approver, json=vote).status_code == 204
        assert client.put(quiz_path, headers=teacher, json=authored).status_code == 204
        rows = client.get(assessment, headers=teacher).raise_for_status().json()["quizzes"]
        [draft_quiz] = [row for row in rows if row["id"] == authored_id]
        assert not draft_quiz["published"] and draft_quiz["questions"] == authored["questions"]
        assert client.get(assessment, headers=outside).status_code == 403
        assert authored_id not in {row["id"] for row in client.get("/api/v1/me/quizzes", headers=student).json()}
        assert client.put(quiz_path + "/publish", headers=outside).status_code == 404
        assert client.put(quiz_path + "/publish", headers=teacher).status_code == 204
        assert authored_id in {row["id"] for row in client.get("/api/v1/me/quizzes", headers=student).json()}
        reports_path = "/api/v1/staff/reports"
        course_report = reports_path + "/course-performance"
        selection = {"offering": str(offering)}
        [course] = client.get(course_report, headers=teacher, params=selection).raise_for_status().json()["items"]
        assert course["attendance_percent"] == 50
        assert course["enrolled"] == 2
        assert client.get(course_report, headers=outside, params=selection).json()["items"] == []
        assert client.get(course_report, headers=head, params=selection).json()["items"] == [course]
        assert client.get(course_report, headers=student, params=selection).status_code == 401
        assert client.get(course_report, headers=manager, params={"offering": str(uuid4())}).json()["items"] == []
        faculty_report = reports_path + "/faculty-allocations"
        [allocation] = client.get(faculty_report, headers=manager, params=selection).raise_for_status().json()["items"]
        assert allocation["faculty"] == "Teacher" and allocation["offering_id"] == str(offering)
        assert client.get(faculty_report, headers=teacher).status_code == 403
        assert "Teacher" in client.get(faculty_report + "/export", headers=manager, params=selection).raise_for_status().text
        batches = reports_path + "/student-batches"
        [batch] = client.get(batches, headers=manager).raise_for_status().json()["items"]
        assert batch["students"] == 2 and batch["semester"] == 4
        batch_roster = reports_path + "/batch-students"
        assert client.get(batch_roster, headers=manager).status_code == 422
        group = {"program": batch["program_id"], "semester": batch["semester"]}
        pupils = client.get(batch_roster, headers=manager, params=group).raise_for_status().json()["items"]
        assert {row["roll_number"] for row in pupils} == {"CSE001", "CSE002"}
        assert client.get(batch_roster, headers=teacher, params=group).status_code == 403
        student_history = reports_path + "/student-academics"
        [detail] = client.get(student_history, headers=manager,
                              params={"student": str(student_id)}).raise_for_status().json()["items"]
        assert detail["marks_percent"] == 35 and detail["quiz_percent"] == 20
        course_roster = reports_path + "/course-students"
        assert not client.get(course_roster, headers=outside, params=selection).raise_for_status().json()["items"]
        roster = client.get(course_roster, headers=teacher, params=selection).raise_for_status().json()["items"]
        assert len(roster) == 2 and all(row["chat_contact"] for row in roster)
        teacher_note = {"id": str(uuid4()), "body": "Let's review the coursework together."}
        contact = next(row["chat_contact"] for row in roster if row["roll_number"] == "CSE001")
        assert client.post(f"/api/v1/staff/student-chat/{contact}", headers=outside, json=teacher_note).status_code == 404
        assert client.post(f"/api/v1/staff/student-chat/{contact}", headers=teacher, json=teacher_note).status_code == 204
        inbox_chat = client.get("/api/v1/me/chat", headers=student, params={"contact": str(faculty)}).raise_for_status().json()
        assert any(item["body"] == teacher_note["body"] for item in inbox_chat["messages"])
        assert all(row["chat_contact"] is None for row in
                   client.get(course_roster, headers=head, params=selection).raise_for_status().json()["items"])

        hod_roster = "/api/v1/staff/hod/department-students"
        assert client.get(hod_roster, headers=teacher).status_code == 403
        assert {row["roll_number"] for row in client.get(hod_roster, headers=head).json()} == {"CSE001", "CSE002"}
        leave = "/api/v1/staff/hr/leave"
        request = {"id": str(uuid4()), "start_on": "2099-02-01", "end_on": "2099-02-02",
                   "kind": "personal", "reason": "Synthetic department leave"}
        assert client.post(leave, headers=teacher, json=request).status_code == 204
        decision_path = leave + "/" + request["id"] + "/decision"
        decision_body = {"outcome": "approved", "reason": "Reviewed department coverage"}
        assert client.get(leave, headers=head, params={"for_review": True}).json() == []
        assert client.put(decision_path, headers=head, json=decision_body).status_code == 404
        delegation = f"/api/v1/staff/management/hod-leave/{dept}"
        assert client.put(delegation, headers=head, json={"enabled": True}).status_code == 403
        assert client.put(delegation, headers=manager, json={"enabled": True}).status_code == 204
        [pending_leave] = client.get(leave, headers=head, params={"for_review": True}).raise_for_status().json()
        assert pending_leave["id"] == request["id"]
        assert client.put(decision_path, headers=self_review, json=decision_body).status_code == 404
        assert client.put(decision_path, headers=head, json=decision_body).status_code == 204
        assert client.get(leave, headers=teacher).json()[0]["status"] == "approved"
        assert client.put(delegation, headers=manager, json={"enabled": False}).status_code == 204
        assert client.get(leave, headers=head, params={"for_review": True}).json() == []
        assert client.get(course_roster, headers=teacher, params={**selection, "student": str(student_id)}).status_code == 422

        mentor = login("mentor", "mentor")
        alerts = reports_path + "/mentor-alerts"
        [alert] = client.get(alerts, headers=mentor).raise_for_status().json()["items"]
        assert alert["student_id"] == str(student_id)
        assert alert["overdue_fee"] and alert["low_quizzes"] == 1 and alert["low_marks"] == 1
        assert "40000" not in client.get(alerts + "/export", headers=mentor).raise_for_status().text
        assert client.get(alerts, headers=teacher).status_code == 403
        assert client.get(course_roster, headers=mentor, params=selection).status_code == 403
        profile = client.get(f"/api/v1/staff/mentees/{student_id}/academic-profile",
                             headers=mentor).raise_for_status().json()
        assert profile["overdue_fee"] and profile["low_marks"] == 1
        mentee_history = reports_path + "/mentee-course-history"
        [mentee_detail] = client.get(mentee_history, headers=mentor,
                                     params={"student": str(student_id)}).raise_for_status().json()["items"]
        assert mentee_detail == detail
        other_student = next(row["student_id"] for row in pupils if row["student_id"] != str(student_id))
        assert client.get(mentee_history, headers=mentor, params={"student": other_student}).json()["items"] == []

        with owner.begin() as connection:
            connection.execute(text("""
                INSERT INTO portal.quiz_attempts(institution_id,offering_id,quiz_id,user_id,attempt_number,
                    started_at,expires_at,submitted_at,answers,score,maximum_marks)
                VALUES (:campus,:offering,:quiz,:pupil,2,now()-interval '2 minutes',now()+interval '8 minutes',now(),'{}',8,10)
            """), {**scope, "quiz": quiz})
            connection.execute(text("""
                INSERT INTO portal.fee_payments(institution_id,id,invoice_id,user_id,amount_paise,method,mode,status,
                    verified_at)
                VALUES (:campus,gen_random_uuid(),:invoice,:pupil,40000,'upi','sandbox','settled',now())
            """), {**scope, "invoice": invoice})
        [alert] = client.get(alerts, headers=mentor).raise_for_status().json()["items"]
        assert not alert["overdue_fee"] and alert["low_quizzes"] == 0 and alert["low_marks"] == 1
        policy_path = "/api/v1/staff/academic-alert-policy"
        assert client.get(policy_path, headers=manager).json() == {"quiz_percent": 40, "marks_percent": 40}
        policy = {"quiz_percent": 85, "marks_percent": 30}
        assert client.put(policy_path, headers=mentor, json=policy).status_code == 403
        assert client.put(policy_path, headers=manager, json=policy).status_code == 204
        [alert] = client.get(alerts, headers=mentor).raise_for_status().json()["items"]
        assert alert["low_quizzes"] == 1 and alert["low_marks"] == 0
        with owner.begin() as connection:
            connection.execute(text("SELECT portal.refresh_mentor_risk_notices()"))
            connection.execute(text("SELECT portal.refresh_mentor_risk_notices()"))
            risks = connection.execute(text("""
                SELECT kind FROM portal.mentor_risk_notices
                WHERE institution_id=:campus AND student_user_id=:pupil
                  AND kind IN ('quizzes','marks') AND cleared_at IS NULL
            """), scope).scalars().all()
        assert risks == ["quizzes"]
        inbox = client.get("/api/v1/staff/notifications", headers=mentor).raise_for_status().json()
        assert any(notice["kind"] == "mentor_risk" for notice in inbox)

        assert client.put(policy_path, headers=manager, json={"quiz_percent": 40, "marks_percent": 40}).status_code == 204
        with owner.begin() as connection:
            connection.execute(text("SELECT portal.refresh_mentor_risk_notices()"))
            risks = connection.execute(text("""
                SELECT kind FROM portal.mentor_risk_notices
                WHERE institution_id=:campus AND student_user_id=:pupil
                  AND kind IN ('quizzes','marks') AND cleared_at IS NULL
            """), scope).scalars().all()
        assert risks == ["marks"]

        notices = "/api/v1/staff/targeted-notices"
        valid = {"id":"00000000-0000-4000-8000-000000000001","audience_code":"course","scope_id":str(offering),
                 "subject":"Synthetic batch notice","message":"Class update"}
        invalid = {**valid,"id":"00000000-0000-4000-8000-000000000002","scope_id":str(uuid4())}
        assert client.post(notices+"/bulk",headers=teacher,json={"notices":[valid,invalid]}).status_code == 404
        assert client.get(notices,headers=teacher).json() == []
        assert client.post(notices+"/bulk",headers=teacher,json={"notices":[valid]}).status_code == 204
        assert client.post(notices+"/bulk",headers=teacher,json={"notices":[valid]}).status_code == 204
        assert len(client.get(notices,headers=teacher).json()) == 1
        review_path = "/api/v1/staff/assignment-reviews"
        assert client.get(review_path, headers=teacher).raise_for_status().json() == []
        assert client.get(review_path, headers=head).status_code == 403
        analytics = "/api/v1/staff/management/analytics"
        assert client.get(analytics, headers=teacher).status_code == 403
        assert client.get(analytics + "/sales", headers=manager).status_code == 422
        overview = client.get(analytics, headers=manager).raise_for_status()
        assert overview.headers["cache-control"] == "no-store"
        assert overview.json()["summary"]["active_applications"] == 1
        assert overview.json()["summary"]["students_at_risk"] == 1
        reports = {}
        for report in overview.json()["reports"]:
            topic = report["topic"]
            response = client.get(f"{analytics}/{topic}", headers=manager).raise_for_status()
            reports[topic] = response.json()["items"]
            assert client.get(f"{analytics}/{topic}/export", headers=head).status_code == 403
            exported = client.get(f"{analytics}/{topic}/export", headers=manager).raise_for_status()
            assert exported.headers["cache-control"] == "no-store"
            rows = list(csv.reader(StringIO(exported.text)))
            assert len(rows) == response.json()["total"] + 1
            assert "Synthetic Applicant" not in exported.text and "analytics@example.test" not in exported.text
        workload = reports["faculty_workload"]
        faculty_metrics = {row["label"]: row["metrics"] for row in workload}
        assert set(faculty_metrics) == {"Teacher", "Other Teacher"}
        assert faculty_metrics["Other Teacher"] == {"courses": 0, "upcoming_classes": 0, "attendance_due": 0}
        assert faculty_metrics["Teacher"]["courses"] == 1
        assert faculty_metrics["Teacher"]["upcoming_classes"] >= 1
        assert faculty_metrics["Teacher"]["attendance_due"] >= 1
        assert client.get(analytics + "/faculty_workload", headers=teacher).status_code == 403
        assert len(reports["activity"]) == 12
        assert sum(row["metrics"]["students"] for row in reports["students"]) == 2
        assert reports["admissions"][0]["metrics"] == {"applications": 1}
        partial_page = client.get(analytics + "/students", headers=manager, params={"limit": 1}).json()
        assert partial_page["total"] == 2 and len(partial_page["items"]) == 1
        later_page = client.get(analytics + "/students", headers=manager, params={"limit": 1, "offset": 1}).json()
        assert later_page["items"][0]["group_key"] != partial_page["items"][0]["group_key"]
        program = next(row for row in reports["students"] if row["metrics"]["students"])
        detail = client.get(analytics + "/students", headers=manager,
                            params={"group": program["group_key"]}).raise_for_status().json()
        assert detail["grouping"] == "Semester" and detail["items"][0]["metrics"]["students"] == 2
        assert client.get(analytics + "/students", headers=manager,
                          params={"group": str(uuid4())}).json()["items"] == []
        assert client.get(analytics + "/students", headers=manager, params={"group": "' OR 1=1"}).json()["items"] == []
        assert client.get(analytics + "/staffing", headers=manager, params={"group": "professor"}).status_code == 422
        assert client.get(analytics + "/students/export", headers=manager).text.splitlines()[1].startswith("'=1+1")
        export_path = analytics + "/students/export"
        assert client.get(export_path, headers=teacher, params={"format": "xlsx"}).status_code == 403
        excel = client.get(export_path, headers=manager, params={"format": "xlsx"}).raise_for_status()
        workbook = load_workbook(BytesIO(excel.content), read_only=True)
        try:
            assert workbook.active["A2"].value.startswith("=1+1")
            assert workbook.active["A2"].data_type == "s"
        finally:
            workbook.close()
        pdf = client.get(export_path, headers=manager, params={"format": "pdf"}).raise_for_status()
        assert pdf.content.startswith(b"%PDF-") and b"Students by program" in pdf.content
        teaching_groups = client.get(analytics + "/teaching", headers=manager, params={"group": str(dept)}).json()
        assert sum(row["metrics"]["published_offerings"] for row in teaching_groups["items"]) >= 1
        fee_report = reports["fees"]
        assert fee_report and all(isinstance(row["metrics"]["outstanding_paise"], str) for row in fee_report)
        for topic in ("fees", "results", "admissions"):
            for row in reports[topic]:
                breakdown = client.get(f"{analytics}/{topic}", headers=manager,
                                       params={"group": row["group_key"]}).raise_for_status().json()
                assert breakdown["items"] and breakdown["grouping"] == "Program"
        dashboard_path = "/api/v1/staff/faculty-dashboard"
        [view] = client.get(dashboard_path, headers=teacher).raise_for_status().json()
        assert view["offering_id"] == str(offering) and view["enrolled"] == 2
        assert view["attendance_due"] >= 1 and view["next_class"]
        assert client.get(dashboard_path, headers=outside).json() == []
        assert client.get(dashboard_path, headers=head).status_code == 403
        draft = "/api/v1/staff/attendance-drafts"
        roster = client.get(draft, headers=teacher, params={"session_id": session_id}).raise_for_status().json()[0]["roster"]
        bulk = f"{draft}/{session_id}/bulk"
        publish = f"{draft}/{session_id}/publish"
        marks = [{"student_id": row["student_id"], "status": "present", "credit": "1"} for row in roster]
        assert client.put(bulk, headers=outside, json={"marks": marks}).status_code == 404
        assert client.put(bulk, headers=head, json={"marks": marks}).status_code == 403
        assert client.put(bulk, headers=teacher, json={"marks": [marks[0], marks[0]]}).status_code == 422
        rejected = [marks[0], {**marks[1], "student_id": str(uuid4())}]
        assert client.put(bulk, headers=teacher, json={"marks": rejected}).status_code == 404
        after = client.get(draft, headers=teacher, params={"session_id": session_id}).json()[0]["roster"]
        assert all(row["status"] is None for row in after)
        assert client.put(publish, headers=teacher).status_code == 422
        assert client.put(bulk, headers=teacher, json={"marks": marks}).status_code == 204
        history = "/api/v1/me/attendance/history"
        assert client.get(history, headers=student, params={"session_id": session_id}).json() == []
        assert client.get(course_report, headers=teacher, params=selection).json()["items"][0]["attendance_percent"] == 50
        assert client.put(publish, headers=teacher).status_code == 204
        assert client.get(course_report, headers=teacher, params=selection).json()["items"][0]["attendance_percent"] > 50
        audit_query = {"q": "reporting export"}
        events = client.get("/api/v1/staff/audit", headers=manager, params=audit_query).raise_for_status().json()
        assert {event["after_state"] for event in events} == {"faculty-allocations", "mentor-alerts"}
        assert client.get("/api/v1/staff/audit", headers=teacher, params=audit_query).status_code == 403
        summary = client.get("/api/v1/staff/audit-summary.csv", headers=manager, params=audit_query).raise_for_status()
        assert len(list(csv.reader(StringIO(summary.text)))) == 3
        assert client.put(bulk, headers=teacher, json={"marks": marks}).status_code == 409
        assert client.get(history, headers=student, params={"session_id": session_id}).json()[0]["status"] == "present"
        course=f"/api/v1/me/courses/{offering}"
        base="/api/v1/staff/curriculum"
        assert client.get(base,headers=outside).json()["offerings"]==[]

        def curriculum(change, before=None):
            key=str(uuid4())
            submission={"id":key,"offering_id":str(offering),"change":change}
            assert client.post(base+"/requests",headers=outside,json=submission).status_code==404
            response=client.post(base+"/requests",headers=teacher,json=submission)
            assert response.status_code==204,response.text
            assert client.post(base+"/requests",headers=teacher,json=submission).status_code==204
            if before:
                before()
            assert any(row["id"]==key and row["may_review"] for row in client.get(base,headers=head).json()["requests"])
            decision={"approve":True,"reason":"Synthetic review"}
            path=base+f"/requests/{key}/decision"
            assert client.put(path,headers=self_review,json=decision).status_code==404
            assert client.put(path,headers=head,json=decision).status_code==204
            assert client.put(path,headers=head,json=decision).status_code==204

        syllabus_before=client.get(course,headers=student).raise_for_status().json()["syllabus"]
        def check_syllabus_unpublished():
            assert client.get(course,headers=student).json()["syllabus"]==syllabus_before
        curriculum({"kind":"syllabus","body":"Synthetic approved syllabus"},check_syllabus_unpublished)
        assert client.get(course,headers=student).json()["syllabus"]=="Synthetic approved syllabus"
        unit, lesson, material=(str(uuid4()) for _ in range(3))
        curriculum({"kind":"unit","id":unit,"position":100,"title":"New unit"})
        curriculum({"kind":"lesson","id":lesson,"parent_id":unit,"position":1,"title":"New lesson",
                    "body":"Synthetic classroom content","media_type":"video","media_url":"https://example.test/class"})
        curriculum({"kind":"material","id":material,"parent_id":lesson,"filename":"worksheet.txt","body":"Synthetic worksheet"})
        course_rows=client.get(course,headers=student).json()["lessons"]
        assert next(row for row in course_rows if row["id"]==lesson)["materials"][0]["id"]==material

        corrections="/api/v1/staff/attendance-corrections"
        rows=client.get(corrections,headers=head).raise_for_status().json()
        mark=next(row for row in rows if row["student"]=="Student One")
        path=corrections+f"/{mark['session_id']}/{mark['student_id']}"
        update={"operation_id":str(uuid4()),"status":"excused","credit":None,"reason":"Synthetic evidence",
                "expected_status":mark["status"],"expected_credit":mark["credit"]}
        assert client.put(path,headers=teacher,json=update).status_code==403
        assert client.put(path,headers=head,json=update).status_code==204
        assert client.put(path,headers=head,json=update).status_code==204
        assert client.put(path,headers=head,json={**update,"operation_id":str(uuid4())}).status_code==409
        history=client.get("/api/v1/me/attendance/history",headers=student,
                           params={"session_id":mark["session_id"]}).raise_for_status().json()
        assert history[0]["status"]=="excused"

        ticket=str(uuid4())
        new_question={"id":ticket,"offering_id":str(offering),"category":"doubt",
                      "subject":"Question about lesson","body":"May I see another example?"}
        result=client.post("/api/v1/me/support",headers=student,json=new_question)
        assert result.status_code in (200,201),result.text
        discussion="/api/v1/staff/discussions/"+ticket
        assert client.get(discussion,headers=outside).status_code==404
        assert client.get(discussion,headers=teacher).json()["body"]==new_question["body"]
        for action in ("reply","resolved","reopened"):
            event={"id":str(uuid4()),"action":action,"message":"Synthetic "+action}
            assert client.post(discussion+"/actions",headers=outside,json=event).status_code==404
            assert client.post(discussion+"/actions",headers=teacher,json=event).status_code==204
            assert client.post(discussion+"/actions",headers=teacher,json=event).status_code==204
        thread=client.get("/api/v1/me/support/"+ticket,headers=student).raise_for_status().json()
        assert thread["status"]=="in_progress"
        assert [entry["action"] for entry in thread["messages"]]==["reply","resolved","reopened"]
        feedback = "/api/v1/me/teaching-feedback"
        report_path = "/api/v1/staff/teaching-feedback"
        choices = client.get(feedback, headers=student).raise_for_status().json()
        assert any(row["offering_id"] == str(offering) and not row["submitted"] for row in choices)
        assert client.put(feedback + "/" + str(uuid4()), headers=student, json={"rating": 4}).status_code == 404
        vote = feedback + "/" + str(offering)
        assert client.put(vote, headers=student, json={"rating": 6}).status_code == 422
        assert client.put(vote, headers=student, json={"rating": 4}).status_code == 204
        assert client.put(vote, headers=student, json={"rating": 4}).status_code == 204
        assert client.put(vote, headers=student, json={"rating": 3}).status_code == 409
        assert client.get(report_path, headers=teacher).status_code == 403
        def offering_feedback():
            return next(row for row in client.get(report_path, headers=manager).raise_for_status().json()
                        if row["offering_id"] == str(offering))
        assert offering_feedback()["responses"] is None
        assert offering_feedback()["mean_rating"] is None

        surveys = "/api/v1/me/faculty-surveys"
        faculty_report = "/api/v1/staff/faculty-surveys"
        [survey] = client.get(surveys, headers=student).raise_for_status().json()
        assert survey["faculty_id"] == str(faculty) and not survey["submitted"]
        missing = f"{surveys}/{offering}/{uuid4()}"
        assert client.put(missing, headers=student, json={"rating": 5}).status_code == 404
        survey_vote = f"{surveys}/{offering}/{faculty}"
        assert client.put(survey_vote, headers=student, json={"rating": 3}).status_code == 204
        assert client.put(survey_vote, headers=student, json={"rating": 3}).status_code == 204
        assert client.put(survey_vote, headers=student, json={"rating": 4}).status_code == 409
        assert client.get(surveys, headers=student).json()[0]["submitted"]
        assert client.get(faculty_report, headers=teacher).status_code == 403
        assert client.get(faculty_report, headers=manager).json()[0]["responses"] is None

        template_id = str(uuid4())
        management_templates = "/api/v1/staff/faculty-templates"
        student_templates = "/api/v1/me/faculty-templates"
        template = {"id": template_id, "offering": str(offering), "instructor": str(faculty),
                    "heading": "Midterm teaching survey", "prompts": ["Clarity", "Learning support"],
                    "closes": "2099-12-31"}
        assert client.post(management_templates, headers=teacher, json=template).status_code == 403
        assert client.post(management_templates, headers=manager,
                           json={**template, "instructor": str(uuid4())}).status_code == 404
        assert client.post(management_templates, headers=manager, json=template).status_code == 204
        assert client.post(management_templates, headers=manager, json=template).status_code == 204
        [student_template] = client.get(student_templates, headers=student).raise_for_status().json()
        assert student_template["questions"] == template["prompts"] and not student_template["submitted"]
        answer = student_templates + "/" + template_id
        assert client.put(answer, headers=student, json={"scores": [4]}).status_code == 422
        assert client.put(answer, headers=student, json={"scores": [4, 3]}).status_code == 204
        assert client.put(answer, headers=student, json={"scores": [4, 3]}).status_code == 204
        assert client.put(answer, headers=student, json={"scores": [4, 4]}).status_code == 409
        assert client.get(management_templates, headers=manager).json()[0]["averages"] is None

        with owner.begin() as connection:
            program_id = connection.scalar(text(
                "SELECT program_id FROM portal.students WHERE (institution_id,user_id)=(:campus,:learner)"
            ), {"campus": institution, "learner": pupil})
            for index in range(4):
                learner = connection.scalar(text(
                    "INSERT INTO portal.users(password_hash) SELECT password_hash FROM portal.users WHERE id=:source RETURNING id"
                ), {"source": pupil})
                params = {"campus": institution, "learner": learner, "program": program_id,
                          "roll": f"FEEDBACK-{index}", "offering": offering}
                connection.execute(text("INSERT INTO portal.memberships(institution_id,user_id) VALUES(:campus,:learner)"), params)
                connection.execute(text("""
                    INSERT INTO portal.students(institution_id,user_id,program_id,roll_number,full_name,semester)
                    VALUES(:campus,:learner,:program,:roll,'Synthetic feedback respondent',1)
                """), params)
                connection.execute(text("""
                    INSERT INTO portal.teaching_feedback VALUES(:campus,:offering,:learner,5)
                """), params)
                connection.execute(text("""
                    INSERT INTO portal.faculty_ratings VALUES(:campus,:offering,:faculty,:learner,4)
                """), {**params, "faculty": faculty})
                connection.execute(text("""
                    INSERT INTO portal.faculty_template_answers VALUES(:campus,:template,:learner,ARRAY[5,4])
                """), {**params, "template": template_id})
        [template_result] = client.get(management_templates, headers=manager).raise_for_status().json()
        assert template_result["responses"] == 5
        assert [float(value) for value in template_result["averages"]] == [4.8, 3.8]
        [faculty_aggregate] = client.get(faculty_report, headers=manager).raise_for_status().json()
        assert faculty_aggregate["faculty_id"] == str(faculty)
        assert faculty_aggregate["responses"] == 5 and float(faculty_aggregate["mean_rating"]) == 3.8
        aggregate = offering_feedback()
        assert aggregate["responses"] == 5 and float(aggregate["mean_rating"]) == 4.8
        assert set(aggregate) == {"offering_id", "course", "term", "responses", "mean_rating"}

        tasks = "/api/v1/staff/tasks"
        assignees = client.get(tasks + "/assignees", headers=manager).raise_for_status().json()
        assert str(faculty) in {row["id"] for row in assignees}
        task = {"id": str(uuid4()), "recipient": str(faculty), "subject": "Review coursework",
                "body": "Review the synthetic course report", "deadline": "2030-01-10"}
        assert client.post(tasks, headers=teacher, json=task).status_code == 403
        assert client.post(tasks, headers=manager, json=task).status_code == 204
        assert client.post(tasks, headers=manager, json=task).status_code == 204
        assert client.post(tasks, headers=manager, json={**task, "subject": "Changed"}).status_code == 409
        assert client.get(tasks, headers=head).json() == []
        complete = tasks + "/" + task["id"] + "/complete"
        assert client.put(complete, headers=manager).status_code == 404
        assert client.put(complete, headers=teacher).status_code == 204
        assert client.put(complete, headers=teacher).status_code == 204
        [finished] = client.get(tasks, headers=manager).raise_for_status().json()
        assert finished["completed_at"] and finished["due_on"] == task["deadline"]
        work="/api/v1/staff/management/work"
        request_id=str(uuid4())
        assert client.post("/api/v1/staff/approvals",headers=teacher,json={
            "id":request_id,"kind":"institution_notice","title":"Synthetic meeting notice","message":"Test message",
        }).status_code==204
        assert client.get(work,headers=head).status_code==403
        counts={entry["category"]:entry["total"] for entry in client.get(work,headers=manager).raise_for_status().json()}
        assert counts["approvals"]==1
        export_path = work + "-summary.csv"
        assert client.get(export_path, headers=head).status_code == 403
        report = client.get(export_path, headers=manager).raise_for_status()
        assert report.headers["cache-control"] == "no-store"
        assert report.headers["content-disposition"] == 'attachment; filename="operations-summary.csv"'
        assert report.text.splitlines() == ["category,open_count", *(
            f"{category},{count}" for category, count in counts.items()
        )]
        page=client.get(work+"/approvals",headers=manager,params={"limit":1}).raise_for_status().json()
        assert [item["id"] for item in page["items"]]==[request_id]
        assert page["total"]==counts["approvals"]
        empty=client.get(work+"/approvals",headers=manager,params={"offset":1}).raise_for_status().json()
        assert empty=={"items":[],"total":1}
    owner.dispose()
