import base64
import os
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import create_app
from scripts.seed_students import seed
from scripts.run_mentor_worker import demo_delivery, run


def test_staff_session_has_one_active_tenant_role(tmp_path):
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    north, north_peer, south, south_peer = seed(owner, "staff-" + secrets.token_hex(4), password)
    bindings = {}
    with owner.begin() as connection:
        for account, roles in ((north, ("professor", "mentor")), (south, ("management",))):
            params = {"campus": account.institution_id, "user": account.user_id}
            connection.execute(text("""
                INSERT INTO portal.staff_profiles VALUES (:campus, :user, 'Test Staff', true)
            """), params)
            connection.execute(text("""
                INSERT INTO portal.staff_logins VALUES (:campus, :user, 'staff-1')
            """), params)
            for role in roles:
                bindings[role] = str(connection.execute(text("""
                    INSERT INTO portal.staff_role_bindings (institution_id, user_id, role)
                    VALUES (:campus, :user, :role) RETURNING id
                """), {**params, "role": role}).scalar_one())
        connection.execute(text("""
            INSERT INTO portal.staff_mentee_scope (institution_id, user_id, binding_id, student_user_id)
            VALUES (:campus, :staff, :binding, :student)
        """), {"campus": north.institution_id, "staff": north.user_id,
                "binding": bindings["mentor"], "student": north_peer.user_id})
    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secrets.token_urlsafe(48))) as client:
        def bearer(token):
            return {"Authorization": "Bearer " + token}

        def choose(token, role):
            return client.put("/api/v1/staff/workspace/role", headers=bearer(token),
                              json={"binding_id": bindings[role]})

        dashboard = "/api/v1/staff/dashboard"
        staff_login = "/api/v1/staff/auth/login"
        credentials = {"institution": north.institution, "password": password, "identifier": "staff-1"}
        response = client.post(staff_login, json=credentials)
        assert response.status_code == 200
        tokens = response.json()
        first = tokens["access_token"]
        assert client.get(dashboard, headers=bearer(first)).status_code == 403
        assert client.get("/api/v1/me/profile", headers=bearer(first)).status_code == 401
        assert client.post("/api/v1/auth/refresh",
                           json={"refresh_token": tokens["refresh_token"]}).status_code == 401
        student = client.post("/api/v1/auth/login",
                              json={**credentials, "identifier": north.roll}).json()
        assert client.get(dashboard, headers=bearer(student["access_token"])).status_code == 401
        assert choose(first, "management").status_code == 403

        selected = choose(first, "professor")
        assert selected.status_code == 200
        professor = selected.json()["access_token"]
        assert client.get(dashboard, headers=bearer(first)).status_code == 401
        assert client.get(dashboard, headers=bearer(professor)).json()["code"] == "professor"
        mentor = choose(professor, "mentor").json()["access_token"]
        assert client.get(dashboard, headers=bearer(professor)).status_code == 401
        assert client.get(dashboard, headers=bearer(mentor)).json()["metrics"] == {"Assigned mentees": 1}
        mentees_path = "/api/v1/staff/mentees"
        [mentee] = client.get(mentees_path, headers=bearer(mentor)).json()
        mentee_report = "/api/v1/staff/reports/mentee-progress"
        [progress] = client.get(mentee_report, headers=bearer(mentor)).raise_for_status().json()["items"]
        assert progress["roll_number"] == north_peer.roll
        assert client.get(mentee_report, headers=bearer(mentor),
                          params={"semester": progress["semester"] + 99}).json()["items"] == []
        assert progress["roll_number"] in client.get(mentee_report + "/export", headers=bearer(mentor),
            params={"semester": progress["semester"]}).raise_for_status().text
        profile_path = f"{mentees_path}/{north_peer.student_id}/academic-profile"
        profile = client.get(profile_path, headers=bearer(mentor)).raise_for_status().json()
        assert profile["id"] == str(north_peer.student_id) and profile["program"]
        assert "email" not in profile and "mobile" not in profile and not profile["assignment_risk"]
        assert client.get(f"{mentees_path}/{south.student_id}/academic-profile", headers=bearer(mentor)).status_code == 404
        assert client.put("/api/v1/staff/management/mentor-policy", headers=bearer(mentor),
                          json={"overdue_threshold": 1}).status_code == 403
        assert mentee["student_id"] == str(north_peer.student_id)
        audience_path = "/api/v1/staff/targeted-notices"
        notice = {"id":str(uuid4()),"audience_code":"mentees","subject":"Synthetic mentoring reminder",
                  "message":"Your mentoring office is available."}
        targeted_pdf = b"%PDF-1.4\n%%EOF\n"
        notice["attachment"] = {"filename":"mentee.pdf", "data":base64.b64encode(targeted_pdf).decode()}
        assert client.post(audience_path,headers=bearer(mentor),json=notice).status_code == 204
        assert client.post(audience_path,headers=bearer(mentor),json=notice).status_code == 204
        scheduled = {**notice,"id":str(uuid4()), "schedule":(datetime.now(UTC)+timedelta(hours=1)).isoformat()}
        assert client.post(audience_path,headers=bearer(mentor),json=scheduled).status_code == 204
        peer_session = client.post("/api/v1/auth/login",
                               json={**credentials,"identifier":north_peer.roll}).raise_for_status().json()
        peer_headers = bearer(peer_session["access_token"])
        news = "/api/v1/me/announcements"
        assert notice["id"] not in {item["id"] for item in client.get(news,headers=bearer(student["access_token"])).json()}
        assert scheduled["id"] not in {item["id"] for item in client.get(news,headers=peer_headers).json()}
        assert notice["id"] in {item["id"] for item in client.get(news,headers=peer_headers).json()}
        download = news + "/" + notice["id"] + "/attachment"
        assert client.get(download,headers=peer_headers).content == targeted_pdf
        assert client.get(download,headers=bearer(student["access_token"])).status_code == 404
        assert client.get(news+"/"+scheduled["id"]+"/attachment",headers=peer_headers).status_code == 404
        pending = client.get("/api/v1/me/notifications",headers=peer_headers).raise_for_status().json()
        delivered = next(item for item in pending if item["record_id"]==notice["id"])
        assert client.put(f"/api/v1/me/notifications/{delivered['id']}/read",headers=peer_headers).status_code == 204
        delivery = {row["id"]:row for row in client.get(audience_path,headers=bearer(mentor)).json()}
        assert (delivery[notice["id"]]["recipients"],delivery[notice["id"]]["delivered"],
                delivery[notice["id"]]["read_count"]) == (1,1,1)
        assert (delivery[scheduled["id"]]["recipients"],delivery[scheduled["id"]]["delivered"]) == (1,0)
        report = client.get(audience_path+"/export",headers=bearer(mentor)).raise_for_status()
        assert report.headers["cache-control"] == "no-store"
        assert notice["id"] in report.text and ",1,1,1" in report.text
        assert notice["message"] not in report.text
        assert client.get(mentees_path, headers=bearer(professor)).status_code == 401
        case = {"id": str(uuid4()), "note": "Synthetic meeting"}
        cases = f"{mentees_path}/{north_peer.student_id}/cases"
        assert client.post(f"{mentees_path}/{south.student_id}/cases",
                           headers=bearer(mentor), json=case).status_code == 404
        assert client.post(cases, headers=bearer(mentor), json=case).status_code == 204
        assert client.post(cases, headers=bearer(mentor), json=case).status_code == 204
        assert len(client.get(cases, headers=bearer(mentor)).json()) == 1
        assert client.put(f"/api/v1/staff/mentor-cases/{case['id']}/resolve",
                          headers=bearer(mentor)).status_code == 204
        assert client.get(cases, headers=bearer(mentor)).json()[0]["resolved_at"] is not None

        guardian_path = f"{mentees_path}/{north_peer.student_id}/guardian-followups"
        followup = {"id": str(uuid4()), "note": "Synthetic call", "channel": "phone",
                    "authorization_reference": "Synthetic authorization 42",
                    "follow_up_at": "2035-04-01T09:00:00Z"}
        assert client.post(guardian_path, headers=bearer(mentor),
                           json={**followup, "authorization_reference": ""}).status_code == 422
        assert client.post(f"{mentees_path}/{south.student_id}/guardian-followups",
                           headers=bearer(mentor), json=followup).status_code == 404
        assert client.post(guardian_path, headers=bearer(mentor), json=followup).status_code == 404
        auth_path=f"/api/v1/staff/management/guardian-authorizations/{north_peer.student_id}"
        assert client.post(auth_path, headers=bearer(mentor), json={
            "reference": followup["authorization_reference"], "channel": "phone", "expires_at": "2040-01-01T00:00:00Z",
        }).status_code == 403
        with owner.begin() as connection:
            connection.execute(text("""
                INSERT INTO portal.guardian_authorizations(institution_id,student_user_id,reference,channel,expires_at)
                VALUES(:campus,:student,:reference,'phone','2040-01-01T00:00:00Z')
            """), {"campus":north.institution_id,"student":north_peer.user_id,
                   "reference":followup["authorization_reference"]})
        for _ in range(2):
            assert client.post(guardian_path, headers=bearer(mentor), json=followup).status_code == 204
        assert client.post(guardian_path, headers=bearer(mentor),
                           json={**followup, "channel": "email"}).status_code == 404
        overview = client.get(profile_path, headers=bearer(mentor)).raise_for_status().json()
        assert overview["published_results"] == []
        [contact] = overview["guardian_followups"]
        assert contact["id"] == followup["id"] and contact["channel"] == "phone"
        assert "authorization_reference" not in contact
        assert client.put(f"/api/v1/staff/mentor-cases/{contact['id']}/resolve",
                          headers=bearer(mentor)).status_code == 204
        assert client.get(profile_path, headers=bearer(mentor)).json()["guardian_followups"][0]["resolved_at"]

        alerts = "/api/v1/staff/mentor-risk-alerts"
        assert client.get(alerts, headers=bearer(professor)).status_code == 401
        assert client.get(alerts, headers=bearer(mentor)).raise_for_status().json() == []
        with owner.begin() as connection:
            connection.execute(text("""
                INSERT INTO portal.academic_settings(institution_id,minimum_attendance) VALUES(:campus,75)
            """), {"campus": north.institution_id})
            connection.execute(text("""
                WITH department AS (
                    INSERT INTO portal.departments(institution_id,code,name)
                    VALUES(:campus,'CSE','Computing') RETURNING id
                ), year AS (
                    INSERT INTO portal.academic_years(institution_id,label,starts_on,ends_on)
                    VALUES(:campus,'Demo Year','2025-07-01','2026-06-30') RETURNING id
                ), term AS (
                    INSERT INTO portal.semesters(institution_id,academic_year_id,label)
                    SELECT :campus,id,'Term 1' FROM year RETURNING id
                ), course AS (
                    INSERT INTO portal.courses(institution_id,department_id,code,title,syllabus)
                    SELECT :campus,id,'CS101','Introduction to Computing','Demo syllabus' FROM department RETURNING id
                ), offering AS (
                    INSERT INTO portal.course_offerings(institution_id,course_id,semester_id,published)
                    SELECT :campus,course.id,term.id,true FROM course CROSS JOIN term RETURNING id,course_id
                ), session AS (
                    INSERT INTO portal.class_sessions(institution_id,offering_id,reference,title,starts_at,ends_at,
                                                      published,attendance_published_at)
                    SELECT :campus,id,'S1','Demo class',now()-interval '2 hours',now()-interval '1 hour',
                           true,now()-interval '30 minutes' FROM offering RETURNING id,offering_id
                )
                INSERT INTO portal.enrollments(institution_id,user_id,offering_id,course_id)
                SELECT :campus,:user,offering.id,offering.course_id FROM offering JOIN session ON session.offering_id=offering.id
            """), {"campus": north.institution_id, "user": north_peer.user_id})
            connection.execute(text("""
                INSERT INTO portal.attendance_marks(institution_id,offering_id,session_id,user_id,status,credit)
                SELECT institution_id,offering_id,id,:user,'absent',0
                FROM portal.class_sessions WHERE institution_id=:campus
            """), {"campus": north.institution_id, "user": north_peer.user_id})
            connection.execute(text("""
                INSERT INTO portal.term_results(institution_id,user_id,semester_id,version,gpa_scale,sgpa,published_at)
                SELECT institution_id,:user,id,1,10,8,now() FROM portal.semesters WHERE institution_id=:campus
                UNION ALL
                SELECT institution_id,:user,id,2,10,9,NULL FROM portal.semesters WHERE institution_id=:campus
            """), {"campus": north.institution_id, "user": north_peer.user_id})
        overview = client.get(profile_path, headers=bearer(mentor)).raise_for_status().json()
        assert [(result["version"], result["sgpa"]) for result in overview["published_results"]] == [(1, 8)]
        [risk] = client.get(alerts, headers=bearer(mentor)).raise_for_status().json()
        assert risk["student_id"] == str(north_peer.student_id)
        assert risk["attendance_risk"] and not risk["assignment_risk"]
        with owner.begin() as connection:
            for ref, revoked in (("verified-email", None), ("revoked-email", "2025-03-01T00:00:00Z"),
                                 ("revoke-before-delivery", None)):
                connection.execute(text("""
                    INSERT INTO portal.guardian_authorizations
                        (institution_id,student_user_id,reference,channel,email,expires_at,revoked_at)
                    VALUES(:campus,:student,:ref,'email','guardian@college.example','2040-01-01',:revoked)
                """), {"campus": north.institution_id, "student": north_peer.user_id, "ref": ref, "revoked": revoked})
        message = {**followup, "id": str(uuid4()), "channel": "email", "authorization_reference": "verified-email",
                   "follow_up_at": "2025-04-01T09:00:00Z"}
        assert client.post(guardian_path, headers=bearer(mentor),
                           json={**message, "authorization_reference":"revoked-email"}).status_code == 404
        assert client.post(guardian_path, headers=bearer(mentor), json=message).status_code == 204
        assert client.post(guardian_path, headers=bearer(mentor), json={
            **message, "id": str(uuid4()), "authorization_reference": "revoke-before-delivery",
        }).status_code == 204
        with owner.begin() as connection:
            connection.execute(text("""
                UPDATE portal.guardian_authorizations SET revoked_at=now()
                WHERE institution_id=:campus AND reference='revoke-before-delivery'
            """), {"campus": north.institution_id})
        runtime = create_engine(os.environ["PORTAL_TEST_RUNTIME_URL"])
        with runtime.connect() as connection:
            assert not connection.scalar(text("""
                SELECT has_function_privilege(current_user,'portal.next_guardian_message()','execute')
            """))
        runtime.dispose()
        delivery = demo_delivery(tmp_path)
        assert run(owner, delivery) == 1
        assert run(owner, delivery) == 0
        [email] = tmp_path.glob("*.eml")
        assert "To: guardian@college.example" in email.read_text()
        assert followup["note"] not in email.read_text()
        inbox = "/api/v1/staff/notifications"
        [notice] = client.get(inbox, headers=bearer(mentor)).raise_for_status().json()
        assert notice["kind"] == "mentor_risk" and not notice["read_at"]
        assert client.put(f"{inbox}/{notice['id']}/read", headers=bearer(mentor)).status_code == 204
        assert client.get(inbox, headers=bearer(mentor)).json()[0]["read_at"]

        south_token = client.post(staff_login, json={**credentials, "institution": south.institution}).json()["access_token"]
        management = choose(south_token, "management").json()["access_token"]
        authorization = {"reference": "Approved synthetic guardian", "channel": "email",
                         "email": "guardian@south.example", "expires_at": "2040-03-01T00:00:00Z"}
        assert client.post(auth_path, headers=bearer(management), json=authorization).status_code == 404
        south_auth = f"/api/v1/staff/management/guardian-authorizations/{south.student_id}"
        assert client.post(south_auth, headers=bearer(management), json=authorization).status_code == 204
        assert client.post(south_auth + "/revoke", headers=bearer(management),
                           json={"reference": authorization["reference"]}).status_code == 204
        audit_export = "/api/v1/staff/audit-summary.csv"
        assert client.get(audit_export, headers=bearer(mentor)).status_code == 403
        audit_report = client.get(audit_export, headers=bearer(management)).raise_for_status()
        assert audit_report.headers["cache-control"] == "no-store"
        assert audit_report.text.splitlines()[0] == "occurred_at,role,module,action"
        assert "guardian_authorization" in audit_report.text
        assert authorization["email"] not in audit_report.text and authorization["reference"] not in audit_report.text
        assert client.get(dashboard, headers=bearer(management)).json()["metrics"]["Students"] == 2

        policy = "/api/v1/staff/management/mentor-policy"
        management_headers = bearer(management)
        analytics = "/api/v1/staff/management/analytics"
        reporting = "/api/v1/staff/reports"
        assert client.get(reporting + "/student-academics", headers=management_headers,
                          params={"student": str(north_peer.student_id)}).raise_for_status().json()["items"] == []
        with owner.connect() as connection:
            foreign_program = connection.scalar(text("SELECT program_id FROM portal.students WHERE id=:id"),
                                                {"id": north_peer.student_id})
        assert client.get(reporting + "/batch-students", headers=management_headers,
                          params={"program": str(foreign_program), "semester": 1}).raise_for_status().json()["items"] == []
        assert client.get(analytics, headers=management_headers).json()["summary"]["students_at_risk"] == 0
        assert client.get(analytics + "/risk", headers=management_headers).json()["items"] == []
        with owner.connect() as connection:
            north_program = connection.scalar(text("SELECT program_id FROM portal.students WHERE id=:student"),
                                              {"student": north_peer.student_id})
        assert client.get(analytics + "/students", headers=management_headers,
                          params={"group": str(north_program)}).json()["items"] == []
        with owner.begin() as connection:
            south_program, semester = connection.execute(text(
                "SELECT program_id,semester FROM portal.students WHERE id=:student"
            ), {"student": south.student_id}).one()
            connection.execute(text("UPDATE portal.students SET semester=:semester WHERE id=:student"),
                               {"semester": semester + 1, "student": south_peer.student_id})
        batch = {"id": str(uuid4()), "audience_code": "batch", "scope_id": str(south_program),
                 "semester": semester, "subject": "Synthetic batch notice", "message": "Selected semester only"}
        available = client.get(audience_path + "/batches", headers=management_headers).raise_for_status().json()
        assert {(row["program_id"], row["semester"]) for row in available} == {
            (str(south_program), semester), (str(south_program), semester + 1)}
        assert client.get(audience_path + "/batches", headers=bearer(mentor)).status_code == 403
        assert client.post(audience_path, headers=management_headers,
                           json={**batch, "scope_id": str(north_program)}).status_code == 404
        assert client.post(audience_path, headers=management_headers, json=batch).status_code == 204
        assert client.post(audience_path, headers=management_headers, json=batch).status_code == 204
        assert client.post(audience_path, headers=management_headers,
                           json={**batch, "semester": semester + 1}).status_code == 409
        for account, sees_notice in ((south, True), (south_peer, False), (north, False)):
            session = client.post("/api/v1/auth/login", json={
                "institution": account.institution, "identifier": account.roll, "password": password,
            }).raise_for_status().json()
            announcements = client.get(news, headers=bearer(session["access_token"])).raise_for_status().json()
            assert (batch["id"] in {item["id"] for item in announcements}) is sees_notice
        batch_report = client.get(audience_path, headers=management_headers).raise_for_status().json()
        assert next(row for row in batch_report if row["id"] == batch["id"])["recipients"] == 1

        assert client.get(policy, headers=management_headers).json() == {"overdue_threshold": None}
        assert client.put(policy, headers=management_headers,
                          json={"overdue_threshold": 3}).status_code == 204
        assert client.get(policy, headers=management_headers).json() == {"overdue_threshold": 3}
        assert client.put(policy, headers=management_headers,
                          json={"overdue_threshold": None}).status_code == 204
        assert client.get(policy, headers=management_headers).json() == {"overdue_threshold": None}

        rotated = client.post("/api/v1/staff/auth/refresh",
                              json={"refresh_token": tokens["refresh_token"]})
        assert rotated.status_code == 200
        assert client.get(dashboard, headers=bearer(rotated.json()["access_token"])).json()["code"] == "mentor"

        with owner.begin() as connection:
            connection.execute(text("UPDATE portal.staff_role_bindings SET active=false WHERE id=:binding"),
                               {"binding": bindings["mentor"]})
        assert client.get(dashboard, headers=bearer(mentor)).status_code == 403
        assert choose(mentor, "mentor").status_code == 403
        assert client.post("/api/v1/staff/auth/logout", headers=bearer(mentor)).status_code == 204
        assert client.get(dashboard, headers=bearer(mentor)).status_code == 401
    owner.dispose()


