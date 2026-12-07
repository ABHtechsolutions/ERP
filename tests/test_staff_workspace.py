import os
import secrets

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import create_app
from scripts.seed_students import seed


def test_staff_session_has_one_active_tenant_role():
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    north, north_peer, south, _ = seed(owner, "staff-" + secrets.token_hex(4), password)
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
        south_token = client.post(staff_login, json={**credentials, "institution": south.institution}).json()["access_token"]
        management = choose(south_token, "management").json()["access_token"]
        assert client.get(dashboard, headers=bearer(management)).json()["metrics"]["Students"] == 2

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
