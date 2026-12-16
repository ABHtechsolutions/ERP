from uuid import uuid4
from datetime import datetime,UTC,timedelta
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import text
from tests.workflow_fixture import workflow_fixture


def test_semester_elective_capacity_and_historical_add_drop():
    with workflow_fixture() as (client,owner,institution,login):
        one,two,coordinator,finance=login("CSE001"),login("CSE002"),login("academic_coordinator","academic_coordinator"),login("finance","finance")
        with owner.begin() as c:
            program=c.scalar(text("SELECT program_id FROM portal.students WHERE institution_id=:campus LIMIT 1"),{"campus":institution})
            semester,department=c.execute(text("SELECT o.semester_id,c.department_id FROM portal.course_offerings o JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id) WHERE o.institution_id=:campus LIMIT 1"),{"campus":institution}).one()
            c.execute(text("INSERT INTO portal.program_departments VALUES(:campus,:program,:department) ON CONFLICT DO NOTHING"),{"campus":institution,"program":program,"department":department})
            offerings=[]
            for n in range(2):
                course=c.scalar(text("INSERT INTO portal.courses(institution_id,department_id,code,title,syllabus) VALUES(:campus,:dept,:code,'Synthetic registration course','Synthetic syllabus') RETURNING id"),{"campus":institution,"dept":department,"code":"REG-"+str(n)})
                offering=c.scalar(text("INSERT INTO portal.course_offerings(institution_id,course_id,semester_id,published,elective) VALUES(:campus,:course,:semester,true,:elective) RETURNING id"),{"campus":institution,"course":course,"semester":semester,"elective":n==0})
                offerings.append(str(offering))
        now=datetime.now(UTC)
        window={"id":str(uuid4()),"program_id":str(program),"semester_id":str(semester),"semester_number":4,
          "opens_at":(now-timedelta(days=1)).isoformat(),"closes_at":(now+timedelta(days=5)).isoformat(),
          "options":[{"offering_id":o,"capacity":1} for o in offerings]}
        assert client.post("/api/v1/staff/registration/windows",headers=finance,json=window).status_code==403
        assert client.post("/api/v1/staff/registration/windows",headers=coordinator,json=window).status_code==204
        path="/api/v1/me/registration"
        def submit(h,kind,offering=None):
            payload={"id":str(uuid4()),"window_id":window["id"],"kind":kind,"offering_id":offering,"reason":"Synthetic registration request"}
            return client.post(path,headers=h,json=payload),payload
        def review(payload,approved=True):
            return client.put("/api/v1/staff/registration/"+payload["id"]+"/decision",headers=coordinator,json={"approve":approved,"reason":"Reviewed academic request"})
        assert submit(one,"elective",offerings[0])[0].status_code==409
        for h in (one,two):
            response,payload=submit(h,"semester");assert response.status_code==204
            assert review(payload).status_code==204
            assert review(payload).status_code==204
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(lambda h:submit(h,"elective",offerings[0]),[one,two]))
        assert sorted(r[0].status_code for r in outcomes)==[204,409]
        winner,loser=(one,two) if outcomes[0][0].status_code==204 else (two,one)
        chosen=outcomes[0][1] if outcomes[0][0].status_code==204 else outcomes[1][1]
        assert review(chosen).status_code==204
        assert any(c["offering_id"]==offerings[0] for c in client.get(path,headers=winner).json()["enrollments"])
        response,drop=submit(winner,"drop",offerings[0]);assert response.status_code==204
        assert review(drop).status_code==204
        assert not any(c["offering_id"]==offerings[0] for c in client.get(path,headers=winner).json()["enrollments"])
        with owner.begin() as c:
            assert c.scalar(text("SELECT count(*) FROM portal.enrollments WHERE institution_id=:campus AND offering_id=:offering"),{"campus":institution,"offering":offerings[0]})==1
        response,added=submit(loser,"add",offerings[1]);assert response.status_code==204
        assert review(added).status_code==204
        response,readmit=submit(winner,"add",offerings[0]);assert response.status_code==204
        assert review(readmit).status_code==204
        assert len(client.get("/api/v1/staff/registration",headers=coordinator).json())==6