def test_notice_approval_isolated_and_audited():
    from datetime import UTC, datetime, timedelta

    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    requester, manager, outsider, _ = seed(owner, "approval-" + secrets.token_hex(4), password)
    tokens = {}
    with owner.begin() as connection:
        for account, name, roles in ((requester, "Requester", ("professor", "management")),
                                     (manager, "Manager", ("management",)),
                                     (outsider, "Outside manager", ("management",))):
            params = {"campus": account.institution_id, "user": account.user_id,
                      "name": name, "identifier": account.email}
            connection.execute(text("""
                INSERT INTO portal.staff_profiles (institution_id,user_id,full_name) VALUES (:campus,:user,:name)
            """), params)
            connection.execute(text("""
                INSERT INTO portal.staff_logins (institution_id,user_id,identifier) VALUES (:campus,:user,:identifier)
            """), params)
            for role in roles:
                connection.execute(text("""
                    INSERT INTO portal.staff_role_bindings (institution_id,user_id,role) VALUES (:campus,:user,:role)
                """), {**params, "role": role})
    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secrets.token_urlsafe(48))) as client:
        def headers(token):
            return {"Authorization": f"Bearer {token}"}

        def select(account, role):
            initial = tokens.get(account)
            if initial is None:
                initial = client.post("/api/v1/staff/auth/login", json={
                    "institution": account.institution, "identifier": account.email, "password": password,
                }).json()["access_token"]
            bindings = client.get("/api/v1/staff/workspace", headers=headers(initial)).json()["roles"]
            binding = next(item["id"] for item in bindings if item["code"] == role)
            response = client.put("/api/v1/staff/workspace/role", headers=headers(initial), json={"binding_id": binding})
            assert response.status_code == 200
            tokens[account] = response.json()["access_token"]
            return headers(tokens[account])

        submitter = select(requester, "professor")
        approver = select(manager, "management")
        outside = select(outsider, "management")
        student = headers(client.post("/api/v1/auth/login", json={
            "institution": requester.institution, "identifier": requester.roll, "password": password,
        }).json()["access_token"])
        request_id = str(uuid4())
        approvals = "/api/v1/staff/approvals"
        decision = approvals + f"/{request_id}/decision"
        inbox = "/api/v1/staff/notifications"
        pdf = b"%PDF-1.4\n%%EOF\n"
        attachment = {"filename":"notice.pdf","data":base64.b64encode(pdf).decode()}
        item = {"id": request_id, "kind": "institution_notice", "title": "Demo update",
                "message": "Synthetic message.", "attachment": attachment}
        student_file = f"/api/v1/me/announcements/{request_id}/attachment"
        staff_file = f"/api/v1/staff/notices/{request_id}/attachment"
        assert client.post(approvals, headers=submitter, json={**item,"attachment":{**attachment,"data":"bad"}}).status_code == 422
        assert client.post("/api/v1/staff/auth/login", json={"institution":requester.institution,
                           "identifier":requester.email,"password":"wrong-password"}).status_code == 401
        failures = "/api/v1/staff/audit/sign-in-failures"
        assert client.get(failures,headers=approver).json()[0]["attempts"] == 1
        assert client.get(failures,headers=outside).json() == []
        assert client.get(failures,headers=submitter).status_code == 403
        outcome = {"outcome": "approved", "reason": "Reviewed"}
        assert client.post(approvals, headers=submitter, json=item).status_code == 204
        assert client.post(approvals, headers=submitter, json=item).status_code == 204
        assert client.post(approvals, headers=submitter, json={**item, "message": "Changed"}).status_code == 409
        assert client.get("/api/v1/me/announcements", headers=student).json() == []
        [pending] = client.get(approvals, headers=approver).json()
        assert pending["may_decide"] and pending["has_attachment"]
        assert client.get(student_file,headers=student).status_code == 404
        assert client.get(staff_file,headers=outside).status_code == 404
        assert client.get(staff_file,headers=approver).content == pdf
        assert client.post(approvals,headers=submitter,json={**item,"attachment":None}).status_code == 409
        [notice] = client.get(inbox, headers=approver).json()
        assert notice["kind"] == "approval_requested"
        assert client.get(approvals, headers=outside).json() == []
        assert client.put(inbox + f"/{notice['id']}/read", headers=outside).status_code == 404
        assert client.put(inbox + f"/{notice['id']}/read", headers=approver).status_code == 204
        assert client.put(decision, headers=outside, json=outcome).status_code == 404
        assert client.put(decision, headers=submitter, json=outcome).status_code == 403
        requester_management = select(requester, "management")
        assert client.put(decision, headers=requester_management, json=outcome).status_code == 404
        assert client.put(decision, headers=approver, json=outcome).status_code == 204
        assert client.put(decision, headers=approver, json=outcome).status_code == 204
        assert client.put(decision, headers=approver, json={**outcome, "outcome": "rejected"}).status_code == 409
        assert client.get(inbox, headers=requester_management).json() == []
        submitter = select(requester, "professor")
        assert [n["kind"] for n in client.get(inbox, headers=submitter).json()] == ["approval_decided"]
        events = client.get("/api/v1/staff/audit", headers=approver).json()
        assert [(e["action"], e["after_state"]) for e in events if e["module"]=="approvals"] == [
            ("decide", "approved"), ("submit", "pending"),
        ]
        assert {e["action"] for e in events if e["module"]=="communications"} == {
            "attach_notice_pdf","download_notice_pdf",
        }
        assert client.get(student_file,headers=student).content == pdf
        with owner.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM portal.student_notice_downloads WHERE notice_id=:id"),
                                     {"id":request_id}) == 1
        assert client.get("/api/v1/staff/audit", headers=outside).json() == []
        assert client.get("/api/v1/staff/audit", headers=submitter).status_code == 403
        assert [n["kind"] for n in client.get("/api/v1/me/notifications", headers=student).json()] == ["announcement_published"]
        assert [n["title"] for n in client.get("/api/v1/me/announcements", headers=student).json()] == ["Demo update"]
        later = {**item, "id": str(uuid4()), "title": "Later notice",
                 "publish_at": (datetime.now(UTC) + timedelta(days=1)).isoformat()}
        assert client.post(approvals, headers=submitter, json=later).status_code == 204
        assert client.put(f"{approvals}/{later['id']}/decision", headers=approver, json=outcome).status_code == 204
        assert len(client.get("/api/v1/me/notifications", headers=student).json()) == 1
        assert len(client.get("/api/v1/me/announcements", headers=student).json()) == 1
        assert client.get(f"/api/v1/me/announcements/{later['id']}/attachment",headers=student).status_code == 404
    owner.dispose()


