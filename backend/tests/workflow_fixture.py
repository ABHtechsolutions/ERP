import os,secrets
from contextlib import contextmanager
from fastapi.testclient import TestClient
from sqlalchemy import create_engine,text
from app.main import create_app
from scripts.seed_demo import seed
from scripts.seed_staff_demo import add_staff

@contextmanager
def workflow_fixture():
    owner=create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database=="student_portal_test"
    campus="workflow-"+secrets.token_hex(4);password=secrets.token_urlsafe(24)
    seed(owner,password,((campus,"Workflow test",("First Student","Second Student")),))
    with owner.begin() as c:
        institution=c.scalar(text("SELECT id FROM portal.institutions WHERE slug=:slug"),{"slug":campus})
        for role in ("mentor","finance","management","user_admin","academic_coordinator"):
            add_staff(c,institution,role,role.title(),password,(role,))
        c.execute(text("""INSERT INTO portal.staff_mentee_scope(institution_id,user_id,binding_id,student_user_id)
          SELECT b.institution_id,b.user_id,b.id,s.user_id FROM portal.staff_role_bindings b
          JOIN portal.students s USING(institution_id) WHERE b.institution_id=:campus AND b.role='mentor'"""),{"campus":institution})
        c.execute(text("""INSERT INTO portal.staff_department_scope(institution_id,user_id,binding_id,department_id)
          SELECT b.institution_id,b.user_id,b.id,d.id FROM portal.staff_role_bindings b
          JOIN portal.departments d USING(institution_id) WHERE b.institution_id=:campus AND b.role='academic_coordinator'"""),{"campus":institution})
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
        yield client,owner,institution,login
    owner.dispose()
