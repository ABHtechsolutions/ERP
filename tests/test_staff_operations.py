import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import create_app
from scripts.seed_staff_demo import add_staff
from scripts.seed_students import seed


@pytest.fixture
def operations():
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    north, second, south, _ = seed(owner, "ops-" + secrets.token_hex(4), password)
    ids = {}
    with owner.begin() as connection:
        for identifier, roles in (
            ("employee", ("professor",)), ("hr", ("hr", "management")),
            ("manager", ("management",)), ("logistics", ("hostel_transport",)), ("finance", ("finance",)),
        ):
            ids[identifier] = add_staff(connection, north.institution_id, identifier, identifier, password, roles)
        for identifier, role in (("hr", "hr"), ("manager", "management"), ("logistics", "hostel_transport")):
            add_staff(connection, south.institution_id, identifier, identifier, password, (role,))
    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secrets.token_urlsafe(48))) as client:
        def sign_in(campus, identifier, role=None):
            prefix = "/api/v1/staff/auth" if role else "/api/v1/auth"
            data = {"institution": campus.institution, "identifier": identifier, "password": password}
            token = client.post(prefix + "/login", json=data).raise_for_status().json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}
            if role:
                bindings = client.get("/api/v1/staff/workspace", headers=headers).raise_for_status().json()["roles"]
                chosen = next(binding["id"] for binding in bindings if binding["code"] == role)
                token = client.put("/api/v1/staff/workspace/role", headers=headers,
                                   json={"binding_id": chosen}).raise_for_status().json()["access_token"]
                headers = {"Authorization": f"Bearer {token}"}
            return headers

        yield client, sign_in, north, second, south, ids
    owner.dispose()


