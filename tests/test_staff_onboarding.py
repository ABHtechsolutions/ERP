import os
import secrets
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.main import create_app
from scripts.seed_staff_demo import add_staff
from scripts.seed_students import seed


def test_staff_invitation_activation_and_role_revocation():
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    secret = secrets.token_urlsafe(24)
    north, _, south, _ = seed(owner, "staff-invite-" + secrets.token_hex(4), secret)
    with owner.begin() as connection:
        add_staff(connection, north.institution_id, "admin", "North Admin", secret, ("user_admin",))
        add_staff(connection, south.institution_id, "admin", "South Admin", secret, ("user_admin",))
        manager = add_staff(connection, north.institution_id, "manager", "Manager", secret, ("management",))

    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secrets.token_urlsafe(48))) as client:
        def headers(token):
            return {"Authorization": f"Bearer {token}"}

        def login(campus, identifier, password):
            return client.post("/api/v1/staff/auth/login", json={
                "institution": campus, "identifier": identifier, "password": password,
            })

        def select(token, role):
            roles = client.get("/api/v1/staff/workspace", headers=headers(token)).raise_for_status().json()["roles"]
            role_id = next(item["id"] for item in roles if item["code"] == role)
            return client.put("/api/v1/staff/workspace/role", headers=headers(token),
                              json={"binding_id": role_id}).raise_for_status().json()["access_token"]

        admin = headers(select(login(north.institution,"admin",secret).raise_for_status().json()["access_token"],"user_admin"))
        outside = headers(select(login(south.institution,"admin",secret).raise_for_status().json()["access_token"],"user_admin"))
        audit = headers(select(login(north.institution,"manager",secret).raise_for_status().json()["access_token"],"management"))
        invite = {"id":str(uuid4()),"full_name":"Synthetic Faculty","email":"faculty@example.test",
                  "staff_identifier":"EMP-010","role":"assistant_professor"}
        path = "/api/v1/staff/invitations"
        assert client.put(path, headers=audit, json=invite).status_code == 403
        assert client.put(path, headers=admin, json={**invite,"role":"management"}).status_code == 422
        first = client.put(path, headers=admin, json=invite).raise_for_status().json()
        current = client.put(path, headers=admin, json=invite).raise_for_status().json()
        assert current["invitation_id"] == invite["id"]
        accounts = "/api/v1/staff/accounts"
        records = client.get(accounts, headers=admin).raise_for_status().json()
        faculty = next(item for item in records if item["invitation_id"] == invite["id"])
        user = faculty["user_id"]
        assert not faculty["active"]
        assert user not in {item["user_id"] for item in client.get(accounts, headers=outside).json()}
        status = accounts + "/" + user + "/status"
        assert client.put(status, headers=admin, json={"enabled":True}).status_code == 409
        assert client.put(status, headers=outside, json={"enabled":True}).status_code == 404
        claim = "/api/v1/staff-invitations/" + invite["id"] + "/claim"
        password = secrets.token_urlsafe(24)
        assert client.post(claim, json={"token":first["token"],"password":password}).status_code == 404
        assert client.post(claim, json={"token":current["token"],"password":password}).status_code == 204
        assert client.post(claim, json={"token":current["token"],"password":password}).status_code == 404
        assert login(north.institution,"emp-010",password).status_code == 401
        assert client.put(status, headers=admin, json={"enabled":True}).status_code == 204
        assert client.put(f"{accounts}/{manager}/roles", headers=admin,
                          json={"role":"finance","enabled":True}).status_code == 404
        roles = accounts + "/" + user + "/roles"
        assert client.put(roles, headers=admin, json={"role":"mentor","enabled":True}).status_code == 204
        signed_in = login(north.institution,"faculty@example.test",password).raise_for_status().json()["access_token"]
        assistant = headers(select(signed_in,"assistant_professor"))
        assert client.get("/api/v1/staff/dashboard", headers=assistant).status_code == 200
        assert client.put(roles, headers=admin, json={"role":"assistant_professor","enabled":False}).status_code == 204
        assert client.get("/api/v1/staff/dashboard", headers=assistant).status_code == 401
        assert client.put(status, headers=admin, json={"enabled":False}).status_code == 204
        assert login(north.institution,"emp-010",password).status_code == 401
        events = client.get("/api/v1/staff/audit", headers=audit).raise_for_status().json()
        assert {e["action"] for e in events if e["module"]=="staff_accounts"} == {
            "invite","activation","grant_role","revoke_role",
        }
    owner.dispose()
