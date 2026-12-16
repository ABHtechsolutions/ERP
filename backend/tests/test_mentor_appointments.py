from uuid import uuid4
from datetime import datetime,UTC,timedelta
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import text
from tests.workflow_fixture import workflow_fixture

def test_assigned_slots_capacity_atomic_reschedule_and_cancellation():
    with workflow_fixture() as (client,owner,institution,login):
        one,two,mentor,finance=login("CSE001"),login("CSE002"),login("mentor","mentor"),login("finance","finance")
        now=datetime.now(UTC)
        def slot(days):return {"id":str(uuid4()),"starts_at":(now+timedelta(days=days)).isoformat(),"ends_at":(now+timedelta(days=days,minutes=30)).isoformat(),"location":"Synthetic mentor office"}
        first,second=slot(2),slot(3)
        for s in (first,second):
            assert client.post("/api/v1/staff/mentor-appointments",headers=mentor,json=s).status_code==204
            assert client.post("/api/v1/staff/mentor-appointments",headers=mentor,json=s).status_code==204
        assert client.post("/api/v1/staff/mentor-appointments",headers=finance,json=slot(4)).status_code==403
        assert client.post("/api/v1/staff/mentor-appointments",headers=mentor,json={**first,"id":str(uuid4())}).status_code==409
        path="/api/v1/me/mentor-appointments"
        def book(h,s,prior=None):
            data={"id":str(uuid4()),"slot_id":s["id"],"reason":"Discuss synthetic study plan","replaces":prior}
            return client.post(path,headers=h,json=data),data
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda h:book(h,first),[one,two]))
        assert sorted(x[0].status_code for x in results)==[204,409]
        winner,loser=(one,two) if results[0][0].status_code==204 else (two,one)
        original=results[0][1] if results[0][0].status_code==204 else results[1][1]
        assert client.post(path,headers=winner,json=original).status_code==204
        visible=client.get(path,headers=loser).json()["slots"]
        assert next(s for s in visible if s["id"]==first["id"])["available"] is False
        other,_=book(loser,second);assert other.status_code==204
        failed,_=book(winner,second,original["id"]);assert failed.status_code==409
        assert client.get(path,headers=winner).json()["bookings"][0]["status"]=="booked"
        assert client.post(path,headers=loser,json={"id":str(uuid4()),"replaces":original["id"],"reason":"Not my booking","cancel":True}).status_code==404
        otherid=client.get(path,headers=loser).json()["bookings"][0]["id"]
        assert client.post(path,headers=loser,json={"id":str(uuid4()),"replaces":otherid,"reason":"Cancel synthetic meeting","cancel":True}).status_code==204
        moved,data=book(winner,second,original["id"]);assert moved.status_code==204
        rows=client.get(path,headers=winner).json()["bookings"]
        assert {b["status"] for b in rows}=={"booked","rescheduled"}
        with owner.begin() as c:
            assert c.scalar(text("SELECT count(*) FROM portal.mentor_bookings WHERE institution_id=:campus"),{"campus":institution})==3
