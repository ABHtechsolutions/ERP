import os
import secrets
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import create_app
from scripts.seed_demo import seed
from scripts.seed_staff_demo import add_staff


def test_student_campus_and_chat_scope():
    engine = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert engine.url.database == "student_portal_test"
    north = "campus-" + secrets.token_hex(4)
    south = north + "-south"
    password = secrets.token_urlsafe(24)
    seed(engine, password, ((north, "North QA", ("North Learner", "North Peer")),
                            (south, "South QA", ("South Learner",))))
    with engine.begin() as connection:
        campus, learner = connection.execute(text("""
            SELECT i.id,s.user_id FROM portal.institutions i JOIN portal.students s ON s.institution_id=i.id
            WHERE i.slug=:slug AND s.roll_number='CSE001'
        """), {"slug": north}).one()
        mentor = add_staff(connection, campus, "campus-mentor", "QA Mentor", password, ("mentor", "management"))
        add_staff(connection, campus, "unassigned", "Unassigned QA Mentor", password, ("mentor",))
        params = {"campus": campus, "learner": learner, "mentor": mentor}
        connection.execute(text("""
            INSERT INTO portal.staff_mentee_scope(institution_id,user_id,binding_id,student_user_id)
            SELECT institution_id,user_id,id,:learner FROM portal.staff_role_bindings
            WHERE institution_id=:campus AND user_id=:mentor AND role='mentor'
        """), params)
        book, borrowed = connection.execute(text("""
            INSERT INTO portal.library_books(institution_id,title,author,isbn,shelf,copies)
            VALUES (:campus,'QA Book','Example Author','QA1','A1',3),
                   (:campus,'QA Borrowed Book','Example Author','QA2','A2',1)
            RETURNING id
        """), params).scalars().all()
        loan = connection.scalar(text("""
            INSERT INTO portal.library_loans(institution_id,user_id,book_id,due_on)
            VALUES (:campus,:learner,:book,current_date+7) RETURNING id
        """), {**params, "book": borrowed})
        opening, restricted = connection.execute(text("""
            INSERT INTO portal.career_openings(institution_id,company,title,kind,location,pay,description,closes_at,min_cgpa)
            VALUES (:campus,'QA Company','QA Opening','internship','QA Campus','Stipend','Synthetic',now()+interval '7 days',0),
                   (:campus,'QA Company','Restricted opening','internship','QA Campus','Stipend','Synthetic',now()+interval '7 days',99)
            RETURNING id
        """), params).scalars().all()
        alumnus = connection.scalar(text("""
            INSERT INTO portal.alumni_contacts(institution_id,name,department,about)
            VALUES (:campus,'QA Alumnus','Computing','Synthetic profile') RETURNING id
        """), params)

    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secrets.token_urlsafe(48),
                               demo_enabled=True)) as client:
        def login(institution, code, role=None):
            base = "/api/v1/staff" if role else "/api/v1"
            token = client.post(base + "/auth/login", json={
                "institution": institution, "identifier": code, "password": password,
            }).raise_for_status().json()["access_token"]
            headers = {"Authorization": "Bearer " + token}
            if role:
                bindings = client.get(base + "/workspace", headers=headers).raise_for_status().json()["roles"]
                binding = next(item for item in bindings if item["code"] == role)
                token = client.put(base + "/workspace/role", headers=headers, json={
                    "binding_id": binding["id"],
                }).raise_for_status().json()["access_token"]
            return {"Authorization": "Bearer " + token}

        student = login(north, "CSE001")
        peer = login(north, "CSE002")
        outsider = login(south, "CSE001")
        staff = login(north, "campus-mentor", "mentor")
        unassigned = login(north, "unassigned", "mentor")
        me = "/api/v1/me"
        chat = "/api/v1/staff/student-chat"
        assert client.get(me + "/library", params={"q": "QA1"}, headers=student).json()["books"][0]["id"] == str(book)
        assert not client.get(me + "/library", headers=outsider).json()["books"]
        assert client.put(f"{me}/library/reserve/{book}", headers=outsider).status_code == 409
        assert client.put(f"{me}/library/reserve/{book}", headers=student).status_code == 204
        assert client.put(f"{me}/library/reserve/{book}", headers=student).status_code == 409
        [reservation] = client.get(me + "/library", headers=student).json()["reservations"]
        assert client.put(f"{me}/library/cancel/{reservation['id']}", headers=peer).status_code == 409
        assert client.put(f"{me}/library/cancel/{reservation['id']}", headers=student).status_code == 204
        assert client.put(f"{me}/library/renew/{loan}", headers=peer).status_code == 409
        for status in (204, 204, 409):
            assert client.put(f"{me}/library/renew/{loan}", headers=student).status_code == status
        assert client.get(me + "/library", headers=student).json()["loans"][0]["renewals"] == 2

        profile = {"headline": "Fictional career profile", "skills": "SQL", "projects": "", "links": ""}
        assert client.put(me + "/career/profile", headers=student, json=profile).status_code == 204
        assert client.get(me + "/career", headers=student).json()["profile"] == profile
        assert client.get(me + "/career", headers=peer).json()["profile"] is None
        assert client.put(f"{me}/career/openings/{restricted}/apply", headers=student).status_code == 409
        assert client.put(f"{me}/career/openings/{opening}/apply", headers=student).status_code == 204
        assert client.put(f"{me}/career/openings/{opening}/apply", headers=outsider).status_code == 409
        with engine.begin() as connection:
            offer = connection.scalar(text("""
                INSERT INTO portal.career_offers(institution_id,user_id,application_id,pay,respond_by)
                SELECT institution_id,user_id,id,'Synthetic stipend',current_date+1
                FROM portal.career_applications WHERE institution_id=:campus AND user_id=:learner AND opening_id=:opening
                RETURNING id
            """), {**params, "opening": opening})
        decision = f"{me}/career/offers/{offer}/decision"
        assert client.put(decision, headers=peer, json={"outcome": "accepted"}).status_code == 409
        assert client.put(decision, headers=student, json={"outcome": "accepted"}).status_code == 204
        assert client.put(decision, headers=student, json={"outcome": "declined"}).status_code == 409
        assert client.get(me + "/career", headers=student).json()["offers"][0]["status"] == "accepted"

        assert client.put(f"{me}/alumni/{alumnus}/request", headers=outsider, json={"message": "Private"}).status_code == 409
        assert client.put(f"{me}/alumni/{alumnus}/request", headers=student, json={"message": "Synthetic request"}).status_code == 204
        assert client.get(me + "/alumni", headers=student).json()["mentors"][0]["request_status"] == "pending"
        assert client.get(me + "/alumni", headers=peer).json()["mentors"][0]["request_status"] is None

        message = {"id": str(uuid4()), "body": "Student QA message"}
        assert client.post(f"{me}/chat/{mentor}", headers=peer, json=message).status_code == 404
        assert client.post(f"{me}/chat/{mentor}", headers=outsider, json=message).status_code == 404
        for _ in range(2):
            assert client.post(f"{me}/chat/{mentor}", headers=student, json=message).status_code == 204
        assert client.get(chat, headers=unassigned, params={"contact": learner}).status_code == 404
        assert client.get(chat, headers=staff, params={"contact": learner}).json()["messages"][0]["body"] == message["body"]
        assert client.post(f"{chat}/{learner}", headers=staff, json={
            "id": str(uuid4()), "body": "Staff QA reply",
        }).status_code == 204
        thread = client.get(me + "/chat", headers=student, params={"contact": mentor}).json()["messages"]
        assert [(row["from_student"], row["body"]) for row in thread] == [(True, message["body"]), (False, "Staff QA reply")]
        changed = login(north, "campus-mentor", "management")
        assert client.get(chat, headers=changed).status_code == 403
        assert client.get(me + "/chat", headers=outsider, params={"contact": mentor}).status_code == 404
    engine.dispose()
