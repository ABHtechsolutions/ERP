import os
import secrets
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import create_app
from scripts.seed_demo import seed
from scripts.seed_staff_demo import add_staff


def test_scoped_marks_review_and_management_publication():
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    campus = "marks-" + secrets.token_hex(4)
    other = campus + "-other"
    seed(owner, password, ((campus, "Marks College", ("Learner One",)),
                           (other, "Other College", ("Other Learner",))))
    with owner.begin() as connection:
        institution = connection.scalar(text("SELECT id FROM portal.institutions WHERE slug=:slug"), {"slug": campus})
        foreign = connection.scalar(text("SELECT id FROM portal.institutions WHERE slug=:slug"), {"slug": other})
        for name, roles in (("cell", ("exam_cell",)), ("faculty", ("assistant_professor","hod")),
                            ("reviewer", ("hod",)), ("manager", ("management",)), ("unassigned", ("professor",))):
            user = add_staff(connection, institution, name, name, password, roles)
            params = {"campus": institution, "user": user}
            if name in ("cell","faculty","reviewer"):
                connection.execute(text("""
                    INSERT INTO portal.staff_department_scope
                    SELECT b.institution_id,b.user_id,b.id,d.id FROM portal.staff_role_bindings b
                    JOIN portal.departments d USING(institution_id)
                    WHERE b.institution_id=:campus AND b.user_id=:user AND b.role IN ('exam_cell','hod')
                """), params)
            if name == "faculty":
                connection.execute(text("""
                    INSERT INTO portal.staff_offering_scope
                    SELECT b.institution_id,b.user_id,b.id,o.id FROM portal.staff_role_bindings b
                    JOIN portal.course_offerings o USING(institution_id)
                    WHERE b.institution_id=:campus AND b.user_id=:user AND b.role='assistant_professor'
                """), params)
        add_staff(connection, foreign, "cell", "Other Exam Cell", password, ("exam_cell",))

    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secrets.token_urlsafe(48),
                               demo_enabled=True)) as client:
        def login(name, role=None, institution=campus):
            base = "/api/v1/staff/auth" if role else "/api/v1/auth"
            result = client.post(base+"/login",json={"institution":institution,"identifier":name,
                                                    "password":password}).raise_for_status().json()
            headers = {"Authorization": f"Bearer {result['access_token']}"}
            if role:
                workspace = client.get("/api/v1/staff/workspace",headers=headers).raise_for_status().json()
                binding = next(row["id"] for row in workspace["roles"] if row["code"]==role)
                result = client.put("/api/v1/staff/workspace/role",headers=headers,
                                    json={"binding_id":binding}).raise_for_status().json()
                headers = {"Authorization": f"Bearer {result['access_token']}"}
            return headers

        exam = login("cell","exam_cell")
        outside = login("cell","exam_cell",other)
        faculty = login("faculty","assistant_professor")
        self_reviewer = login("faculty","hod")
        reviewer = login("reviewer","hod")
        manager = login("manager","management")
        unassigned = login("unassigned","professor")
        student = login("CSE001")
        base = "/api/v1/staff/marks"
        candidate = client.get(base+"/candidates",headers=exam).raise_for_status().json()[0]
        target = str(uuid4())
        payload = {"id":target,"student_id":candidate["student_id"],"semester_id":candidate["semester_id"],"gpa_scale":"10"}
        assert client.post(base,headers=outside,json=payload).status_code==404
        assert client.post(base,headers=exam,json=payload).status_code==204
        assert client.post(base,headers=exam,json=payload).status_code==204
        assert client.get(base,headers=unassigned).json()==[]
        rows = client.get(base,headers=faculty).raise_for_status().json()
        assert rows and all(r["result_id"]==target for r in rows)
        request_id = str(uuid4())
        approval = {"id":request_id,"kind":"result_publication","target":target}
        assert client.post("/api/v1/staff/approvals",headers=exam,json=approval).status_code==409
        assert client.get(f"/api/v1/me/results/{target}",headers=student).status_code==404
        grade_policy = base + "/grade-policy"
        bands = {"bands": [{"grade": "A", "minimum": 80}, {"grade": "F", "minimum": 0}]}
        assert client.put(grade_policy, headers=reviewer, json=bands).status_code == 403
        assert client.put(grade_policy, headers=manager, json={"bands": bands["bands"][:1]}).status_code == 422
        assert client.put(grade_policy, headers=manager, json=bands).status_code == 204
        assert client.get(grade_policy, headers=exam).json() == bands
        assert client.get(grade_policy, headers=outside).json() == {"bands": []}
        for row in rows:
            path = base+f"/{target}/offerings/{row['offering_id']}"
            assert client.put(path,headers=exam,json={"action":"limits","value":"40","external_limit":"60"}).status_code==204
            assert client.put(path,headers=unassigned,json={"action":"submit","value":"32"}).status_code==404
            assert client.put(path,headers=faculty,json={"action":"submit","value":"41"}).status_code==422
            assert client.put(path,headers=faculty,json={"action":"submit","value":"32"}).status_code==204
            assert client.put(path,headers=self_reviewer,json={"action":"accept"}).status_code==404
            assert client.put(path,headers=reviewer,json={"action":"return"}).status_code==204
            assert client.put(path,headers=faculty,json={"action":"submit","value":"30.50"}).status_code==204
            assert client.put(path,headers=reviewer,json={"action":"accept"}).status_code==204
            mismatch = client.put(path, headers=exam, json={"action":"finalize","value":"58","grade":"F"})
            assert mismatch.status_code == 422 and "grading bands" in mismatch.json()["detail"]
            assert client.put(path,headers=exam,json={"action":"finalize","value":"58","grade":"A"}).status_code==204
        assert client.post("/api/v1/staff/approvals",headers=exam,json=approval).status_code==204
        assert client.put(path,headers=exam,json={"action":"finalize","value":"59","grade":"A"}).status_code==409
        assert client.get(f"/api/v1/me/results/{target}",headers=student).status_code==404
        decision = {"outcome":"approved","reason":"Synthetic sign-off"}
        assert client.put(f"/api/v1/staff/approvals/{request_id}/decision",headers=manager,json=decision).status_code==204
        assert client.get(f"/api/v1/me/results/{target}",headers=student).status_code==200
        assert client.put(path,headers=exam,json={"action":"finalize","value":"59","grade":"A"}).status_code==409
        correction = str(uuid4())
        assert client.post(base,headers=exam,json={**payload,"id":correction}).status_code==204
        assert client.get(f"/api/v1/me/results/{target}",headers=student).status_code==200
        assert client.get(f"/api/v1/me/results/{correction}",headers=student).status_code==404
    owner.dispose()