def test_staff_leave_and_independent_payroll_review(operations):
    client, login, north, _, south, ids = operations
    employee = login(north, "employee", "professor")
    hr = login(north, "hr", "hr")
    self_reviewer = login(north, "hr", "management")
    manager = login(north, "manager", "management")
    other_hr = login(south, "hr", "hr")
    other_management = login(south, "manager", "management")
    today = datetime.now(UTC).date() + timedelta(days=2)
    leave = "/api/v1/staff/hr/leave"
    payroll = "/api/v1/staff/hr/payroll"
    notifications = "/api/v1/staff/notifications"
    request_id = str(uuid4())
    endpoint = f"{leave}/{request_id}/decision"
    request = {"id": request_id, "start_on": today.isoformat(), "end_on": today.isoformat(),
               "kind": "unpaid", "reason": "Synthetic personal request"}
    assert client.post(leave, json=request, headers=employee).status_code == 204
    assert client.post(leave, json=request, headers=employee).status_code == 204
    assert client.post(leave, json={**request, "id": str(uuid4())}, headers=employee).status_code == 409
    assert client.get(leave, headers=employee).json()[0]["status"] == "pending"
    assert client.get(leave, headers=employee, params={"for_review":True}).status_code == 403
    assert client.get(leave, headers=other_hr, params={"for_review":True}).json() == []
    assert client.get(leave, headers=hr, params={"for_review":True}).json()[0]["id"] == request_id
    assert str(ids["employee"]) in {x["id"] for x in client.get("/api/v1/staff/hr/employees", headers=hr).json()}
    decision = {"outcome":"approved", "reason":"Approved in synthetic fixture"}
    assert client.put(endpoint, json=decision, headers=other_hr).status_code == 404
    assert client.put(endpoint, json=decision, headers=employee).status_code == 403
    item = {"id":str(uuid4()),"employee_id":str(ids["employee"]),"period":today.replace(day=1).isoformat(),
            "kind":"unpaid_leave","amount_paise":45000,"note":"Synthetic input only","leave_id":request_id}
    assert client.post(payroll,json=item,headers=hr).status_code == 422
    assert client.put(endpoint, json=decision, headers=hr).status_code == 204
    assert client.put(endpoint, json=decision, headers=hr).status_code == 204
    [notice] = client.get(notifications, headers=employee).json()
    assert (notice["kind"], notice["hr_leave_id"]) == ("hr_leave_decided",request_id)
    assert client.put(f"{notifications}/{notice['id']}/read", headers=other_hr).status_code == 404
    assert client.put(f"{notifications}/{notice['id']}/read", headers=employee).status_code == 204
    assert client.post(payroll,json=item,headers=employee).status_code == 403
    assert client.post(payroll,json=item,headers=hr).status_code == 204
    assert client.post(payroll,json=item,headers=hr).status_code == 204
    assert client.post(payroll,json={**item,"id":str(uuid4())},headers=hr).status_code == 409
    params = {"period":item["period"]}
    assert client.get(payroll,params=params,headers=other_management).json() == []
    [row] = client.get(payroll,params=params,headers=manager).json()
    assert row["may_review"] and row["amount_paise"] == 45000
    review_path = f"{payroll}/{item['id']}/decision"
    assert client.put(review_path,json=decision,headers=self_reviewer).status_code == 404
    assert client.put(review_path,json=decision,headers=manager).status_code == 204
    assert client.put(review_path,json=decision,headers=manager).status_code == 204
    assert client.get(payroll,params=params,headers=manager).json()[0]["status"] == "approved"
    export_path = payroll + "/export"
    assert client.get(export_path,params=params,headers=employee).status_code == 403
    other_export = client.get(export_path,params=params,headers=other_management).raise_for_status()
    assert len(other_export.text.splitlines()) == 1
    exported = client.get(export_path,params=params,headers=hr).raise_for_status()
    assert exported.headers["cache-control"] == "no-store"
    assert item["id"] in exported.text and "unpaid_leave,45000" in exported.text
    assert item["note"] not in exported.text
    assert client.get(notifications,headers=hr).json()[0]["payroll_input_id"] == item["id"]
    events = client.get("/api/v1/staff/audit",headers=manager).raise_for_status().json()
    assert [(e["module"], e["action"]) for e in events].count(("payroll_inputs","decision")) == 1
    assert all("Synthetic" not in str(e) for e in events)

    balances = "/api/v1/staff/hr/leave-balances"
    days = today.replace(year=today.year + 1, month=6, day=10)
    holiday = days + timedelta(days=1)
    calendar_path = f"/api/v1/staff/hr/leave-calendar/{days.year}"
    calendar = {"weekdays":[1,2,3,4,5,6,7],"holidays":[holiday.isoformat()]}
    assert client.put(calendar_path,json=calendar,headers=employee).status_code == 403
    assert client.put(calendar_path,json=calendar,headers=hr).status_code == 204
    assert client.get(calendar_path,headers=other_hr).json()["holidays"] == []
    adjustment = {"id":str(uuid4()), "employee":str(ids["employee"]), "year_no":days.year,
                  "category":"annual","change_days":1,"explanation":"Initial calendar-day allocation"}
    assert client.post(balances,json=adjustment,headers=other_hr).status_code == 404
    assert client.post(balances,json=adjustment,headers=employee).status_code == 403
    for _ in range(2):
        assert client.post(balances,json=adjustment,headers=hr).status_code == 204
    paid = {**request,"id":str(uuid4()),"kind":"annual","start_on":days.isoformat(),"end_on":holiday.isoformat()}
    assert client.post(leave,json=paid,headers=employee).status_code == 204
    assert client.put(f"{leave}/{paid['id']}/decision",json=decision,headers=hr).status_code == 204
    [balance] = client.get(balances,params={"year":days.year},headers=employee).raise_for_status().json()
    assert balance == {"kind":"annual","allocated_days":1,"used_days":1,"remaining_days":0}
    assert client.put(calendar_path,json={**calendar,"holidays":[]},headers=hr).status_code == 409
    assert client.post(balances,json={**adjustment,"id":str(uuid4()),"change_days":-1},headers=hr).status_code == 409
    later = {**paid,"id":str(uuid4()),"start_on":(days+timedelta(days=2)).isoformat(),
             "end_on":(days+timedelta(days=2)).isoformat()}
    assert client.post(leave,json=later,headers=employee).status_code == 204
    assert client.put(f"{leave}/{later['id']}/decision",json=decision,headers=hr).status_code == 409

    year = today.year + 3
    for period, count in ((year-1,5),(year,1)):
        assert client.post(balances,headers=hr,json={**adjustment,"id":str(uuid4()),
                         "year_no":period,"change_days":count}).status_code == 204
    expiry = f"{year}-03-31"
    policy = f"/api/v1/staff/hr/leave-carryover/{year}"
    assert client.put(policy,headers=employee,json={"maximum":2,"expiry":expiry}).status_code == 403
    assert client.put(policy,headers=hr,json={"maximum":2,"expiry":expiry}).status_code == 204
    for start,end,expected in ((f"{year}-03-29",expiry,204),(f"{year}-04-01",f"{year}-04-01",409)):
        request = {**paid,"id":str(uuid4()),"start_on":start,"end_on":end}
        assert client.post(leave,json=request,headers=employee).status_code == 204
        assert client.put(f"{leave}/{request['id']}/decision",json=decision,headers=hr).status_code == expected


