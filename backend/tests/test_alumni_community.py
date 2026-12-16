from uuid import uuid4
from datetime import datetime,UTC,timedelta
from sqlalchemy import text
from tests.workflow_fixture import workflow_fixture


def test_opt_in_profiles_moderation_referrals_and_mentorship_campaign():
    with workflow_fixture() as (client,owner,institution,login):
        one,two,manager,finance=login("CSE001"),login("CSE002"),login("management","management"),login("finance","finance")
        profile={"headline":"Synthetic graduate","bio":"Synthetic alumni profile","career":"Software engineer","visible":True}
        assert client.put("/api/v1/me/alumni-community/profile",headers=one,json=profile).status_code==204
        own=client.get("/api/v1/me/alumni-community",headers=one).json();user=own["user_id"]
        assert own["profiles"][0]["status"]=="pending"
        assert client.get("/api/v1/me/alumni-community",headers=two).json()["profiles"]==[]
        review="/api/v1/staff/alumni-community/"+user+"/decision"
        decision={"profile":True,"approve":True,"reason":"Graduation clearance verified"}
        assert client.put(review,headers=finance,json=decision).status_code==403
        assert client.put(review,headers=manager,json=decision).status_code==409
        with owner.begin() as c:
            c.execute(text("INSERT INTO portal.graduation_clearances(institution_id,user_id,department,status,note) VALUES(:campus,:user,'Synthetic graduation office','cleared','Synthetic verified clearance')"),{"campus":institution,"user":user})
        assert client.put(review,headers=manager,json=decision).status_code==204
        assert len(client.get("/api/v1/me/alumni-community",headers=two).json()["profiles"])==1
        post={"id":str(uuid4()),"kind":"referral","body":"Synthetic referral to a graduate opportunity"}
        assert client.post("/api/v1/me/alumni-community/posts",headers=one,json=post).status_code==204
        assert client.post("/api/v1/me/alumni-community/posts",headers=one,json=post).status_code==204
        assert client.get("/api/v1/me/alumni-community",headers=two).json()["posts"]==[]
        assert client.put("/api/v1/staff/alumni-community/"+post["id"]+"/decision",headers=manager,json={"profile":False,"approve":True,"reason":"Referral reviewed"}).status_code==204
        assert len(client.get("/api/v1/me/alumni-community",headers=two).json()["posts"])==1
        assert client.put("/api/v1/me/alumni-community/profile",headers=one,json={**profile,"visible":False}).status_code==204
        assert client.get("/api/v1/me/alumni-community",headers=two).json()["posts"]==[]
        assert client.get("/api/v1/me/alumni-community",headers=two).json()["profiles"]==[]
        now=datetime.now(UTC)
        campaign={"id":str(uuid4()),"kind":"mentorship","title":"Synthetic alumni mentorship","description":"Mentoring engagement campaign","capacity":5,
          "opens_at":(now-timedelta(days=1)).isoformat(),"closes_at":(now+timedelta(days=1)).isoformat(),
          "starts_at":(now+timedelta(days=2)).isoformat(),"ends_at":(now+timedelta(days=3)).isoformat()}
        assert client.post("/api/v1/staff/activities",headers=manager,json=campaign).status_code==204
        assert client.put("/api/v1/me/activities/"+campaign["id"]+"/join",headers=two).status_code==204
        membership=client.get("/api/v1/me/activities",headers=two).json()["participations"][0]
        assert membership["status"]=="pending"
        assert client.put("/api/v1/staff/activities/"+membership["id"]+"/decision",headers=manager,json={"status":"registered","reason":"Mentorship place confirmed"}).status_code==204
        assert client.get("/api/v1/me/activities",headers=two).json()["participations"][0]["status"]=="registered"
