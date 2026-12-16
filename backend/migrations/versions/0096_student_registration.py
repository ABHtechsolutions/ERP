"""Scoped registration windows and historical course access changes."""
import re
from alembic import op
from sqlalchemy import text
revision="0096_student_registration"
down_revision="0095_alumni_campaigns"
branch_labels=None
depends_on=None

def upgrade():
    op.execute("""CREATE TABLE portal.registration_windows(
      institution_id uuid NOT NULL,id uuid NOT NULL,program_id uuid NOT NULL,semester_id uuid NOT NULL,
      semester_number integer NOT NULL CHECK(semester_number BETWEEN 1 AND 32767),
      opens_at timestamptz NOT NULL,closes_at timestamptz NOT NULL,created_by uuid NOT NULL,
      PRIMARY KEY(institution_id,id),UNIQUE(institution_id,program_id,semester_id),
      FOREIGN KEY(institution_id,program_id) REFERENCES portal.programs,
      FOREIGN KEY(institution_id,semester_id) REFERENCES portal.semesters,
      FOREIGN KEY(institution_id,created_by) REFERENCES portal.memberships,CHECK(opens_at<closes_at));
      CREATE TABLE portal.registration_options(
      institution_id uuid NOT NULL,window_id uuid NOT NULL,offering_id uuid NOT NULL,capacity integer NOT NULL CHECK(capacity BETWEEN 1 AND 100000),
      PRIMARY KEY(institution_id,window_id,offering_id),FOREIGN KEY(institution_id,window_id) REFERENCES portal.registration_windows,
      FOREIGN KEY(institution_id,offering_id) REFERENCES portal.course_offerings);
      CREATE TABLE portal.registration_requests(
      institution_id uuid NOT NULL,id uuid NOT NULL,user_id uuid NOT NULL,window_id uuid NOT NULL,
      kind text NOT NULL CHECK(kind IN ('semester','elective','add','drop')),offering_id uuid,
      reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 5 AND 1000),
      status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
      submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),reviewer uuid,note text,reviewed_at timestamptz,
      PRIMARY KEY(institution_id,id),FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id),
      FOREIGN KEY(institution_id,window_id) REFERENCES portal.registration_windows,
      FOREIGN KEY(institution_id,offering_id) REFERENCES portal.course_offerings,
      FOREIGN KEY(institution_id,reviewer) REFERENCES portal.memberships,
      CHECK((kind='semester')=(offering_id IS NULL)),CHECK(reviewer IS NULL OR reviewer<>user_id));
      CREATE UNIQUE INDEX one_pending_registration_request ON portal.registration_requests(institution_id,user_id,window_id,kind,coalesce(offering_id,'00000000-0000-0000-0000-000000000000'::uuid)) WHERE status='pending';
      CREATE TABLE portal.withdrawn_enrollments(
      institution_id uuid NOT NULL,user_id uuid NOT NULL,offering_id uuid NOT NULL,request_id uuid NOT NULL,
      PRIMARY KEY(institution_id,user_id,offering_id),
      FOREIGN KEY(institution_id,user_id,offering_id) REFERENCES portal.enrollments(institution_id,user_id,offering_id),
      FOREIGN KEY(institution_id,request_id) REFERENCES portal.registration_requests);
      CREATE TABLE portal.student_term_enrollments(
      institution_id uuid NOT NULL,user_id uuid NOT NULL,window_id uuid NOT NULL,request_id uuid NOT NULL,
      PRIMARY KEY(institution_id,user_id,window_id),FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id),
      FOREIGN KEY(institution_id,window_id) REFERENCES portal.registration_windows,
      FOREIGN KEY(institution_id,request_id) REFERENCES portal.registration_requests);
    """)
    tenant="nullif(current_setting('portal.institution_id',true),'')::uuid"
    actor="nullif(current_setting('portal.user_id',true),'')::uuid"
    for table in ('registration_windows','registration_options','registration_requests','withdrawn_enrollments','student_term_enrollments'):
        op.execute(f'ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY')
        op.execute(f'GRANT SELECT ON portal.{table} TO portal_app')
        expression=f'institution_id={tenant}'
        if table not in ('registration_windows','registration_options'):expression+=f' AND user_id={actor}'
        if table=='registration_windows':expression+=f' AND EXISTS(SELECT 1 FROM portal.students s WHERE (s.institution_id,s.user_id,s.program_id)=(registration_windows.institution_id,{actor},registration_windows.program_id))'
        if table=='registration_options':expression+=' AND EXISTS(SELECT 1 FROM portal.registration_windows w WHERE (w.institution_id,w.id)=(registration_options.institution_id,registration_options.window_id))'
        op.execute(f'CREATE POLICY own_registration ON portal.{table} FOR SELECT TO portal_app USING({expression})')
    op.execute("""CREATE POLICY active_enrollment_only ON portal.enrollments AS RESTRICTIVE FOR SELECT TO portal_app USING(
      NOT EXISTS(SELECT 1 FROM portal.withdrawn_enrollments w WHERE (w.institution_id,w.user_id,w.offering_id)=(enrollments.institution_id,enrollments.user_id,enrollments.offering_id)));
      CREATE VIEW portal.current_enrollments WITH(security_invoker=true) AS SELECT e.* FROM portal.enrollments e
        WHERE NOT EXISTS(SELECT 1 FROM portal.withdrawn_enrollments w WHERE (w.institution_id,w.user_id,w.offering_id)=(e.institution_id,e.user_id,e.offering_id));
      GRANT SELECT ON portal.current_enrollments TO portal_app;
    """)
    # Keep historical FK targets intact while closing all existing function read paths.
    definitions=op.get_bind().execute(text("""SELECT pg_get_functiondef(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
      WHERE n.nspname='portal' AND p.prokind='f' AND p.prosrc LIKE '%portal.enrollments%'""")).scalars().all()
    for definition in definitions:
        updated=re.sub(r'(?i)(\bFROM|\bJOIN)\s+portal\.enrollments\b',r'\1 portal.current_enrollments',definition)
        if updated!=definition:op.execute(updated)
    op.execute("""CREATE FUNCTION portal.registration_staff_scope(campus uuid,program uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT EXISTS(SELECT 1 FROM portal.staff_actor() me JOIN portal.program_departments p ON p.institution_id=me.institution_id
          JOIN portal.staff_department_scope d ON (d.institution_id,d.department_id,d.user_id,d.binding_id)=(p.institution_id,p.department_id,me.user_id,me.binding_id)
          WHERE me.role IN ('hod','academic_coordinator') AND (p.institution_id,p.program_id)=(campus,program))
      $$;
      CREATE FUNCTION portal.publish_registration_window(target uuid,program uuid,semester uuid,number integer,first_time timestamptz,last_time timestamptz,options jsonb) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record;item jsonb;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor();
        IF NOT FOUND OR NOT portal.registration_staff_scope(me.institution_id,program) THEN RETURN 'missing'; END IF;
        IF last_time<=clock_timestamp() OR first_time>=last_time OR jsonb_array_length(options)<1 OR jsonb_array_length(options)>100 THEN RETURN 'invalid'; END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended('registration-window:'||me.institution_id||program||semester,0));
        IF EXISTS(SELECT 1 FROM portal.registration_windows WHERE institution_id=me.institution_id AND (id=target OR (program_id,semester_id)=(program,semester))) THEN RETURN 'conflict'; END IF;
        FOR item IN SELECT * FROM jsonb_array_elements(options) LOOP
          IF NOT EXISTS(SELECT 1 FROM portal.course_offerings o JOIN portal.teaching_scope() sc
            ON (sc.institution_id,sc.offering_id)=(o.institution_id,o.id)
            WHERE (o.institution_id,o.id,o.semester_id)=(me.institution_id,(item->>'offering_id')::uuid,semester) AND o.published)
          THEN RETURN 'invalid'; END IF;
        END LOOP;
        INSERT INTO portal.registration_windows VALUES(me.institution_id,target,program,semester,number,first_time,last_time,me.user_id);
        FOR item IN SELECT * FROM jsonb_array_elements(options) LOOP
          IF NOT EXISTS(SELECT 1 FROM portal.course_offerings WHERE (institution_id,id,semester_id)=(me.institution_id,(item->>'offering_id')::uuid,semester) AND published) THEN
            RAISE EXCEPTION 'Registration option does not belong to the selected semester'; END IF;
          INSERT INTO portal.registration_options VALUES(me.institution_id,target,(item->>'offering_id')::uuid,(item->>'capacity')::integer);
        END LOOP;
        RETURN 'ok';
      END $$;
      CREATE FUNCTION portal.submit_registration(operation uuid,registration_window uuid,kind text,offering uuid,reason text) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE campus uuid:=nullif(current_setting('portal.institution_id',true),'')::uuid;
      actor uuid:=nullif(current_setting('portal.user_id',true),'')::uuid;
      w portal.registration_windows%ROWTYPE;old portal.registration_requests%ROWTYPE;slots integer;
      BEGIN
        SELECT * INTO w FROM portal.registration_windows WHERE (institution_id,id)=(campus,registration_window) FOR UPDATE;
        IF NOT FOUND OR NOT EXISTS(SELECT 1 FROM portal.students WHERE (institution_id,user_id,program_id)=(campus,actor,w.program_id)) THEN RETURN 'missing'; END IF;
        SELECT * INTO old FROM portal.registration_requests WHERE (institution_id,id)=(campus,operation);
        IF FOUND THEN
          IF (old.user_id,old.window_id,old.kind,old.reason)=(actor,registration_window,kind,reason) AND old.offering_id IS NOT DISTINCT FROM offering THEN RETURN 'ok'; END IF;
          RETURN 'conflict';
        END IF;
        IF clock_timestamp()<w.opens_at OR clock_timestamp()>=w.closes_at THEN RETURN 'conflict'; END IF;
        IF kind='semester' THEN
          IF EXISTS(SELECT 1 FROM portal.student_term_enrollments WHERE (institution_id,user_id,window_id)=(campus,actor,registration_window)) THEN RETURN 'conflict'; END IF;
        ELSE
          SELECT capacity INTO slots FROM portal.registration_options WHERE (institution_id,window_id,offering_id)=(campus,registration_window,offering);
          IF NOT FOUND THEN RETURN 'missing'; END IF;
          IF NOT EXISTS(SELECT 1 FROM portal.student_term_enrollments WHERE (institution_id,user_id,window_id)=(campus,actor,registration_window)) THEN RETURN 'conflict'; END IF;
          IF kind='drop' THEN
            IF NOT EXISTS(SELECT 1 FROM portal.current_enrollments WHERE (institution_id,user_id,offering_id)=(campus,actor,offering)) THEN RETURN 'missing'; END IF;
          ELSE
            IF EXISTS(SELECT 1 FROM portal.current_enrollments WHERE (institution_id,user_id,offering_id)=(campus,actor,offering)) THEN RETURN 'conflict'; END IF;
            IF (SELECT count(*) FROM portal.current_enrollments WHERE (institution_id,offering_id)=(campus,offering))+
              (SELECT count(*) FROM portal.registration_requests WHERE institution_id=campus AND offering_id=offering AND status='pending' AND registration_requests.kind IN ('elective','add'))>=slots THEN RETURN 'conflict'; END IF;
            IF kind='elective' AND (NOT EXISTS(SELECT 1 FROM portal.course_offerings WHERE (institution_id,id)=(campus,offering) AND elective) OR
              EXISTS(SELECT 1 FROM portal.registration_requests q WHERE (q.institution_id,q.user_id,q.window_id)=(campus,actor,registration_window) AND q.kind='elective'
                AND (q.status='pending' OR (q.status='approved' AND EXISTS(SELECT 1 FROM portal.current_enrollments e WHERE (e.institution_id,e.user_id,e.offering_id)=(q.institution_id,q.user_id,q.offering_id)))))) THEN RETURN 'conflict'; END IF;
          END IF;
        END IF;
        INSERT INTO portal.registration_requests(institution_id,id,user_id,window_id,kind,offering_id,reason)
          VALUES(campus,operation,actor,registration_window,kind,offering,reason) ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN RETURN 'conflict'; END IF;
        RETURN 'ok';
      END $$;
      CREATE FUNCTION portal.registration_queue() RETURNS SETOF portal.registration_requests
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT r.* FROM portal.registration_requests r JOIN portal.registration_windows w ON (w.institution_id,w.id)=(r.institution_id,r.window_id)
          WHERE portal.registration_staff_scope(w.institution_id,w.program_id) ORDER BY r.submitted_at,r.id LIMIT 200
      $$;
      CREATE FUNCTION portal.review_registration(target uuid,approve boolean,reason text) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record;r portal.registration_requests%ROWTYPE;w portal.registration_windows%ROWTYPE;o portal.course_offerings%ROWTYPE;slots integer;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor();
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        SELECT q.* INTO r FROM portal.registration_queue() q WHERE q.id=target AND q.institution_id=me.institution_id;
        IF NOT FOUND OR r.user_id=me.user_id THEN RETURN 'missing'; END IF;
        SELECT * INTO w FROM portal.registration_windows WHERE (institution_id,id)=(r.institution_id,r.window_id) FOR UPDATE;
        SELECT * INTO r FROM portal.registration_requests WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
        IF r.status<>'pending' THEN
          IF r.reviewer=me.user_id AND r.note=reason AND r.status=(CASE WHEN approve THEN 'approved' ELSE 'rejected' END) THEN RETURN 'ok'; END IF;
          RETURN 'conflict'; END IF;
        IF approve THEN
          IF r.kind='semester' THEN
            INSERT INTO portal.student_term_enrollments VALUES(r.institution_id,r.user_id,r.window_id,r.id);
            UPDATE portal.students SET semester=w.semester_number WHERE (institution_id,user_id)=(r.institution_id,r.user_id);
          ELSIF r.kind='drop' THEN
            IF NOT EXISTS(SELECT 1 FROM portal.current_enrollments WHERE (institution_id,user_id,offering_id)=(r.institution_id,r.user_id,r.offering_id)) THEN RETURN 'conflict'; END IF;
            INSERT INTO portal.withdrawn_enrollments VALUES(r.institution_id,r.user_id,r.offering_id,r.id);
          ELSE
            PERFORM 1 FROM portal.course_offerings WHERE (institution_id,id)=(r.institution_id,r.offering_id) FOR UPDATE;
            SELECT capacity INTO slots FROM portal.registration_options WHERE (institution_id,window_id,offering_id)=(r.institution_id,r.window_id,r.offering_id);
            IF (SELECT count(*) FROM portal.current_enrollments WHERE (institution_id,offering_id)=(r.institution_id,r.offering_id))>=slots THEN RETURN 'conflict'; END IF;
            SELECT * INTO o FROM portal.course_offerings WHERE (institution_id,id)=(r.institution_id,r.offering_id);
            INSERT INTO portal.enrollments(institution_id,user_id,offering_id,course_id) VALUES(r.institution_id,r.user_id,r.offering_id,o.course_id) ON CONFLICT DO NOTHING;
            DELETE FROM portal.withdrawn_enrollments WHERE (institution_id,user_id,offering_id)=(r.institution_id,r.user_id,r.offering_id);
          END IF;
        END IF;
        UPDATE portal.registration_requests SET status=CASE WHEN approve THEN 'approved' ELSE 'rejected' END,
          reviewer=me.user_id,note=review_registration.reason,reviewed_at=clock_timestamp() WHERE (institution_id,id)=(r.institution_id,r.id);
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
          VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'academic','registration_decision',r.id,'pending',CASE WHEN approve THEN 'approved' ELSE 'rejected' END);
        RETURN 'ok';
      END $$;
    """)
    op.execute("""CREATE FUNCTION portal.student_registration_options() RETURNS TABLE(window_id uuid,offering_id uuid,capacity integer,title text,code text,elective boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT x.window_id,x.offering_id,x.capacity,c.title,c.code,o.elective FROM portal.registration_options x
        JOIN portal.registration_windows w ON (w.institution_id,w.id)=(x.institution_id,x.window_id)
        JOIN portal.students s ON (s.institution_id,s.program_id)=(w.institution_id,w.program_id)
        JOIN portal.course_offerings o ON (o.institution_id,o.id)=(x.institution_id,x.offering_id)
        JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
        WHERE s.institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid
          AND s.user_id=nullif(current_setting('portal.user_id',true),'')::uuid
      $$;
      REVOKE ALL ON FUNCTION portal.student_registration_options() FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION portal.student_registration_options() TO portal_app;
    """)
    op.execute("""CREATE FUNCTION portal.registration_configuration() RETURNS jsonb
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT jsonb_build_object('programs',coalesce((SELECT jsonb_agg(jsonb_build_object('id',p.id,'name',p.name))
        FROM portal.programs p WHERE p.institution_id=me.institution_id AND portal.registration_staff_scope(p.institution_id,p.id)),'[]'::jsonb),
        'semesters',coalesce((SELECT jsonb_agg(jsonb_build_object('id',s.id,'label',s.label)) FROM portal.semesters s
          WHERE s.institution_id=me.institution_id),'[]'::jsonb),
        'offerings',coalesce((SELECT jsonb_agg(jsonb_build_object('id',o.id,'semester_id',o.semester_id,'title',c.title,'code',c.code))
          FROM portal.teaching_scope() sc JOIN portal.course_offerings o ON (o.institution_id,o.id)=(sc.institution_id,sc.offering_id)
          JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id) WHERE o.published),'[]'::jsonb))
        FROM portal.staff_actor() me WHERE me.role IN ('hod','academic_coordinator')
      $$;
      REVOKE ALL ON FUNCTION portal.registration_configuration() FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION portal.registration_configuration() TO portal_app;
    """)
    for fn in ('registration_staff_scope(uuid,uuid)','publish_registration_window(uuid,uuid,uuid,integer,timestamptz,timestamptz,jsonb)',
      'submit_registration(uuid,uuid,text,uuid,text)','registration_queue()','review_registration(uuid,boolean,text)'):
        op.execute(f'REVOKE ALL ON FUNCTION portal.{fn} FROM PUBLIC')
        if not fn.startswith('registration_staff_scope'):op.execute(f'GRANT EXECUTE ON FUNCTION portal.{fn} TO portal_app')

def downgrade():
    raise RuntimeError('Preserve enrollment, withdrawal and academic history')