def test_staff_teaching_course_and_result_publication():
    from datetime import UTC, datetime, timedelta
    from scripts.seed_demo import seed as seed_demo

    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    campus = "staff-academics-" + secrets.token_hex(4)
    seed_demo(owner, password, ((campus, "Synthetic College", ("Student One", "Student Two")),))
    with owner.begin() as connection:
        campus_id = connection.scalar(text("SELECT id FROM portal.institutions WHERE slug=:slug"), {"slug": campus})
        person = connection.scalar(text("""
            SELECT l.user_id FROM portal.student_logins l WHERE l.institution_id=:campus AND l.identifier='demo-reviewer'
        """), {"campus": campus_id})
        approver = connection.scalar(text("INSERT INTO portal.users(password_hash) SELECT password_hash FROM portal.users WHERE id=:id RETURNING id"),
                                     {"id": person})
        connection.execute(text("INSERT INTO portal.memberships(institution_id,user_id) VALUES (:campus,:user)"),
                           {"campus": campus_id, "user": approver})
        for user, login, roles in ((person, "demo-reviewer", ("professor","exam_cell","support","finance")),
                                    (approver, "approver", ("management","support"))):
            params = {"campus": campus_id, "user": user, "login": login}
            connection.execute(text("""
                INSERT INTO portal.staff_profiles(institution_id,user_id,full_name) VALUES(:campus,:user,:login)
            """), params)
            connection.execute(text("""
                INSERT INTO portal.staff_logins(institution_id,user_id,identifier) VALUES(:campus,:user,:login)
            """), params)
            for role in roles:
                connection.execute(text("""
                    INSERT INTO portal.staff_role_bindings(institution_id,user_id,role) VALUES(:campus,:user,:role)
                """), {**params, "role": role})
        params = {"campus": campus_id, "user": person}
        [visible_offering, other_offering] = connection.scalars(text("""
            SELECT id FROM portal.course_offerings WHERE institution_id=:campus AND published ORDER BY id LIMIT 2
        """), params).all()
        student_id = connection.scalar(text("""
            SELECT user_id FROM portal.student_logins WHERE institution_id=:campus AND identifier='cse001'
        """), params)
        params.update({"offering": visible_offering, "student": student_id})
        connection.execute(text("""
            INSERT INTO portal.staff_department_scope(institution_id,user_id,binding_id,department_id)
              SELECT DISTINCT b.institution_id,b.user_id,b.id,c.department_id FROM portal.staff_role_bindings b
              JOIN portal.courses c USING(institution_id) WHERE b.institution_id=:campus AND b.user_id=:user AND b.role='exam_cell'
        """), params)
        connection.execute(text("""
            INSERT INTO portal.staff_offering_scope(institution_id,user_id,binding_id,offering_id)
              SELECT institution_id,user_id,id,:offering FROM portal.staff_role_bindings
              WHERE institution_id=:campus AND user_id=:user AND role='professor'
        """), params)
        new_course = connection.scalar(text("""
            INSERT INTO portal.courses(institution_id,department_id,code,title,syllabus)
            SELECT institution_id,department_id,'SYNTH','Synthetic Course','Synthetic syllabus'
            FROM portal.courses WHERE institution_id=:campus ORDER BY id LIMIT 1 RETURNING id
        """), params)
        draft_offering = connection.scalar(text("""
            INSERT INTO portal.course_offerings(institution_id,course_id,semester_id)
            SELECT institution_id,:course,semester_id FROM portal.course_offerings
              WHERE institution_id=:campus AND id=:offering RETURNING id
        """), {**params, "course": new_course})
        connection.execute(text("""
            INSERT INTO portal.staff_offering_scope(institution_id,user_id,binding_id,offering_id)
              SELECT institution_id,user_id,id,:draft FROM portal.staff_role_bindings
              WHERE institution_id=:campus AND user_id=:user AND role='professor'
        """), {**params, "draft": draft_offering})
        result_id = connection.scalar(text("""
            INSERT INTO portal.term_results(institution_id,user_id,semester_id,version,gpa_scale,sgpa)
              SELECT institution_id,:student,semester_id,99,10,8 FROM portal.course_offerings
              WHERE institution_id=:campus AND id=:offering RETURNING id
        """), params)
        connection.execute(text("""
            INSERT INTO portal.term_result_lines(institution_id,result_id,user_id,semester_id,offering_id,
                  course_code,course_title,internal_marks,external_marks,total_marks,grade)
              SELECT o.institution_id,:result,:student,o.semester_id,o.id,c.code,c.title,20,60,80,'A'
              FROM portal.course_offerings o JOIN portal.courses c
              ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
              WHERE o.institution_id=:campus AND o.id=:offering
        """), {**params, "result": result_id})
        invoice = connection.scalar(text("""
            INSERT INTO portal.fee_invoices(institution_id,user_id,reference,description,due_on,amount_paise)
            VALUES (:campus,:student,'TEST-TRANSFER','Synthetic invoice',current_date,12500) RETURNING id
        """), params)
        payment = connection.scalar(text("""
            INSERT INTO portal.fee_payments(institution_id,id,invoice_id,user_id,amount_paise,method,mode,proof)
            VALUES (:campus,gen_random_uuid(),:invoice,:student,12500,'bank_transfer','offline',:proof) RETURNING id
        """), {**params, "invoice": invoice, "proof": b"%PDF-1.4\n%%EOF\n"})
        ticket_id = connection.scalar(text("""
            INSERT INTO portal.support_tickets(institution_id,id,user_id,assignee_id,category,subject,body)
            VALUES (:campus,gen_random_uuid(),:student,:user,'technical','Synthetic ticket','Synthetic body') RETURNING id
        """), params)

    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secrets.token_urlsafe(48),
                               demo_enabled=True)) as client:
        def headers(token):
            return {"Authorization": f"Bearer {token}"}

        def login(identifier, *, staff=True):
            path = "/api/v1/staff/auth/login" if staff else "/api/v1/auth/login"
            return client.post(path, json={"institution": campus, "identifier": identifier,
                                          "password": password}).raise_for_status().json()["access_token"]

        def select(token, code):
            roles = client.get("/api/v1/staff/workspace", headers=headers(token)).raise_for_status().json()["roles"]
            binding_id = next(role["id"] for role in roles if role["code"] == code)
            return client.put("/api/v1/staff/workspace/role", headers=headers(token),
                              json={"binding_id": binding_id}).raise_for_status().json()["access_token"]

        professor = select(login("demo-reviewer"), "professor")
        management = headers(select(login("approver"), "management"))
        student = headers(login("CSE001", staff=False))
        legacy_staff = headers(login("demo-reviewer", staff=False))
        assert client.get("/api/v1/staff/assessments", headers=legacy_staff).status_code == 403
        courses = client.get("/api/v1/staff/assessments", headers=headers(professor)).raise_for_status().json()["courses"]
        assert [row["id"] for row in courses] == [str(visible_offering)]
        draft = {"offering_id": str(other_offering), "title": "Scoped assignment", "instructions": "Synthetic",
                 "due_at": (datetime.now(UTC) + timedelta(days=2)).isoformat(),
                 "maximum_marks": 20, "file_types": ["pdf"]}
        assignment_id = str(uuid4())
        path = f"/api/v1/staff/assignments/{assignment_id}"
        student_assignment = f"/api/v1/me/assignments/{assignment_id}"
        assert client.put(path + "/draft", headers=headers(professor), json=draft).status_code == 404
        assert client.put(path + "/draft", headers=headers(professor),
                          json={**draft, "offering_id": str(visible_offering)}).status_code == 204
        assert client.get(student_assignment, headers=student).status_code == 404
        assert client.put(path + "/publish", headers=headers(professor)).status_code == 204
        visible_assignment = client.get(student_assignment, headers=student).raise_for_status().json()
        assert visible_assignment["title"] == draft["title"]
        assert visible_assignment["instructions"] == draft["instructions"]
        with owner.connect() as connection:
            saved = connection.execute(text("""
                SELECT title,published FROM portal.assignments WHERE institution_id=:campus AND id=:id
            """), {"campus": campus_id, "id": assignment_id}).one()
            assert saved == (draft["title"], True)

        def approve(requester, kind, target):
            request_id = str(uuid4())
            assert client.post("/api/v1/staff/approvals", headers=headers(requester),
                               json={"id": request_id, "kind": kind, "target": str(target)}).status_code == 204
            assert client.put(f"/api/v1/staff/approvals/{request_id}/decision", headers=management,
                              json={"outcome": "approved", "reason": "Verified"}).status_code == 204

        approve(professor, "course_publication", draft_offering)
        exam_cell = select(professor, "exam_cell")
        assert client.get(f"/api/v1/me/results/{result_id}", headers=student).status_code == 404
        stale_request = str(uuid4())
        stale_path = f"/api/v1/staff/approvals/{stale_request}/decision"
        assert client.post("/api/v1/staff/approvals", headers=headers(exam_cell),
                           json={"id": stale_request, "kind": "result_publication",
                                 "target": str(result_id)}).status_code == 204
        with owner.begin() as connection:
            connection.execute(text("""
                UPDATE portal.term_result_lines SET total_marks=81
                WHERE institution_id=:campus AND result_id=:result
            """), {"campus": campus_id, "result": result_id})
        assert client.put(stale_path, headers=management,
                          json={"outcome": "approved", "reason": "Verified"}).status_code == 409
        assert client.put(stale_path, headers=management,
                          json={"outcome": "changes_requested", "reason": "Marks changed"}).status_code == 204
        approve(exam_cell, "result_publication", result_id)
        assert client.get(f"/api/v1/me/results/{result_id}", headers=student).status_code == 200
        finance_token = select(exam_cell, "finance")
        finance = headers(finance_token)
        assert str(payment) in {row["id"] for row in client.get("/api/v1/staff/fees/offline", headers=finance).json()}
        transfer = f"/api/v1/staff/fees/offline/{payment}"
        assert client.get(transfer + "/proof", headers=management).status_code == 403
        assert client.get(transfer + "/proof", headers=finance).content.startswith(b"%PDF")
        assert client.put(transfer + "/decision", headers=finance,
                          json={"settled": True, "note": "Verified synthetic transfer"}).status_code == 204
        with owner.begin() as connection:
            connection.execute(text("""
                INSERT INTO portal.support_category_routes(institution_id,category,assignee_id)
                SELECT institution_id,category,:recipient FROM portal.support_tickets WHERE id=:ticket
            """), {"ticket":ticket_id,"recipient":approver})
        operator = headers(select(finance_token, "support"))
        assert [row["id"] for row in client.get("/api/v1/staff/support", headers=operator).json()] == [str(ticket_id)]
        assert client.get(f"/api/v1/staff/support/{ticket_id}", headers=management).status_code == 403
        support_path = f"/api/v1/staff/support/{ticket_id}"
        [recipient] = client.get(support_path,headers=operator).raise_for_status().json()["assignees"]
        assert recipient["user_id"] == str(approver)
        escalation = {"id":str(uuid4()),"action":"assigned","detail":"Synthetic escalation","assignee_id":str(approver)}
        assert client.post(support_path+"/actions",headers=operator,json=escalation).status_code == 200
        assert client.get(support_path,headers=operator).status_code == 404
        operator = headers(select(login("approver"), "support"))
        reply = {"id": str(uuid4()), "action": "resolved", "detail": "Synthetic resolution"}
        assert client.post(f"/api/v1/staff/support/{ticket_id}/actions", headers=operator, json=reply).status_code == 200
        student_actions = f"/api/v1/me/support/{ticket_id}/actions"
        for action, detail in (("closed","Resolution confirmed"),("feedback","Helpful response")):
            response = client.post(student_actions,headers=student,json={"id":str(uuid4()),"action":action,"detail":detail})
            assert response.status_code == 200, response.text
        final_ticket = client.get(f"/api/v1/staff/support/{ticket_id}",headers=operator).raise_for_status().json()
        assert final_ticket["status"] == "closed" and final_ticket["feedback"] == "Helpful response"
        inbox = client.get("/api/v1/me/notifications", headers=student).raise_for_status().json()
        assert {"assignment_published", "result_published", "support_response", "payment_outcome"} <= {n["kind"] for n in inbox}
        audit = client.get("/api/v1/staff/audit", headers=management).raise_for_status().json()
        assert {"assignment", "support", "approvals", "finance"} <= {row["module"] for row in audit}
    owner.dispose()
