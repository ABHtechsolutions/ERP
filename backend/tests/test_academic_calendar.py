import os,secrets
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from fastapi.testclient import TestClient
from sqlalchemy import create_engine,text
from app.main import create_app
from scripts.seed_demo import seed
from scripts.seed_staff_demo import add_staff


def test_calendar_independent_review_scopes_notifications_retries_and_cancellation():
    owner=create_engine(os.environ['PORTAL_TEST_OWNER_URL'],hide_parameters=True)
    assert owner.url.database=='student_portal_test'
    school='calendar-'+secrets.token_hex(4);foreign=school+'-outside';password=secrets.token_urlsafe(24)
    seed(owner,password,((school,'Synthetic calendar',('First','Same cohort','Next semester','Other program')),
                         (foreign,'Other calendar',('Outside',))))
    with owner.begin() as c:
        campus=c.scalar(text('SELECT id FROM portal.institutions WHERE slug=:slug'),{'slug':school})
        outside=c.scalar(text('SELECT id FROM portal.institutions WHERE slug=:slug'),{'slug':foreign})
        program,term=c.execute(text("SELECT program_id,semester FROM portal.students WHERE institution_id=:campus AND roll_number='CSE001'"),{'campus':campus}).one()
        department=c.scalar(text('SELECT id FROM portal.departments WHERE institution_id=:campus LIMIT 1'),{'campus':campus})
        other_program=c.scalar(text("INSERT INTO portal.programs(institution_id,code,name) VALUES(:campus,'OTHER','Other program') RETURNING id"),{'campus':campus})
        c.execute(text("UPDATE portal.students SET semester=:term WHERE institution_id=:campus AND roll_number='CSE003'"),{'campus':campus,'term':term+1})
        c.execute(text("UPDATE portal.students SET program_id=:program WHERE institution_id=:campus AND roll_number='CSE004'"),{'campus':campus,'program':other_program})
        writer=add_staff(c,campus,'writer','Calendar author',password,('academic_coordinator','management'))
        add_staff(c,campus,'reviewer','Separate reviewer',password,('management',))
        add_staff(c,campus,'unassigned','Unassigned coordinator',password,('academic_coordinator',))
        add_staff(c,outside,'reviewer','Outside reviewer',password,('management',))
        c.execute(text("""INSERT INTO portal.staff_department_scope
          SELECT institution_id,user_id,id,:department FROM portal.staff_role_bindings
          WHERE institution_id=:campus AND user_id=:writer AND role='academic_coordinator'"""),{'department':department,'campus':campus,'writer':writer})
    with TestClient(create_app(os.environ['PORTAL_TEST_RUNTIME_URL'],secrets.token_urlsafe(48),demo_enabled=True)) as client:
        def login(name,role=None,school=school):
            prefix='/api/v1/staff' if role else '/api/v1'
            token=client.post(prefix+'/auth/login',json={'institution':school,'identifier':name,'password':password}).raise_for_status().json()['access_token']
            headers={'Authorization':'Bearer '+token}
            if role:
                roles=client.get('/api/v1/staff/workspace',headers=headers).raise_for_status().json()['roles']
                token=client.put('/api/v1/staff/workspace/role',headers=headers,json={'binding_id':next(r['id'] for r in roles if r['code']==role)}).raise_for_status().json()['access_token']
            return {'Authorization':'Bearer '+token}
        author=login('writer','academic_coordinator');self_reviewer=login('writer','management');reviewer=login('reviewer','management')
        unassigned=login('unassigned','academic_coordinator');outsider=login('reviewer','management',foreign)
        students=[login('CSE00'+str(i)) for i in range(1,5)];other=login('CSE001',school=foreign)
        base='/api/v1/staff/academic/calendar';student='/api/v1/me/academic-calendar';dates={'start':'2026-01-01','end':'2026-12-31'}
        event=str(uuid4());path=base+'/'+event
        body={'program':str(program),'term':term,'kind':'holiday','title':'Synthetic academic holiday','details':'Academic calendar only; not an HR leave policy','starts_on':'2026-12-21','ends_on':'2026-12-22'}
        assert client.get(student,params=dates).status_code==401
        assert client.put(path,headers=students[0],json=body).status_code==401
        assert client.put(path,headers=author,json=body).status_code==404
        assert client.put('/api/v1/staff/academic/programs/'+str(program)+'/department',headers=reviewer,json={'department':str(department)}).status_code==204
        for forbidden in (unassigned,outsider):assert client.put(path,headers=forbidden,json=body).status_code==404
        for invalid in ({**body,'ends_on':'2026-12-20'},{**body,'starts_on':'2026-02-30'},{**body,'program':None},{**body,'title':'   '}):
            assert client.put(path,headers=author,json=invalid).status_code==422
        assert client.put(path,headers=author,json=body).status_code==204
        assert client.put(path,headers=author,json=body).status_code==204
        concurrent=base+'/'+str(uuid4())
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert list(pool.map(lambda _:client.put(concurrent,headers=author,json={**body,'title':'Concurrent draft'}).status_code,range(2)))==[204,204]
        assert client.get(base,params=dates,headers=unassigned).json()['events']==[]
        assert client.get(base,params=dates,headers=outsider).json()['events']==[]
        def mine(headers):return client.get(student,params=dates,headers=headers).raise_for_status().json()['events']
        assert mine(students[0])==[]
        def action(name,headers=author,reason=None,target=path):
            return client.post(target+'/actions',headers=headers,json={'action':name,'reason':reason or 'Synthetic '+name})
        for _ in range(2):assert action('submit').status_code==204
        assert action('publish').status_code==403
        assert action('publish',self_reviewer).status_code==404
        assert action('publish',outsider).status_code==404
        assert client.put(path,headers=author,json={**body,'title':'Changed pending payload'}).status_code==409
        assert mine(students[0])==[]
        review_row=next(e for e in client.get(base,params=dates,headers=reviewer).json()['events'] if e['id']==event)
        assert review_row['may_review'] is True and review_row['may_submit'] is False
        for _ in range(2):assert action('publish',reviewer).status_code==204
        for person in students[:2]:assert next(e for e in mine(person) if e['id']==event)['status']=='published'
        for person in [*students[2:],other]:assert not any(e['id']==event for e in mine(person))
        assert client.get(student+'/'+event,headers=students[0]).json()['id']==event
        for person in [*students[2:],other]:assert client.get(student+'/'+event,headers=person).status_code==404
        assert client.put(path,headers=author,json={**body,'details':'Cannot change approved contents'}).status_code==409
        assert client.put(path,headers=author,json=body).status_code==204
        for _ in range(2):assert action('request_cancellation').status_code==204
        assert next(e for e in mine(students[0]) if e['id']==event)['status']=='published'
        assert action('cancel',self_reviewer).status_code==404
        for _ in range(2):assert action('cancel',reviewer).status_code==204
        assert next(e for e in mine(students[0]) if e['id']==event)['status']=='cancelled'
        notices=client.get('/api/v1/me/notifications',headers=students[0]).json()
        assert sorted(n['kind'] for n in notices if n['record_id']==event)==['calendar_cancelled','calendar_published']
        for person in [*students[2:],other]:assert not any(n['record_id']==event for n in client.get('/api/v1/me/notifications',headers=person).json())
        second=base+'/'+str(uuid4())
        assert client.put(second,headers=author,json={**body,'title':'Review return'}).status_code==204
        assert action('submit',target=second).status_code==204
        assert action('reject',reviewer,target=second).status_code==204
        assert client.put(second,headers=author,json={**body,'title':'Revised date'}).status_code==204
        assert action('submit',target=second).status_code==204
        assert action('publish',reviewer,target=second).status_code==204
        assert action('request_cancellation',target=second).status_code==204
        assert action('reject_cancellation',reviewer,target=second).status_code==204
        assert next(e for e in mine(students[0]) if e['id']==second.rsplit('/',1)[-1])['status']=='published'
        for dates_bad in ({'start':'2026-01-01','end':'2027-01-02'},{'start':'2026-12-10','end':'2026-12-09'}):
            assert client.get(student,params=dates_bad,headers=students[0]).status_code==422
        with owner.begin() as c:
            actions=c.scalars(text("SELECT action FROM portal.staff_audit_events WHERE institution_id=:campus AND module='academic_calendar' ORDER BY occurred_at,id"),{'campus':campus}).all()
            assert actions.count('publish')==2 and actions.count('cancel')==1 and actions.count('reject_cancellation')==1
    owner.dispose()
