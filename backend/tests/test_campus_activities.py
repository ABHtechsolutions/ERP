import os
import secrets
from datetime import datetime,timedelta,UTC
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from sqlalchemy import create_engine,text
from app.main import create_app
from scripts.seed_demo import seed
from scripts.seed_staff_demo import add_staff


def test_capacity_membership_and_protected_certificate():
    owner=create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database=="student_portal_test"
    campus="activities-"+secrets.token_hex(4);password=secrets.token_urlsafe(24)
    seed(owner,password,((campus,"Campus testing",("First Student","Second Student")),))
    with owner.begin() as c:
        institution=c.scalar(text("SELECT id FROM portal.institutions WHERE slug=:slug"),{"slug":campus})
        add_staff(c,institution,"manager","Manager",password,("management",))
        add_staff(c,institution,"teacher","Teacher",password,("professor",))
    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"],secrets.token_urlsafe(48),demo_enabled=True)) as client:
        def login(name,role=None):
            prefix="/api/v1/staff/auth" if role else "/api/v1/auth"
            tokens=client.post(prefix+"/login",json={"institution":campus,"identifier":name,"password":password}).raise_for_status().json()
            headers={"Authorization":"Bearer "+tokens["access_token"]}
            if role:
                binding=client.get("/api/v1/staff/workspace",headers=headers).json()["roles"][0]["id"]
                tokens=client.put("/api/v1/staff/workspace/role",headers=headers,json={"binding_id":binding}).json()
                headers={"Authorization":"Bearer "+tokens["access_token"]}
            return headers
        one,two,manager,teacher=login("CSE001"),login("CSE002"),login("manager","management"),login("teacher","professor")
        now=datetime.now(UTC)
        def activity(kind):
            return {"id":str(uuid4()),"kind":kind,"title":"Synthetic "+kind,"description":"Synthetic activity", "capacity":1,
                "opens_at":(now-timedelta(days=1)).isoformat(),"closes_at":(now+timedelta(days=1)).isoformat(),
                "starts_at":(now+timedelta(days=2)).isoformat(),"ends_at":(now+timedelta(days=3)).isoformat()}
        event,club=activity("event"),activity("club")
        assert client.post("/api/v1/staff/activities",headers=teacher,json=event).status_code==403
        for item in (event,club):
            assert client.post("/api/v1/staff/activities",headers=manager,json=item).status_code==204
            assert client.post("/api/v1/staff/activities",headers=manager,json=item).status_code==204
        path="/api/v1/me/activities/"+event["id"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            result=list(pool.map(lambda h:client.put(path+"/join",headers=h).status_code,[one,two]))
        assert sorted(result)==[204,409]
        winner,loser=(one,two) if result[0]==204 else (two,one)
        record=client.get("/api/v1/me/activities",headers=winner).json()["participations"][0]
        assert client.get("/api/v1/me/activities",headers=loser).json()["participations"]==[]
        assert client.put(path+"/join",headers=winner).status_code==409
        certificate="/api/v1/me/activities/"+record["id"]+"/certificate"
        assert client.get(certificate,headers=winner).status_code==404
        decision={"status":"attended","reason":"Confirmed synthetic attendance"}
        review="/api/v1/staff/activities/"+record["id"]+"/decision"
        assert client.put(review,headers=manager,json=decision).status_code==409
        with owner.begin() as c:
            c.execute(text("UPDATE portal.campus_activities SET opens_at=now()-interval '4 days',closes_at=now()-interval '3 days',starts_at=now()-interval '2 days',ends_at=now()-interval '1 day' WHERE institution_id=:campus AND id=:id"),{"campus":institution,"id":event["id"]})
        assert client.put(review,headers=manager,json=decision).status_code==204
        assert client.put(review,headers=manager,json=decision).status_code==204
        assert client.get(certificate,headers=winner).content.startswith(b"%PDF-")
        assert client.get(certificate,headers=loser).status_code==404
        clubpath="/api/v1/me/activities/"+club["id"]
        assert client.put(clubpath+"/join",headers=one).status_code==204
        own=client.get("/api/v1/me/activities",headers=one).json()
        membership=next(p for p in own["participations"] if p["activity_id"]==club["id"])
        assert membership["status"]=="pending"
        review="/api/v1/staff/activities/"+membership["id"]+"/decision"
        assert client.put(review,headers=manager,json={"status":"registered","reason":"Membership approved"}).status_code==204
        assert client.put(clubpath+"/cancel",headers=one).status_code==204
        assert client.put(clubpath+"/cancel",headers=one).status_code==204
        assert client.put(clubpath+"/join",headers=two).status_code==204
        with owner.begin() as c:
            assert c.scalar(text("SELECT count(*) FROM portal.campus_participation_history WHERE institution_id=:campus"),{"campus":institution})==6
    owner.dispose()