def test_hostel_and_transport_capacity_and_shared_fee_ledger(operations):
    client, login, north, second, south, _ = operations
    operator = login(north, "logistics", "hostel_transport")
    outside = login(south, "logistics", "hostel_transport")
    manager = login(north, "manager", "management")
    student = login(north,north.roll)
    other_student = login(north,second.roll)
    finance = login(north,"finance","finance")
    base = "/api/v1/staff/logistics"
    first_day = datetime.now(UTC).date() + timedelta(days=2)
    later = first_day+timedelta(days=4)
    room, route = str(uuid4()), str(uuid4())
    room_data = {"kind":"hostel","code":"A-1","title":"Demo room","capacity":1,"fee_paise":32500}
    route_data = {"kind":"transport","code":"T-1","title":"Demo route","capacity":2,"fee_paise":0,
                  "stops":["Main Library","Campus Gate"]}
    assert client.put(f"{base}/resources/{room}",headers=manager,json=room_data).status_code == 403
    assert client.put(f"{base}/resources/{room}",headers=operator,json=room_data).status_code == 204
    assert client.put(f"{base}/resources/{route}",headers=operator,json=route_data).status_code == 204
    assert client.get(f"{base}/resources",headers=outside).json() == []
    assert north.roll in {s["roll_number"] for s in client.get(f"{base}/students",headers=operator,params={"term":north.roll}).json()}
    booking = {"id":str(uuid4()),"resource_id":room,"student_id":str(north.student_id),
               "start_on":first_day.isoformat(),"end_on":later.isoformat()}
    url = f"{base}/allocations"
    assert client.post(url,headers=outside,json=booking).status_code == 404
    assert client.post(url,headers=operator,json={**booking,"student_id":str(south.student_id)}).status_code == 404
    assert client.post(url,headers=operator,json=booking).status_code == 204
    assert client.post(url,headers=operator,json=booking).status_code == 204
    assert client.post(url,headers=operator,json={**booking,"id":str(uuid4()),"student_id":str(second.student_id)}).status_code == 409
    assert client.post(url,headers=operator,json={**booking,"id":str(uuid4()),"resource_id":route,"pickup_stop":"Unknown"}).status_code == 422
    rule = f"{base}/resources/{route}/fee-rule"
    daily = {"mode":"daily","fee_paise":1000,"due_offset":2}
    assert client.put(rule,headers=operator,json=daily).status_code == 403
    assert client.put(rule,headers=manager,json=daily).status_code == 204
    assert client.get(rule,headers=outside).status_code == 404
    stop_prices = f"{base}/resources/{route}/stop-prices"
    price = {"stop":"Main Library","fee_paise":1500}
    assert client.put(stop_prices,headers=operator,json=price).status_code == 403
    assert client.get(stop_prices,headers=outside).json() == []
    assert client.put(stop_prices,headers=manager,json={**price,"stop":"Unknown"}).status_code == 404
    assert client.put(stop_prices,headers=manager,json=price).status_code == 204
    assert client.get(stop_prices,headers=operator).json() == [price]
    route_booking = {**booking,"id":str(uuid4()),"resource_id":route,"pickup_stop":"Main Library"}
    assert client.post(url,headers=operator,json=route_booking).status_code == 204
    assert client.put(f"{base}/resources/{route}",headers=operator,json={**route_data,"stops":["Campus Gate"]}).status_code == 409
    assert client.get(url,headers=outside).json() == []
    mine = client.get("/api/v1/me/logistics",headers=student).raise_for_status().json()
    assert {r["kind"] for r in mine} == {"hostel","transport"}
    assert client.get("/api/v1/me/logistics",headers=other_student).json() == []
    invoice = next(row for row in mine if row["kind"]=="hostel")["invoice_id"]
    fees = client.get("/api/v1/me/fees",headers=student).raise_for_status().json()
    transport_bill = next(row for row in mine if row["kind"]=="transport")["invoice_id"]
    assert {row["id"]:row["amount_paise"] for row in fees["invoices"]} == {invoice:32500,transport_bill:6000}
    assert next(row for row in fees["invoices"] if row["id"]==transport_bill)["due_on"] == (first_day+timedelta(days=2)).isoformat()
    assert client.put(rule,headers=manager,json={**daily,"fee_paise":2000}).status_code == 204
    assert client.put(stop_prices,headers=manager,json={**price,"fee_paise":None}).status_code == 204
    assert client.post(url,headers=operator,json=route_booking).status_code == 204
    assert next(row for row in client.get("/api/v1/me/logistics",headers=student).json()
                if row["kind"]=="transport")["fee_paise"] == 6000
    assert client.get("/api/v1/me/fees",headers=other_student).json()["invoices"] == []
    release = f"{url}/{booking['id']}/release"
    assert client.put(release,headers=operator,json={"end_on":first_day.isoformat()}).status_code == 204
    assert client.put(release,headers=operator,json={"end_on":first_day.isoformat()}).status_code == 204

    monthly_route = str(uuid4())
    assert client.put(f"{base}/resources/{monthly_route}",headers=operator,
                      json={**route_data,"code":"MONTHLY"}).status_code == 204
    assert client.put(f"{base}/resources/{monthly_route}/fee-rule",headers=manager,
                      json={"mode":"monthly","fee_paise":3100,"due_offset":0}).status_code == 204
    start = later.replace(day=15) + timedelta(days=40)
    start = start.replace(day=15)
    end = (start + timedelta(days=35)).replace(day=1) + timedelta(days=10)
    monthly = {**route_booking,"id":str(uuid4()),"resource_id":monthly_route,"start_on":start.isoformat(),
               "end_on":end.isoformat(),"student_id":str(second.student_id)}
    assert client.post(url,headers=operator,json=monthly).status_code == 204
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    with owner.begin() as connection:
        snapshot = connection.execute(text("""
            SELECT next_month,monthly_paise FROM portal.monthly_logistics_rates WHERE allocation_id=:id
        """), {"id":monthly["id"]}).one()
        assert snapshot.next_month.day == 1 and snapshot.monthly_paise == 3100
        connection.execute(text("""
            UPDATE portal.monthly_logistics_rates SET next_month=date_trunc('month',current_date)::date
            WHERE allocation_id=:id
        """), {"id":monthly["id"]})
        assert connection.scalar(text("SELECT portal.bill_monthly_logistics()")) == 1
        assert connection.scalar(text("SELECT portal.bill_monthly_logistics()")) == 0
    owner.dispose()

    # Two independent students compete for the newly available bed.
    candidates = [{**booking,"id":str(uuid4()),"student_id":str(account.student_id)} for account in (north,second)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda payload: client.post(url,headers=operator,json=payload), candidates))
    assert sorted(r.status_code for r in results) == [204,409]
    allocations = client.get(url,headers=manager).raise_for_status().json()
    assert sum(a["kind"]=="hostel" and a["release_on"] is None for a in allocations) == 1
    assert next(a for a in allocations if a["id"]==booking["id"])["invoice_id"] == invoice
    assert client.get(url,headers=finance).status_code == 403
    events = client.get("/api/v1/staff/audit",headers=manager).raise_for_status().json()
    assert [(e["module"],e["action"]) for e in events].count(("hostel_transport","release")) == 1


