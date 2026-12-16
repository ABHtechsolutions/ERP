"""Student attendance disputes with scoped HOD review and immutable outcomes."""
from alembic import op
revision = "0090_attendance_requests"
down_revision = "0089_student_oidc"
branch_labels = None
depends_on = None

def upgrade():
    op.execute("""CREATE TABLE portal.attendance_requests (
      institution_id uuid NOT NULL,id uuid NOT NULL,user_id uuid NOT NULL,session_id uuid NOT NULL,
      reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 5 AND 1000),
      status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected','cancelled')),
      created_at timestamptz NOT NULL DEFAULT clock_timestamp(),reviewed_at timestamptz,
      reviewer uuid,note text,PRIMARY KEY(institution_id,id),UNIQUE(institution_id,user_id,session_id),
      FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id),
      FOREIGN KEY(institution_id,session_id) REFERENCES portal.class_sessions(institution_id,id),
      FOREIGN KEY(institution_id,reviewer) REFERENCES portal.memberships(institution_id,user_id),
      CHECK(reviewer IS NULL OR reviewer<>user_id),
      CHECK((status='pending' AND reviewer IS NULL AND reviewed_at IS NULL) OR
        (status<>'pending' AND reviewed_at IS NOT NULL AND length(btrim(note)) BETWEEN 1 AND 1000))
    );
    ALTER TABLE portal.attendance_requests ENABLE ROW LEVEL SECURITY;
    GRANT SELECT ON portal.attendance_requests TO portal_app;
    CREATE POLICY own_requests ON portal.attendance_requests FOR SELECT TO portal_app USING(
      institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid
      AND user_id=nullif(current_setting('portal.user_id',true),'')::uuid);
    """)
    op.execute("""CREATE FUNCTION portal.submit_attendance_request(operation uuid,session uuid,reason text) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE campus uuid:=nullif(current_setting('portal.institution_id',true),'')::uuid;
      learner uuid:=nullif(current_setting('portal.user_id',true),'')::uuid;
      prior portal.attendance_requests%ROWTYPE;
      BEGIN
        PERFORM 1 FROM portal.attendance_marks m JOIN portal.class_sessions c
          ON (c.institution_id,c.id)=(m.institution_id,m.session_id)
          WHERE (m.institution_id,m.user_id,m.session_id)=(campus,learner,session)
            AND c.published AND c.attendance_published_at IS NOT NULL;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        INSERT INTO portal.attendance_requests(institution_id,id,user_id,session_id,reason)
          VALUES(campus,operation,learner,session,reason) ON CONFLICT DO NOTHING;
        IF FOUND THEN RETURN 'ok'; END IF;
        SELECT * INTO prior FROM portal.attendance_requests WHERE (institution_id,id)=(campus,operation);
        IF FOUND AND (prior.user_id,prior.session_id,prior.reason)=(learner,session,reason) THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END $$;
      CREATE FUNCTION portal.attendance_request_queue() RETURNS SETOF portal.attendance_requests
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT r.* FROM portal.attendance_requests r JOIN portal.staff_correction_queue() q
          ON (q.session_id,q.student_id)=(r.session_id,r.user_id)
        JOIN portal.staff_actor() me ON me.institution_id=r.institution_id
        ORDER BY r.created_at,r.id LIMIT 200
      $$;
      CREATE FUNCTION portal.decide_attendance_request(target uuid,approve boolean,reason text,
        expected_status text,expected_credit numeric,new_status text,new_credit numeric) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record; r portal.attendance_requests%ROWTYPE; outcome text;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role IN ('hod','academic_coordinator');
        IF NOT FOUND OR NOT portal.staff_action_allowed('teaching_attendance') THEN RETURN 'missing'; END IF;
        SELECT a.* INTO r FROM portal.attendance_requests a
          JOIN portal.attendance_request_queue() q ON (q.institution_id,q.id)=(a.institution_id,a.id)
          WHERE (a.institution_id,a.id)=(me.institution_id,target) FOR UPDATE OF a;
        IF NOT FOUND OR r.user_id=me.user_id THEN RETURN 'missing'; END IF;
        IF r.status<>'pending' THEN
          IF r.reviewer=me.user_id AND r.note=reason AND r.status=(CASE WHEN approve THEN 'approved' ELSE 'rejected' END)
          THEN RETURN 'ok'; END IF;
          RETURN 'conflict';
        END IF;
        IF approve THEN
          outcome:=portal.staff_correct_mark(target,r.session_id,r.user_id,expected_status,expected_credit,new_status,new_credit,reason);
          IF outcome<>'ok' THEN RETURN outcome; END IF;
        END IF;
        UPDATE portal.attendance_requests SET status=CASE WHEN approve THEN 'approved' ELSE 'rejected' END,
          reviewer=me.user_id,note=decide_attendance_request.reason,reviewed_at=clock_timestamp()
          WHERE (institution_id,id)=(me.institution_id,target);
        INSERT INTO portal.notifications(institution_id,user_id,event_key,kind,record_id)
          VALUES(me.institution_id,r.user_id,md5('attendance-request:'||target)::uuid,'attendance_published',r.session_id)
          ON CONFLICT DO NOTHING;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
          VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'attendance','request_decision',target,'pending',
            CASE WHEN approve THEN 'approved' ELSE 'rejected' END);
        RETURN 'ok';
      END $$;
    """)
    for signature in ('submit_attendance_request(uuid,uuid,text)', 'attendance_request_queue()',
                      'decide_attendance_request(uuid,boolean,text,text,numeric,text,numeric)'):
        op.execute(f'REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC')
        op.execute(f'GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app')

def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.attendance_requests)
      THEN RAISE EXCEPTION 'Preserve attendance dispute history'; END IF; END $$""")
    op.execute('DROP FUNCTION portal.decide_attendance_request(uuid,boolean,text,text,numeric,text,numeric)')
    op.execute('DROP FUNCTION portal.attendance_request_queue()')
    op.execute('DROP FUNCTION portal.submit_attendance_request(uuid,uuid,text)')
    op.execute('DROP TABLE portal.attendance_requests')
