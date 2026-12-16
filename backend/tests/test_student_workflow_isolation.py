from uuid import uuid4
from datetime import datetime,UTC,timedelta
from tests.workflow_fixture import workflow_fixture


def test_new_student_workflows_never_read_or_mutate_another_institution():
    with workflow_fixture() as (north,_,_,login_north),workflow_fixture() as (south,_,_,login_south):
        a,b=login_north("CSE001"),login_south("CSE001")
        manager,finance,mentor=login_south("management","management"),login_south("finance","finance"),login_south("mentor","mentor")
        now=datetime.now(UTC)
        activity={"id":str(uuid4()),"kind":"club","title":"Other institution club","description":"Tenant isolation fixture","capacity":10,
            "opens_at":(now-timedelta(days=1)).isoformat(),"closes_at":(now+timedelta(days=1)).isoformat(),
            "starts_at":(now+timedelta(days=2)).isoformat(),"ends_at":(now+timedelta(days=3)).isoformat()}
        assert south.post("/api/v1/staff/activities",headers=manager,json=activity).status_code==204
        assert north.get("/api/v1/me/activities",headers=a).json()["activities"]==[]
        assert north.put("/api/v1/me/activities/"+activity["id"]+"/join",headers=a).status_code==404
        scheme={"id":str(uuid4()),"title":"Other scholarship","requirements":"Verified evidence","amount_paise":1000,"closes_at":(now+timedelta(days=1)).isoformat()}
        assert south.post("/api/v1/staff/scholarships",headers=finance,json=scheme).status_code==204
        assert north.get("/api/v1/me/scholarships",headers=a).json()["schemes"]==[]
        slot={"id":str(uuid4()),"starts_at":(now+timedelta(days=2)).isoformat(),"ends_at":(now+timedelta(days=2,minutes=30)).isoformat(),"location":"Other institution office"}
        assert south.post("/api/v1/staff/mentor-appointments",headers=mentor,json=slot).status_code==204
        assert north.get("/api/v1/me/mentor-appointments",headers=a).json()["slots"]==[]
        assert north.post("/api/v1/me/mentor-appointments",headers=a,json={"id":str(uuid4()),"slot_id":slot["id"],"reason":"Invalid cross-tenant booking"}).status_code==404
        assert south.put("/api/v1/me/alumni-community/profile",headers=b,json={"headline":"Other profile","bio":"Private profile","career":"Graduate","visible":False}).status_code==204
        assert north.get("/api/v1/me/alumni-community",headers=a).json()["profiles"]==[]
        foreign=south.get("/api/v1/me/attendance/history",headers=b).json()[0]["session_id"]
        assert north.post("/api/v1/me/attendance/requests",headers=a,json={"id":str(uuid4()),"session_id":foreign,"reason":"Invalid cross-tenant attendance request"}).status_code==404
        assert north.get("/api/v1/me/registration",headers=a).json()["requests"]==[]
        assert north.post("/api/v1/me/registration",headers=a,json={"id":str(uuid4()),"window_id":str(uuid4()),"kind":"semester","reason":"Invalid other registration window"}).status_code==404
        assert north.get("/api/v1/auth/student-workflows").json()=={"ready":True}
