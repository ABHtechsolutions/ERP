import os
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import create_app
from scripts.seed_staff_demo import add_staff
from scripts.seed_students import seed


def test_invoice_concession_refund_and_shared_balance(tmp_path):
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    password = secrets.token_urlsafe(24)
    north, sibling, south, _ = seed(owner, "finance-" + secrets.token_hex(4), password)
    with owner.begin() as connection:
        add_staff(connection,north.institution_id,"cashier","Cashier",password,("finance","management"))
        add_staff(connection,north.institution_id,"approver","Approver",password,("management",))
        add_staff(connection,south.institution_id,"cashier","Outside Cashier",password,("finance",))
        add_staff(connection,south.institution_id,"approver","Outside Approver",password,("management",))

    with TestClient(create_app(os.environ["PORTAL_TEST_RUNTIME_URL"],secrets.token_urlsafe(48))) as client:
        def login(campus, identifier, role=None):
            prefix = "/api/v1/staff/auth" if role else "/api/v1/auth"
            result = client.post(prefix+"/login",json={"institution":campus.institution,"identifier":identifier,
                                                         "password":password}).raise_for_status().json()
            headers = {"Authorization":f"Bearer {result['access_token']}"}
            if role:
                roles = client.get("/api/v1/staff/workspace",headers=headers).raise_for_status().json()["roles"]
                chosen = next(item["id"] for item in roles if item["code"]==role)
                token = client.put("/api/v1/staff/workspace/role",headers=headers,
                                   json={"binding_id":chosen}).raise_for_status().json()["access_token"]
                headers = {"Authorization":f"Bearer {token}"}
            return headers

        clerk = login(north,"cashier","finance")
        own_approver = login(north,"cashier","management")
        manager = login(north,"approver","management")
        outsider = login(south,"cashier","finance")
        foreign_manager = login(south,"approver","management")
        student = login(north,north.roll)
        unrelated = login(north,sibling.roll)
        base = "/api/v1/staff/finance"
        invoices = base+"/invoices"
        adjustments = base+"/adjustments"
        today = datetime.now(UTC).date()
        invoice_id = str(uuid4())
        invoice = {"id":invoice_id,"student_id":str(north.student_id),"reference":"LOCAL-2026-001",
                   "description":"Synthetic tuition","due_on":(today-timedelta(days=3)).isoformat(),"amount_paise":100000}
        assert client.post(invoices,headers=outsider,json=invoice).status_code==404
        assert client.post(invoices,headers=manager,json=invoice).status_code==403
        assert client.post(invoices,headers=clerk,json=invoice).status_code==204
        assert client.post(invoices,headers=clerk,json=invoice).status_code==204
        assert client.post(invoices,headers=clerk,json={**invoice,"amount_paise":150000}).status_code==409
        assert client.get(invoices,headers=outsider).json()==[]
        overdue = client.get(invoices,headers=clerk,params={"overdue":True}).raise_for_status().json()
        assert [line["id"] for line in overdue]==[invoice_id]
        for _ in range(2):
            assert client.put(invoices+f"/{invoice_id}/reminder",headers=clerk).status_code==204
        assert client.get("/api/v1/me/fees",headers=unrelated).json()["invoices"]==[]

        def request(kind, amount, payment=None):
            ref = str(uuid4())
            body = {"id":ref,"invoice_id":invoice_id,"payment_id":payment,"kind":kind,
                    "amount_paise":amount,"reason":"Synthetic request"}
            assert client.post(adjustments,headers=clerk,json=body).status_code==204
            assert client.post(adjustments,headers=clerk,json=body).status_code==204
            return ref

        approve = {"outcome":"approved","reason":"Synthetic manager review"}
        discount = request("concession",20000)
        decision = adjustments+f"/{discount}/decision"
        assert client.put(decision,headers=own_approver,json=approve).status_code==404
        assert client.put(decision,headers=foreign_manager,json=approve).status_code==404
        assert client.put(decision,headers=manager,json=approve).status_code==204
        assert client.put(decision,headers=manager,json=approve).status_code==204
        summary = client.get("/api/v1/me/fees",headers=student).raise_for_status().json()
        [row] = summary["invoices"]
        assert (row["face_paise"],row["credits_paise"],row["amount_paise"],row["outstanding_paise"]) == (
            100000,20000,80000,80000)

        payment_id = str(uuid4())
        assert client.put(f"/api/v1/me/fees/invoices/{invoice_id}/payments/{payment_id}",
                          params={"method":"bank_transfer"},headers=student,content=b"%PDF-1.4\n%%EOF\n").status_code==204
        second_discount = request("discount",10000)
        assert client.put(adjustments+f"/{second_discount}/decision",headers=manager,json=approve).status_code==409
        queue = client.get("/api/v1/staff/fees/offline",headers=clerk).raise_for_status().json()
        assert [(row["id"],row["amount_paise"]) for row in queue]==[(payment_id,80000)]
        assert client.put(f"/api/v1/staff/fees/offline/{payment_id}/decision",headers=clerk,
                          json={"settled":True,"note":"Synthetic cleared funds"}).status_code==204
        assert client.get(f"/api/v1/me/fees/receipts/{payment_id}",headers=student).content.startswith(b"%PDF")
        assert client.put(adjustments+f"/{second_discount}/decision",headers=manager,json=approve).status_code==409
        assert client.put(invoices+f"/{invoice_id}/reminder",headers=clerk).status_code==409

        refund = request("refund",30000,payment_id)
        too_much = request("refund",60000,payment_id)
        record = adjustments+f"/{refund}/refund"
        assert client.put(record,headers=clerk,json={"reference":"SYNTH-REFUND-001"}).status_code==404
        assert client.put(adjustments+f"/{refund}/decision",headers=manager,json=approve).status_code==204
        assert client.put(adjustments+f"/{too_much}/decision",headers=manager,json=approve).status_code==204
        assert client.put(record,headers=outsider,json={"reference":"SYNTH-REFUND-001"}).status_code==404
        assert client.put(record,headers=clerk,json={"reference":"SYNTH-REFUND-001"}).status_code==204
        assert client.put(record,headers=clerk,json={"reference":"SYNTH-REFUND-001"}).status_code==204
        assert client.put(adjustments+f"/{too_much}/refund",headers=clerk,
                          json={"reference":"SYNTH-REFUND-002"}).status_code==409
        [row] = client.get("/api/v1/me/fees",headers=student).raise_for_status().json()["invoices"]
        assert (row["paid_paise"],row["refunds_paise"],row["outstanding_paise"])==(50000,30000,30000)
        analytics = "/api/v1/staff/management/analytics"
        [fee_group] = client.get(analytics + "/fees", headers=manager).raise_for_status().json()["items"]
        assert fee_group["group_key"] == "overdue_1_30"
        assert fee_group["metrics"] == {
            "invoices": 1, "face_paise": "100000", "credits_paise": "20000",
            "refunds_paise": "30000", "net_paid_paise": "50000", "outstanding_paise": "30000",
        }
        assert client.get(analytics, headers=manager).json()["summary"]["overdue_paise"] == "30000"
        assert client.get(analytics + "/fees", headers=foreign_manager).json()["items"] == []
        student_notes = client.get("/api/v1/me/notifications",headers=student).json()
        kinds = [note["kind"] for note in student_notes]
        for kind in ("fee_invoice_issued","fee_due","fee_adjusted","fee_refund_recorded"):
            assert kinds.count(kind)==1
        assert client.get(f"/api/v1/me/fees/receipts/{payment_id}",headers=student).content.startswith(b"%PDF")
        report = client.get(base+"/reconciliation",headers=manager,params={
            "from_on":(today-timedelta(days=1)).isoformat(),"through_on":(today+timedelta(days=1)).isoformat(),
        }).raise_for_status().json()
        assert {row["status"]:row["amount_paise"] for row in report}=={"settled":80000,"refunded":30000}
        audit = client.get("/api/v1/staff/audit",headers=manager).raise_for_status().json()
        assert sum(row["action"]=="record_refund" for row in audit)==1

        bulk = invoices + "/bulk"
        valid = {**invoice, "id":str(uuid4()), "reference":"AAA-BULK"}
        conflict = {**invoice, "id":str(uuid4()), "amount_paise":12345}
        bad_batch = {"invoices":[valid,conflict]}
        assert client.post(bulk+"/preview",headers=manager,json=bad_batch).status_code == 403
        assert client.post(bulk+"/preview",headers=outsider,json=bad_batch).json()[0]["status"] == "student_unavailable"
        assert [item["status"] for item in client.post(bulk+"/preview",headers=clerk,json=bad_batch).json()] == [
            "ready","invoice_conflict",
        ]
        assert client.post(bulk,headers=clerk,json=bad_batch).status_code == 409
        assert client.get(invoices,headers=clerk,params={"term":valid["reference"]}).json() == []
        second = {**valid, "id":str(uuid4()), "student_id":str(sibling.student_id)}
        batch = {"invoices":[valid,second]}
        for _ in range(2):
            assert client.post(bulk,headers=clerk,json=batch).status_code == 204
        assert len(client.get(invoices,headers=clerk,params={"term":valid["reference"]}).json()) == 2
        assert {item["status"] for item in client.post(bulk+"/preview",headers=clerk,json=batch).json()} == {"already_issued"}
        exported = client.get(base+"/reconciliation/export",headers=manager,params={
            "from_on":(today-timedelta(days=1)).isoformat(),"through_on":(today+timedelta(days=1)).isoformat(),
        }).raise_for_status()
        assert "refunded,1,30000" in exported.text and "settled,1,80000" in exported.text
        due_range = {"from_on":invoice["due_on"],"through_on":invoice["due_on"]}
        details = client.get(invoices+"/export",headers=manager,params=due_range).raise_for_status()
        assert invoice_id in details.text and "100000,20000,30000,50000,30000" in details.text
        isolated = client.get(invoices+"/export",headers=foreign_manager,params=due_range).raise_for_status()
        assert len(isolated.text.splitlines()) == 1
        assert any(row["action"] == "export" and row["after_state"] == "finance_reconciliation"
                   for row in client.get("/api/v1/staff/audit",headers=manager).json())
        policy = base + "/reminder-policy"
        assert client.get(policy,headers=manager).json() == {"enabled":False}
        assert client.put(policy,headers=clerk,json={"enabled":True}).status_code == 403
        assert client.put(policy,headers=manager,json={"enabled":True}).status_code == 204
        assert client.get(policy,headers=foreign_manager).json() == {"enabled":False}
        with owner.begin() as connection:
            connection.execute(text("""UPDATE portal.fee_invoices f SET due_on=(statement_timestamp() AT TIME ZONE
                coalesce((SELECT timezone FROM portal.academic_settings a WHERE a.institution_id=f.institution_id),'UTC'))::date-1
                WHERE f.id=:id"""),
                               {"id":second["id"]})
            assert connection.scalar(text("SELECT portal.deliver_scheduled_fee_reminders()")) == 1
            assert connection.scalar(text("SELECT portal.deliver_scheduled_fee_reminders()")) == 0
        from scripts.run_mentor_worker import demo_delivery, run_fee_email_reminders
        email_policy = base + "/email-reminders"
        consent_path = "/api/v1/me/fee-email-consent"
        assert client.get(email_policy, headers=manager).json()["policy"] == {"enabled": False, "interval_days": 7}
        assert client.put(email_policy, headers=clerk, json={"enabled": True, "interval_days": 7}).status_code == 403
        assert client.put(email_policy, headers=manager, json={"enabled": True, "interval_days": 0}).status_code == 422
        assert client.put(email_policy, headers=manager, json={"enabled": True, "interval_days": 7}).status_code == 204
        assert client.get(email_policy, headers=foreign_manager).json()["policy"]["enabled"] is False
        assert client.get(consent_path, headers=unrelated).json() == {"enabled": False}
        outbox = demo_delivery(tmp_path / "fees", subject="Synthetic fee reminder")
        assert run_fee_email_reminders(owner, outbox, synthetic=True) == 0
        assert client.put(consent_path, headers=unrelated, json={"enabled": True}).status_code == 204

        def failed_delivery(*args):
            raise OSError("Synthetic failure")

        assert run_fee_email_reminders(owner, failed_delivery, synthetic=True) == 0
        [queued] = client.get(email_policy, headers=manager).json()["deliveries"]
        assert queued["invoice_id"] == second["id"] and queued["attempts"] == 1 and queued["delivered_at"] is None
        assert client.get(email_policy, headers=foreign_manager).json()["deliveries"] == []
        with owner.begin() as connection:
            connection.execute(text("UPDATE portal.fee_email_deliveries SET retry_at=now() WHERE id=:id"), {"id": queued["id"]})
        assert client.put(consent_path, headers=unrelated, json={"enabled": False}).status_code == 204
        assert run_fee_email_reminders(owner, outbox, synthetic=True) == 0
        assert client.put(consent_path, headers=unrelated, json={"enabled": True}).status_code == 204
        assert run_fee_email_reminders(owner, outbox, synthetic=True) == 1
        assert run_fee_email_reminders(owner, outbox, synthetic=True) == 0
        [delivered] = client.get(email_policy, headers=manager).json()["deliveries"]
        assert delivered["attempts"] == 2 and delivered["delivered_at"]
        assert len(list((tmp_path / "fees").glob("*.eml"))) == 1
        notices = client.get("/api/v1/me/notifications",headers=unrelated).raise_for_status().json()
        assert sum(n["kind"]=="fee_due" and n["record_id"]==second["id"] for n in notices) == 1
    with owner.connect() as connection:
        assert connection.scalar(text("SELECT amount_paise FROM portal.fee_invoices WHERE id=:id"),
                                 {"id":invoice_id})==100000
        assert connection.scalar(text("SELECT amount_paise FROM portal.fee_payments WHERE id=:id"),
                                 {"id":payment_id})==80000
    owner.dispose()
