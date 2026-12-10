import os
import secrets
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import create_app
from scripts.seed_demo import seed
from scripts.seed_staff_demo import add_staff


def test_management_routes_new_tickets_to_active_staff_and_escalates():
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    campus = "routes-" + secrets.token_hex(4)
    other_campus = campus + "-outside"
    seed(owner, password, ((campus, "Route College", ("Learner",)), (other_campus, "Outside College", ("Other",))))
    with owner.begin() as connection:
        institution = connection.scalar(text("SELECT id FROM portal.institutions WHERE slug=:slug"), {"slug": campus})
        outside = connection.scalar(text("SELECT id FROM portal.institutions WHERE slug=:slug"), {"slug": other_campus})
        add_staff(connection, institution, "manager", "Manager", password, ("management",))
        responder = add_staff(connection, institution, "support", "Responder One", password, ("support",))
        alternate = add_staff(connection, institution, "alternate", "Responder Two", password, ("support",))
        add_staff(connection, outside, "manager", "Other Manager", password, ("management",))

    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secrets.token_urlsafe(48), demo_enabled=True)) as client:
        def login(identifier, role=None, school=campus):
            base = "/api/v1/staff" if role else "/api/v1"
            token = client.post(base + "/auth/login", json={
                "institution": school, "identifier": identifier, "password": password,
            }).raise_for_status().json()["access_token"]
            headers = {"Authorization": "Bearer " + token}
            if role:
                roles = client.get("/api/v1/staff/workspace", headers=headers).raise_for_status().json()["roles"]
                token = client.put("/api/v1/staff/workspace/role", headers=headers, json={
                    "binding_id": next(row["id"] for row in roles if row["code"] == role),
                }).raise_for_status().json()["access_token"]
            return {"Authorization": "Bearer " + token}

        manager = login("manager", "management")
        outsider = login("manager", "management", other_campus)
        staff = login("support", "support")
        next_staff = login("alternate", "support")
        student = login("CSE001")
        routes = "/api/v1/staff/management/support-routes"
        settings = client.get(routes, headers=manager).raise_for_status().json()
        assert {row["id"] for row in settings["responders"]} == {str(responder), str(alternate)}
        route = {"category": "technical", "responder": str(responder), "enabled": True}
        assert client.put(routes, headers=staff, json=route).status_code == 403
        assert client.put(routes, headers=outsider, json=route).status_code == 404
        assert client.put(routes, headers=manager, json=route).status_code == 204
        assert client.put(routes, headers=manager, json=route).status_code == 204
        assert client.put(routes, headers=manager, json={**route, "responder": str(alternate)}).status_code == 204
        ticket = {"id": str(uuid4()), "category": "technical", "subject": "Synthetic routing",
                  "body": "Please check the synthetic screen."}
        assert client.post("/api/v1/me/support", headers=student, json=ticket).is_success
        path = "/api/v1/staff/support/" + ticket["id"]
        one = client.get(path, headers=staff)
        current, successor = (staff, next_staff) if one.status_code == 200 else (next_staff, staff)
        target = str(alternate) if current is staff else str(responder)
        transfer = {"id": str(uuid4()), "action": "assigned", "assignee_id": target, "detail": "Escalate to second responder"}
        assert client.post(path + "/actions", headers=current, json=transfer).status_code == 200
        assert client.get(path, headers=current).status_code == 404
        assert client.get(path, headers=successor).status_code == 200
        assert client.post(path + "/actions", headers=successor, json={
            "id": str(uuid4()), "action": "resolved", "detail": "Resolved synthetic issue",
        }).status_code == 200
        student_path = "/api/v1/me/support/" + ticket["id"]
        assert client.get(student_path, headers=student).json()["status"] == "resolved"
        for action in ("closed", "feedback"):
            assert client.post(student_path + "/actions", headers=student, json={
                "id": str(uuid4()), "action": action, "detail": "Synthetic " + action,
            }).status_code == 200
        assert client.get(path, headers=successor).json()["feedback"] == "Synthetic feedback"
        audit = client.get("/api/v1/staff/audit", headers=manager).raise_for_status().json()
        assert sum(row["action"] == "category_route" for row in audit) == 2
    owner.dispose()
