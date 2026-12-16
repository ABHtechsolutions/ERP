import os
import secrets
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from app.main import create_app
from scripts.seed_demo import seed
from scripts.seed_staff_demo import add_staff


def test_student_dispute_scoped_review_and_persistence():
    owner=create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database=="student_portal_test"
    password=secrets.token_urlsafe(24)
    campus="dispute-"+secrets.token_hex(4)
    seed(owner,password,((campus,"Synthetic college",("First Student","Second Student")),))
    with owner.begin() as c:
        institution=c.scalar(text("SELECT id FROM portal.institutions WHERE slug=:slug"),{"slug":campus})
        head=add_staff(c,institution,"head","Head",password,("hod",))
        outsider=add_staff(c,institution,"outsider","Other Head",password,("hod",))
        c.execute(text("""INSERT INTO portal.staff_department_scope
          SELECT b.institution_id,b.user_id,b.id,d.id FROM portal.staff_role_bindings b
          JOIN portal.departments d USING(institution_id) WHERE b.institution_id=:campus AND b.user_id=:head"""),
          {"campus":institution,"head":head})
    app=create_app(os.environ["PORTAL_TEST_RUNTIME_URL"],secrets.token_urlsafe(48),demo_enabled=True)
    with TestClient(app) as client:
        def student(identifier):
            tokens=client.post("/api/v1/auth/login",json={"institution":campus,"identifier":identifier,"password":password}).raise_for_status().json()
            return {"Authorization":"Bearer "+tokens["access_token"]}
        def staff(identifier):
            tokens=client.post("/api/v1/staff/auth/login",json={"institution":campus,"identifier":identifier,"password":password}).raise_for_status().json()
            headers={"Authorization":"Bearer "+tokens["access_token"]}
            role=client.get("/api/v1/staff/workspace",headers=headers).raise_for_status().json()["roles"][0]
            active=client.put("/api/v1/staff/workspace/role",headers=headers,json={"binding_id":role["id"]}).raise_for_status().json()
            return {"Authorization":"Bearer "+active["access_token"]}
        one,two=student("CSE001"),student("CSE002")
        h,o=staff("head"),staff("outsider")
        history=client.get("/api/v1/me/attendance/history",headers=one).raise_for_status().json()
        mark=history[0]
        payload={"id":str(uuid4()),"session_id":mark["session_id"],"reason":"I attended this synthetic class"}
        path="/api/v1/me/attendance/requests"
        assert client.post(path,json=payload).status_code==401
        assert client.post(path,headers=one,json={**payload,"session_id":str(uuid4())}).status_code==404
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:client.post(path,headers=one,json=payload).status_code,range(2)))
        assert results==[204,204]
        assert client.post(path,headers=one,json={**payload,"id":str(uuid4())}).status_code==409
        assert client.get(path,headers=two).json()==[]
        assert client.get("/api/v1/staff/attendance-requests",headers=o).json()==[]
        queue=client.get("/api/v1/staff/attendance-corrections",headers=h).raise_for_status().json()
        own=client.get("/api/v1/me/profile",headers=one).json()
        with owner.begin() as c:
            user=c.scalar(text("SELECT user_id FROM portal.students WHERE id=:id AND institution_id=:campus"),{"id":own["id"],"campus":institution})
        current=next(m for m in queue if m["session_id"]==mark["session_id"] and m["student_id"]==str(user))
        decision={"approve":True,"reason":"Verified synthetic attendance evidence","expected_status":current["status"],
          "expected_credit":current["credit"],"status":"present","credit":"1"}
        target="/api/v1/staff/attendance-requests/"+payload["id"]+"/decision"
        assert client.put(target,headers=o,json=decision).status_code==404
        assert client.put(target,headers=h,json={**decision,"expected_status":"invalid"}).status_code==422
        assert client.put(target,headers=h,json=decision).status_code==204
        assert client.put(target,headers=h,json=decision).status_code==204
        assert client.put(target,headers=h,json={**decision,"approve":False}).status_code==409
        rows=client.get(path,headers=one).raise_for_status().json()
        assert len(rows)==1 and rows[0]["status"]=="approved"
        assert rows[0]["note"]==decision["reason"]
        marks=client.get("/api/v1/me/attendance/history",headers=one).json()
        assert next(m for m in marks if m["session_id"]==mark["session_id"])["status"]=="present"
    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"],secrets.token_urlsafe(48),demo_enabled=True)) as restarted:
        token=restarted.post("/api/v1/auth/login",json={"institution":campus,"identifier":"CSE001","password":password}).json()
        rows=restarted.get(path,headers={"Authorization":"Bearer "+token["access_token"]}).json()
        assert rows[0]["status"]=="approved"
    owner.dispose()