def test_academic_coordinator_allocates_faculty_and_publishes_timetable():
    from sqlalchemy import text
    from scripts.seed_demo import seed as seed_demo

    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    campus = "coord-" + secrets.token_hex(4)
    remote = campus + "-remote"
    seed_demo(owner,password,((campus,"Local coordination",("Learner",)),(remote,"Remote coordination",("Other",))))
    with owner.begin() as connection:
        offering, location, department = connection.execute(text("""
            SELECT o.id,i.id,c.department_id FROM portal.institutions i JOIN portal.course_offerings o ON o.institution_id=i.id
            JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
            WHERE i.slug=:campus AND o.published ORDER BY o.id LIMIT 1
        """), {"campus":campus}).one()
        foreign = connection.scalar(text("SELECT id FROM portal.institutions WHERE slug=:campus"),{"campus":remote})
        coordinator = add_staff(connection,location,"coord","Coordinator",password,("academic_coordinator",))
        add_staff(connection,foreign,"coord","Outside Coordinator",password,("academic_coordinator",))
        add_staff(connection,location,"teacher","Test Professor",password,("professor",))
        connection.execute(text("""
            INSERT INTO portal.staff_department_scope(institution_id,user_id,binding_id,department_id)
            SELECT institution_id,user_id,id,:dept FROM portal.staff_role_bindings WHERE (institution_id,user_id)=(:campus,:user)
        """),{"dept":department,"campus":location,"user":coordinator})

    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"],secrets.token_urlsafe(48),demo_enabled=True)) as client:
        def login(institution, identifier, role=None):
            prefix = "/api/v1/staff/auth" if role else "/api/v1/auth"
            token = client.post(prefix+"/login",json={"institution":institution,"identifier":identifier,
                                                      "password":password}).raise_for_status().json()["access_token"]
            headers = {"Authorization":f"Bearer {token}"}
            if role:
                found = client.get("/api/v1/staff/workspace",headers=headers).raise_for_status().json()["roles"]
                chosen = next(b["id"] for b in found if b["code"]==role)
                selected = client.put("/api/v1/staff/workspace/role",headers=headers,
                                      json={"binding_id":chosen}).raise_for_status().json()["access_token"]
                headers = {"Authorization":f"Bearer {selected}"}
            return headers

        local = login(campus,"coord","academic_coordinator")
        outsider = login(remote,"coord","academic_coordinator")
        student = login(campus,"CSE001")
        professor = login(campus,"teacher","professor")
        base = f"/api/v1/staff/academic/offerings/{offering}"
        assert client.get("/api/v1/staff/academic/offerings",headers=outsider).json() == []
        [faculty] = client.get(base+"/faculty",headers=local).raise_for_status().json()
        assert not faculty["allocated"]
        binding = faculty["binding_id"]
        assert client.put(base+f"/faculty/{binding}",headers=outsider,json={"enabled":True}).status_code == 404
        assert client.put(base+f"/faculty/{binding}",headers=local,json={"enabled":True}).status_code == 204
        assert str(offering) in {o["id"] for o in client.get("/api/v1/staff/assessments",headers=professor).json()["courses"]}
        start = datetime.now(UTC)+timedelta(days=30)
        end = start+timedelta(hours=1)
        class_id = str(uuid4())
        path = base+f"/classes/{class_id}"
        draft = {"title":"New class","starts_at":start.isoformat(),"ends_at":end.isoformat(),
                 "classroom":"Synthetic Room","instructor_binding_id":binding}
        assert client.put(path,headers=professor,json=draft).status_code == 403
        assert client.put(path,headers=local,json=draft).status_code == 204
        assert client.get("/api/v1/me/notifications",headers=student).json() == []
        published = {**draft,"published":True}
        assert client.put(path,headers=local,json=published).status_code == 204
        assert client.put(path,headers=local,json=published).status_code == 204
        notices = client.get("/api/v1/me/notifications",headers=student).raise_for_status().json()
        assert [(n["kind"],n["record_id"]) for n in notices] == [("timetable_changed",class_id)]
        assert client.put(base+f"/classes/{uuid4()}",headers=local,json=published).status_code == 409
        assert client.put(base+f"/faculty/{binding}",headers=local,json={"enabled":False}).status_code == 409
        moved = {**published,"starts_at":(start+timedelta(days=1)).isoformat(),
                 "ends_at":(end+timedelta(days=1)).isoformat()}
        assert client.put(path,headers=local,json=moved).status_code == 204
        assert next(c for c in client.get(base+"/classes",headers=local).json() if c["id"]==class_id)["status"]=="rescheduled"
        assert client.put(path,headers=local,json={**moved,"status":"cancelled"}).status_code == 204
        assert client.put(base+f"/faculty/{binding}",headers=local,json={"enabled":False}).status_code == 204
    owner.dispose()
