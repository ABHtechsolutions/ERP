import os
import secrets
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import create_app
from scripts.seed_demo import seed
from scripts.seed_staff_demo import add_staff


def test_sections_and_department_notices_use_explicit_tenant_scope():
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    school = "sections-" + secrets.token_hex(4)
    foreign = school + "-outside"
    seed(owner, password, ((school, "Sections College", ("Learner One", "Learner Two")),
                           (foreign, "Outside College", ("Outside Learner",))))
    with owner.begin() as connection:
        campus = connection.scalar(text("SELECT id FROM portal.institutions WHERE slug=:slug"), {"slug": school})
        other = connection.scalar(text("SELECT id FROM portal.institutions WHERE slug=:slug"), {"slug": foreign})
        program, semester = connection.execute(text(
            "SELECT program_id,semester FROM portal.students WHERE institution_id=:campus ORDER BY id LIMIT 1"
        ), {"campus": campus}).one()
        department = connection.scalar(text("SELECT id FROM portal.departments WHERE institution_id=:campus LIMIT 1"), {"campus": campus})
        add_staff(connection, campus, "manager", "Manager", password, ("management",))
        coordinator = add_staff(connection, campus, "coordinator", "Coordinator", password, ("academic_coordinator",))
        add_staff(connection, campus, "unassigned", "Unassigned Coordinator", password, ("academic_coordinator",))
        add_staff(connection, other, "manager", "Other Manager", password, ("management",))
        connection.execute(text("""
            INSERT INTO portal.staff_department_scope
            SELECT institution_id,user_id,id,:department FROM portal.staff_role_bindings
            WHERE (institution_id,user_id,role)=(:campus,:user,'academic_coordinator')
        """), {"campus": campus, "user": coordinator, "department": department})

    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secrets.token_urlsafe(48), demo_enabled=True)) as client:
        def login(name, role=None, institution=school):
            base = "/api/v1/staff" if role else "/api/v1"
            token = client.post(base + "/auth/login", json={
                "institution": institution, "identifier": name, "password": password,
            }).raise_for_status().json()["access_token"]
            header = {"Authorization": "Bearer " + token}
            if role:
                roles = client.get("/api/v1/staff/workspace", headers=header).raise_for_status().json()["roles"]
                token = client.put("/api/v1/staff/workspace/role", headers=header,
                                  json={"binding_id": next(row["id"] for row in roles if row["code"] == role)}).json()["access_token"]
            return {"Authorization": "Bearer " + token}

        manager = login("manager", "management")
        legacy_record = uuid4()
        with owner.begin() as connection:
            connection.execute(text("""INSERT INTO portal.legacy_decision_audit
                (institution_id,actor_id,service,record_id,before_status,after_status)
                VALUES(:campus,:actor,'leave_requests',:record,'pending','approved')"""),
                {"campus":campus,"actor":coordinator,"record":legacy_record})
        audit_path = "/api/v1/staff/audit/legacy-decisions"
        assert client.get(audit_path,headers=manager).json()[0]["record_id"] == str(legacy_record)
        outsider = login("manager", "management", foreign)
        staff = login("coordinator", "academic_coordinator")
        assert client.get(audit_path,headers=outsider).json() == []
        assert client.get(audit_path,headers=staff).status_code == 403
        assert client.get(audit_path,headers=manager,params={"offset":1}).json() == []
        unassigned = login("unassigned", "academic_coordinator")
        student = login("CSE001")
        foreign_student = login("CSE001", institution=foreign)
        base = "/api/v1/staff/academic"
        structure = client.get(base + "/structure",headers=manager).raise_for_status().json()
        assert str(department) in {row["id"] for row in structure["departments"]}
        assert str(department) not in {row["id"] for row in client.get(base + "/structure",headers=outsider).json()["departments"]}
        assert client.get(base + "/structure",headers=staff).json()["departments"] == []
        assert client.get(base + "/structure", headers=staff).json()["programs"] == []
        mapping = base + f"/programs/{program}/department"
        assert client.put(mapping, headers=staff, json={"department": str(department)}).status_code == 403
        assert client.put(mapping, headers=outsider, json={"department": str(department)}).status_code == 404
        assert client.put(mapping, headers=manager, json={"department": str(department)}).status_code == 204
        assert client.put(mapping, headers=manager, json={"department": str(department)}).status_code == 204
        assert client.get(base + "/structure", headers=staff).json()["programs"][0]["program_id"] == str(program)
        section = {"id": str(uuid4()), "program": str(program), "term": semester, "label": "A", "enabled": True}
        path = base + "/sections"
        assert client.put(path, headers=unassigned, json=section).status_code == 404
        assert client.put(path, headers=staff, json=section).status_code == 204
        assert client.put(path, headers=staff, json=section).status_code == 204
        assert client.put(path, headers=staff, json={**section, "id": str(uuid4())}).status_code == 409
        roster = path + "/" + section["id"] + "/students"
        assert client.get(roster, headers=unassigned).json() == []
        candidates = client.get(roster, headers=staff).raise_for_status().json()
        assert len(candidates) == 2
        member = roster + "/" + candidates[0]["student_id"]
        assert client.put(member, headers=staff, json={"enabled": True}).status_code == 204
        assert client.put(member, headers=staff, json={"enabled": True}).status_code == 204
        assert client.get(path, headers=staff).json()[0]["students"] == 1
        assert client.put(path, headers=staff, json={**section, "enabled": False}).status_code == 204
        assert client.put(roster + "/" + candidates[1]["student_id"], headers=staff, json={"enabled": True}).status_code == 404
        assert client.put(member, headers=staff, json={"enabled": False}).status_code == 204
        assert client.get(path, headers=staff).json()[0]["students"] == 0
        notice = {"id": str(uuid4()), "audience_code": "department", "scope_id": str(department),
                  "subject": "Department notice", "message": "Synthetic notice for the mapped program"}
        notices = "/api/v1/staff/targeted-notices"
        assert client.post(notices, headers=outsider, json=notice).status_code == 404
        assert client.post(notices, headers=manager, json=notice).status_code == 204
        assert client.post(notices, headers=manager, json=notice).status_code == 204
        news = "/api/v1/me/announcements"
        assert notice["id"] in {row["id"] for row in client.get(news, headers=student).json()}
        assert notice["id"] not in {row["id"] for row in client.get(news, headers=foreign_student).json()}
        assert client.get(notices, headers=manager).json()[0]["recipients"] == 2
        # Delivered recipients retain access when later organization changes affect future notices.
        assert client.put(mapping, headers=manager, json={"department": None}).status_code == 204
        future = {**notice, "id": str(uuid4())}
        assert client.post(notices, headers=manager, json=future).status_code == 204
        assert future["id"] not in {row["id"] for row in client.get(news, headers=student).json()}
        assert notice["id"] in {row["id"] for row in client.get(news, headers=student).json()}
    owner.dispose()
