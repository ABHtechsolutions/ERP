from uuid import uuid4
from datetime import datetime,UTC,timedelta
from sqlalchemy import text
from tests.workflow_fixture import workflow_fixture
from app.core.pdf import text_pdf


def test_scholarship_requires_owned_verified_evidence_and_separate_management_approval():
    with workflow_fixture() as (client,owner,institution,login):
        one,two,finance,manager=login("CSE001"),login("CSE002"),login("finance","finance"),login("management","management")
        scheme={"id":str(uuid4()),"title":"Synthetic merit support","requirements":"Verified prior marksheet and Finance eligibility review",
          "amount_paise":1000,"closes_at":(datetime.now(UTC)+timedelta(days=10)).isoformat()}
        assert client.post("/api/v1/staff/scholarships",headers=finance,json=scheme).status_code==204
        assert client.post("/api/v1/staff/scholarships",headers=finance,json=scheme).status_code==204
        with owner.begin() as c:
            user=c.scalar(text("SELECT user_id FROM portal.students WHERE institution_id=:campus AND roll_number='CSE001'"),{"campus":institution})
            document=uuid4()
            c.execute(text("""INSERT INTO portal.student_documents(institution_id,id,user_id,kind,purpose,attachment,status,reviewed_at)
              VALUES(:campus,:id,:user,'prior_marksheet','Synthetic verified evidence',:pdf,'verified',now())"""),
              {"campus":institution,"id":document,"user":user,"pdf":text_pdf(["Synthetic marksheet"])})
        own=client.get("/api/v1/me/scholarships",headers=one).raise_for_status().json()
        assert len(own["schemes"])==1
        invoice=own["invoices"][0]["id"]
        application={"id":str(uuid4()),"scheme_id":scheme["id"],"invoice_id":invoice,"document_id":str(document),"statement":"Please review my synthetic scholarship application"}
        path="/api/v1/me/scholarships"
        assert client.post(path,headers=two,json=application).status_code==404
        before=client.get("/api/v1/me/fees",headers=one).json()["outstanding_paise"]
        assert client.post(path,headers=one,json=application).status_code==204
        assert client.post(path,headers=one,json=application).status_code==204
        assert client.post(path,headers=one,json={**application,"id":str(uuid4())}).status_code==409
        review="/api/v1/staff/scholarships/"+application["id"]+"/decision"
        assert client.put(review,headers=finance,json={"propose":True,"reason":"Verified eligibility and documents"}).status_code==204
        after_proposal=client.get(path,headers=one).raise_for_status().json()
        assert after_proposal["applications"][0]["status"]=="proposed"
        assert after_proposal["outcomes"][0]["status"]=="pending"
        assert client.get("/api/v1/me/fees",headers=one).json()["outstanding_paise"]==before
        final="/api/v1/staff/finance/adjustments/"+application["id"]+"/decision"
        assert client.put(final,headers=finance,json={"outcome":"approved","reason":"Approved synthetic scholarship"}).status_code==403
        assert client.put(final,headers=manager,json={"outcome":"approved","reason":"Approved synthetic scholarship"}).status_code==204
        assert client.get("/api/v1/me/fees",headers=one).json()["outstanding_paise"]==before-1000
        finalstate=client.get(path,headers=one).json()
        assert finalstate["outcomes"][0]["status"]=="applied"
        assert client.get(path,headers=two).json()["applications"]==[]
