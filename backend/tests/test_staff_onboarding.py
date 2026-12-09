import base64
import hmac
import os
import secrets
import time
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import create_app
from scripts.seed_staff_demo import add_staff
from scripts.seed_students import seed


def test_staff_invitation_activation_and_role_revocation(tmp_path, monkeypatch):
    invite_outbox = tmp_path / "invitations"
    recovery_outbox = tmp_path / "recovery"
    monkeypatch.setenv("PORTAL_STAFF_MFA_KEY", secrets.token_urlsafe(48))
    monkeypatch.setenv("PORTAL_DEMO_STAFF_INVITATION_DIRECTORY", str(invite_outbox))
    monkeypatch.setenv("PORTAL_DEMO_RECOVERY_DIRECTORY", str(recovery_outbox))
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    secret = secrets.token_urlsafe(24)
    north, _, south, _ = seed(owner, "staff-invite-" + secrets.token_hex(4), secret)
    with owner.begin() as connection:
        connection.execute(text("UPDATE portal.institutions SET demo_only=true WHERE id=:id"),
                           {"id": north.institution_id})
        add_staff(connection, north.institution_id, "admin", "North Admin", secret, ("user_admin","management"))
        add_staff(connection, south.institution_id, "admin", "South Admin", secret, ("user_admin","management"))
        manager = add_staff(connection, north.institution_id, "manager", "Manager", secret, ("management",))
        privileged_user = add_staff(connection, north.institution_id, "candidate", "Candidate", secret,
                                    ("assistant_professor",))
        department = connection.scalar(text(
            "INSERT INTO portal.departments(institution_id,code,name) "
            "VALUES(:campus,'TST','Synthetic Department') RETURNING id"
        ), {"campus": north.institution_id})
        connection.execute(text("""
            INSERT INTO portal.staff_department_scope(institution_id,user_id,binding_id,department_id)
            SELECT institution_id,user_id,id,:department FROM portal.staff_role_bindings
            WHERE (institution_id,user_id,role)=(:campus,:staff,'assistant_professor')
        """), {"campus": north.institution_id, "staff": privileged_user, "department": department})

    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secrets.token_urlsafe(48), demo_enabled=True)) as client:
        def headers(token):
            return {"Authorization": f"Bearer {token}"}

        def login(campus, identifier, password, factor=None):
            return client.post("/api/v1/staff/auth/login", json={
                "institution": campus, "identifier": identifier, "password": password, "factor": factor,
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
        assert current["emailed"]
        assert any(current["token"] in entry.read_text() for entry in invite_outbox.glob("*.eml"))
        accounts = "/api/v1/staff/accounts"
        matching = client.get(accounts, headers=admin, params={
            "q": "emp-010", "role": "assistant_professor", "status": "invited",
        }).raise_for_status().json()
        assert [row["staff_identifier"] for row in matching] == ["emp-010"]
        assert client.get(accounts, headers=admin, params={"status": "active", "q": "emp-010"}).json() == []
        assert client.get(accounts, headers=outside, params={"q": "emp-010"}).json() == []
        assert client.get(accounts, headers=admin, params={"limit": 1}).headers["X-Has-More"] == "true"
        by_department = {"department": str(department)}
        [in_department] = client.get(accounts, headers=admin, params=by_department).raise_for_status().json()
        assert in_department["user_id"] == str(privileged_user)
        assert client.get(accounts, headers=outside, params=by_department).json() == []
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
        privileged = "/api/v1/staff/privileged-roles"
        candidate = headers(select(login(north.institution,"candidate",secret).json()["access_token"],"assistant_professor"))
        request = {"id": str(uuid4()), "target": str(privileged_user), "role_code": "management", "enable": True,
                   "explanation": "Synthetic delegated access"}
        decision = {"approve": True, "explanation": "Independent decision"}
        vote = privileged + "/" + request["id"] + "/decision"
        assert client.post(privileged, headers=outside, json=request).status_code == 404
        assert client.post(privileged, headers=admin, json=request).status_code == 204
        assert client.post(privileged, headers=admin, json=request).status_code == 204
        assert client.put(vote, headers=admin, json=decision).status_code == 403
        manager_as_requester = headers(select(login(north.institution,"admin",secret).json()["access_token"],"management"))
        other_manager = headers(select(login(south.institution,"admin",secret).json()["access_token"],"management"))
        permissions = "/api/v1/staff/action-policy"
        setting = {"id": str(uuid4()), "role": "user_admin", "capability": "staff_invitation",
                   "blocked": True, "reason": "Suspend synthetic invitations"}
        approval = {"approve": True, "note": "Independent review"}
        setting_vote = permissions + "/" + setting["id"] + "/decision"
        assert client.post(permissions, headers=admin, json=setting).status_code == 403
        assert client.post(permissions, headers=manager_as_requester, json=setting).status_code == 204
        duplicate = {**setting, "id": str(uuid4())}
        assert client.post(permissions, headers=audit, json=duplicate).status_code == 409
        assert client.put(setting_vote, headers=manager_as_requester, json=approval).status_code == 409
        assert client.put(setting_vote, headers=other_manager, json=approval).status_code == 409
        assert client.get(permissions, headers=other_manager).json() == []
        assert client.get(permissions, headers=audit).json()[0]["may_decide"]
        assert client.put(setting_vote, headers=audit, json=approval).status_code == 204
        assert client.put(path, headers=admin, json=invite).status_code == 403
        outside_invite = {**invite, "id": str(uuid4()), "email": "south@example.test"}
        assert client.put(path, headers=outside, json=outside_invite).status_code == 200
        restore = {**setting, "id": str(uuid4()), "blocked": False, "reason": "Resume invitations"}
        assert client.post(permissions, headers=manager_as_requester, json=restore).status_code == 204
        assert client.put(permissions + "/" + restore["id"] + "/decision", headers=audit,
                          json=approval).status_code == 204
        new_invite = {**invite, "id": str(uuid4()), "email": "new@example.test", "staff_identifier": "EMP-011"}
        assert client.put(path, headers=admin, json=new_invite).status_code == 200

        assert client.put(vote, headers=manager_as_requester, json=decision).status_code == 404
        assert client.put(vote, headers=other_manager, json=decision).status_code == 404
        assert client.get(privileged, headers=other_manager).json() == []
        assert client.get(privileged, headers=audit).json()[0]["may_decide"]
        assert client.put(vote, headers=audit, json=decision).status_code == 204
        assert client.put(vote, headers=audit, json=decision).status_code == 204
        assert client.get("/api/v1/staff/dashboard", headers=candidate).status_code == 401
        privileged_candidate = headers(select(login(north.institution,"candidate",secret).json()["access_token"],"management"))
        revoke = {**request, "id": str(uuid4()), "enable": False}
        assert client.post(privileged, headers=admin, json=revoke).status_code == 204
        revoke_path = privileged + "/" + revoke["id"] + "/decision"
        assert client.put(revoke_path, headers=privileged_candidate, json=decision).status_code == 404
        assert client.put(revoke_path, headers=audit, json=decision).status_code == 204
        assert client.get("/api/v1/staff/dashboard", headers=privileged_candidate).status_code == 401
        expired = {**request, "id": str(uuid4()), "role_code": "user_admin"}
        assert client.post(privileged, headers=admin, json=expired).status_code == 204
        with owner.begin() as connection:
            connection.execute(text("UPDATE portal.privileged_role_requests SET expires_at=now() WHERE id=:id"),
                               {"id": expired["id"]})
        assert client.put(privileged + "/" + expired["id"] + "/decision", headers=audit,
                          json=decision).status_code == 409

        candidate = headers(select(login(north.institution,"candidate",secret).json()["access_token"],"assistant_professor"))
        mfa = "/api/v1/staff/auth/mfa"
        setup = client.post(mfa + "/setup", headers=candidate).raise_for_status().json()

        def authenticator(seed, tick):
            mac = hmac.digest(base64.b32decode(seed), tick.to_bytes(8,"big"),"sha1")
            offset = mac[-1] & 15
            number = (int.from_bytes(mac[offset:offset+4],"big") & 0x7fffffff) % 1_000_000
            return f"{number:06d}"

        step = int(time.time()) // 30
        payload = {"setup_token": setup["setup_token"], "password": secret,
                   "new_code": authenticator(setup["secret"],step-1)}
        assert client.post(mfa + "/confirm", headers=audit, json=payload).status_code == 422
        enrolled = client.post(mfa + "/confirm", headers=candidate, json=payload).raise_for_status().json()
        assert len(set(enrolled["recovery_codes"])) == 8
        assert client.get("/api/v1/staff/dashboard", headers=candidate).status_code == 401
        assert login(north.institution,"candidate",secret).status_code == 428
        code = authenticator(setup["secret"],step)
        assert login(north.institution,"candidate",secret,code).status_code == 200
        assert login(north.institution,"candidate",secret,code).status_code == 401
        backup = enrolled["recovery_codes"][0]
        via_backup = login(north.institution,"candidate",secret,backup).raise_for_status().json()
        assert login(north.institution,"candidate",secret,backup).status_code == 401
        candidate = headers(select(via_backup["access_token"],"assistant_professor"))
        second = client.post(mfa + "/setup", headers=candidate).raise_for_status().json()
        replacement = {"setup_token": second["setup_token"], "password": secret,
                       "new_code": authenticator(second["secret"],int(time.time())//30)}
        assert client.post(mfa + "/confirm", headers=candidate, json=replacement).status_code == 422
        assert client.post(mfa + "/confirm", headers=candidate,
                           json={**replacement, "current_factor":enrolled["recovery_codes"][1]}).status_code == 200
        assert login(north.institution,"candidate",secret,enrolled["recovery_codes"][2]).status_code == 401
        assert client.put(f"{accounts}/{manager}/roles", headers=admin,
                          json={"role":"finance","enabled":True}).status_code == 404
        roles = accounts + "/" + user + "/roles"
        assert client.put(roles, headers=admin, json={"role":"mentor","enabled":True}).status_code == 204
        signed_in = login(north.institution,"faculty@example.test",password).raise_for_status().json()["access_token"]
        assistant = headers(select(signed_in,"assistant_professor"))
        assert client.get("/api/v1/staff/dashboard", headers=assistant).status_code == 200
        recover = "/api/v1/staff/auth/recovery"
        recovery_body = {"institution": north.institution, "identifier": invite["email"]}
        unknown = client.post(recover, json={**recovery_body, "identifier": "unknown"}).raise_for_status().json()
        assert not (recovery_outbox / (unknown["challenge"] + ".txt")).exists()
        recovery = client.post(recover, json=recovery_body).raise_for_status().json()
        code = (recovery_outbox / (recovery["challenge"] + ".txt")).read_text().strip()
        reset = {**recovery, "code": code, "password": secrets.token_urlsafe(28)}
        assert client.post("/api/v1/auth/recovery/reset", json=reset).status_code == 422
        assert client.post(recover + "/reset", json=reset).status_code == 204
        assert client.post(recover + "/reset", json=reset).status_code == 422
        assert client.get("/api/v1/staff/dashboard", headers=assistant).status_code == 401
        assert login(north.institution,"emp-010",password).status_code == 401
        password = reset["password"]
        assistant = headers(select(login(north.institution,"emp-010",password).json()["access_token"],
                                   "assistant_professor"))
        assert client.put(roles, headers=admin, json={"role":"assistant_professor","enabled":False}).status_code == 204
        assert client.get("/api/v1/staff/dashboard", headers=assistant).status_code == 401
        assert client.put(status, headers=admin, json={"enabled":False}).status_code == 204
        assert login(north.institution,"emp-010",password).status_code == 401
        events = client.get("/api/v1/staff/audit", headers=audit).raise_for_status().json()
        assert {e["action"] for e in events if e["module"]=="staff_accounts"} == {
            "invite","activation","grant_role","revoke_role",
        }
    owner.dispose()


def test_limited_staff_launch_requires_enrollment_before_operations(monkeypatch):
    monkeypatch.setenv("PORTAL_LIMITED_STAFF_LAUNCH", "1")
    monkeypatch.setenv("PORTAL_STAFF_MFA_KEY", secrets.token_urlsafe(48))
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    north, *_ = seed(owner, "limited-" + secrets.token_hex(4), password)
    with owner.begin() as connection:
        add_staff(connection, north.institution_id, "launch", "Launch Staff", password, ("management",))
    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secrets.token_urlsafe(48),
                               demo_enabled=False)) as client:
        assert client.get("/demo/staff").status_code == 200
        assert "Fictional data" not in client.get("/demo/staff").text
        auth = client.post("/api/v1/staff/auth/login", json={
            "institution": north.institution, "identifier": "launch", "password": password,
        }).raise_for_status().json()
        headers = {"Authorization": "Bearer " + auth["access_token"]}
        role = client.get("/api/v1/staff/workspace", headers=headers).raise_for_status().json()["roles"][0]
        selected = client.put("/api/v1/staff/workspace/role", headers=headers,
                              json={"binding_id": role["id"]}).raise_for_status().json()
        headers = {"Authorization": "Bearer " + selected["access_token"]}
        assert client.get("/api/v1/staff/dashboard", headers=headers).status_code == 412
        assert client.get("/api/v1/staff/fees/offline", headers=headers).status_code == 412
        setup = client.post("/api/v1/staff/auth/mfa/setup", headers=headers).raise_for_status().json()
        counter = (int(time.time()) // 30).to_bytes(8, "big")
        digest = hmac.digest(base64.b32decode(setup["secret"]), counter, "sha1")
        offset = digest[-1] & 15
        code = (int.from_bytes(digest[offset:offset+4], "big") & 0x7fffffff) % 1_000_000
        backup = client.post("/api/v1/staff/auth/mfa/confirm", headers=headers, json={
            "setup_token": setup["setup_token"], "password": password, "new_code": f"{code:06d}",
        }).raise_for_status().json()["recovery_codes"][0]
        assert client.get("/api/v1/staff/dashboard", headers=headers).status_code == 401
        credentials = {"institution": north.institution, "identifier": "launch", "password": password}
        assert client.post("/api/v1/staff/auth/login", json=credentials).status_code == 428
        tokens = client.post("/api/v1/staff/auth/login", json={**credentials, "factor": backup}).raise_for_status().json()
        headers = {"Authorization": "Bearer " + tokens["access_token"]}
        selected = client.put("/api/v1/staff/workspace/role", headers=headers,
                              json={"binding_id": role["id"]}).raise_for_status().json()
        headers = {"Authorization": "Bearer " + selected["access_token"]}
        assert client.get("/api/v1/staff/dashboard", headers=headers).status_code == 200
    owner.dispose()



def test_staff_password_change_revokes_existing_sessions():
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    original, replacement = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    north, *_ = seed(owner, "staff-password-" + secrets.token_hex(4), original)
    with owner.begin() as connection:
        add_staff(connection, north.institution_id, "password-staff", "Password test", original, ("professor",))
    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secrets.token_urlsafe(48))) as client:
        base = "/api/v1/staff/auth"

        def login(password):
            return client.post(base + "/login", json={
                "institution": north.institution, "identifier": "password-staff", "password": password,
            })

        tokens = [login(original).raise_for_status().json() for _ in range(2)]
        headers = [{"Authorization": "Bearer " + session["access_token"]} for session in tokens]
        payload = {"current_password": original, "password": replacement}
        path = base + "/password"
        assert client.put(path, json=payload).status_code == 401
        assert client.put(path, headers=headers[0], json={**payload, "current_password": "wrong"}).status_code == 422
        assert client.put(path, headers=headers[0], json={**payload, "password": original}).status_code == 422
        assert client.put(path, headers=headers[0], json=payload).status_code == 204
        for session, old_headers in zip(tokens, headers, strict=True):
            assert client.get("/api/v1/staff/workspace", headers=old_headers).status_code == 401
            assert client.post(base + "/refresh", json={"refresh_token": session["refresh_token"]}).status_code == 401
        assert login(original).status_code == 401
        assert login(replacement).status_code == 200
    owner.dispose()


def test_staff_smtp_delivery_without_real_recipients(monkeypatch, caplog):
    from app.core import portal_mail

    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    campus, _, _, _ = seed(owner, "smtp-" + secrets.token_hex(4), password)
    with owner.begin() as connection:
        add_staff(connection, campus.institution_id, "administrator", "Synthetic Administrator", password, ("user_admin",))
    owner.dispose()
    for channel in ("RECOVERY", "STAFF_INVITATION"):
        monkeypatch.setenv(f"PORTAL_{channel}_SMTP_HOST", "capture.example.test")
        monkeypatch.setenv(f"PORTAL_{channel}_FROM", "portal@example.test")
    monkeypatch.setenv("PORTAL_STAFF_INVITATION_SETUP_URL", "https://portal.example.test/setup")

    deliveries = []
    refuse = False

    class CaptureSmtp:
        def __init__(self, host, port, *, timeout, context):
            assert (host, port, timeout) == ("capture.example.test", 465, 5)
            assert context.check_hostname

        def __enter__(self):
            return self

        def __exit__(self, *exception):
            return False

        def send_message(self, message):
            deliveries.append(message)
            return {"candidate@example.test": (550, b"synthetic rejection")} if refuse else {}

    monkeypatch.setattr(portal_mail.smtplib, "SMTP_SSL", CaptureSmtp)
    app = create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secrets.token_urlsafe(48), demo_enabled=False)
    with TestClient(app) as client:
        login = client.post("/api/v1/staff/auth/login", json={
            "institution": campus.institution, "identifier": "administrator", "password": password,
        }).raise_for_status().json()
        headers = {"Authorization": "Bearer " + login["access_token"]}
        roles = client.get("/api/v1/staff/workspace", headers=headers).raise_for_status().json()["roles"]
        role = client.put("/api/v1/staff/workspace/role", headers=headers,
                          json={"binding_id": roles[0]["id"]}).raise_for_status().json()
        headers = {"Authorization": "Bearer " + role["access_token"]}
        invitation = {"id": str(uuid4()), "full_name": "Synthetic Candidate", "email": "candidate@example.test",
                      "staff_identifier": "smtp-candidate", "role": "assistant_professor"}
        endpoint = "/api/v1/staff/invitations"
        grant = client.put(endpoint, headers=headers, json=invitation).raise_for_status().json()
        assert grant["emailed"] and str(deliveries[0]["To"]) == invitation["email"]
        assert grant["token"] in deliveries[0].get_content()
        claim = f"/api/v1/staff-invitations/{invitation['id']}/claim"
        assert client.post(claim, json={"token": grant["token"], "password": password}).status_code == 204
        accounts = client.get("/api/v1/staff/accounts", headers=headers).raise_for_status().json()
        candidate = next(item for item in accounts if item["invitation_id"] == invitation["id"])
        status = f"/api/v1/staff/accounts/{candidate['user_id']}/status"
        assert client.put(status, headers=headers, json={"enabled": True}).status_code == 204
        recover = "/api/v1/staff/auth/recovery"
        payload = {"institution": campus.institution, "identifier": invitation["email"]}
        assert client.post(recover, json={**payload, "identifier": "unknown@example.test"}).status_code == 202
        assert len(deliveries) == 1
        recovery = client.post(recover, json=payload).raise_for_status().json()
        code = deliveries[-1].get_content().split()[4].rstrip(".")
        assert len(code) == 6 and code.isdecimal()
        assert client.post(recover + "/reset", json={
            **recovery, "code": code, "password": secrets.token_urlsafe(24),
        }).status_code == 204
        refuse = True
        failed = client.put(endpoint, headers=headers, json={
            **invitation, "id": str(uuid4()), "email": "other@example.test", "staff_identifier": "other-candidate",
        }).raise_for_status().json()
        assert not failed["emailed"]
        assert "Portal SMTP delivery refused for STAFF_INVITATION" in caplog.text
        assert "candidate@example.test" not in caplog.text and failed["token"] not in caplog.text
