"""Manage department-scoped exams, eligibility and canonical hall tickets."""

from alembic import op

revision = "0035_exam_administration"
down_revision = "0034_academic_coordination"
branch_labels = None
depends_on = None

FUNCTIONS = (
    "exam_cell_offerings()", "exam_cell_schedule(uuid)", "save_exam_session(uuid,uuid,text,timestamptz,timestamptz,text,text,boolean)",
    "exam_cell_roster(uuid)", "set_exam_eligibility(uuid,uuid,text,text)",
    "prepare_exam_ticket(uuid,uuid)", "write_exam_ticket(uuid,uuid,bytea)",
)

NOTICE_CHECK = """CHECK (
 (kind='submission' AND record_id IS NULL AND num_nonnulls(assignment_id,leave_request_id)=1)
 OR (kind='leave_decision' AND record_id IS NULL AND assignment_id IS NULL AND leave_request_id IS NOT NULL)
 OR (kind IN ('assignment_published','assignment_feedback') AND assignment_id IS NOT NULL
      AND leave_request_id IS NULL AND record_id IS NULL)
 OR (kind IN ('attendance_published','support_response','document_decision','payment_outcome','result_published',
     'announcement_published','course_published','timetable_changed'{extra})
     AND record_id IS NOT NULL AND num_nonnulls(assignment_id,leave_request_id)=0))"""


def upgrade():
    op.execute("""ALTER TABLE portal.exam_sessions ADD COLUMN schedule_revision integer NOT NULL DEFAULT 1 CHECK(schedule_revision>0)""")
    op.execute("""ALTER TABLE portal.exam_registrations ADD COLUMN eligibility_note text,
        ADD COLUMN eligibility_decided_at timestamptz, ADD COLUMN eligibility_decided_by uuid,
        ADD FOREIGN KEY(institution_id,eligibility_decided_by) REFERENCES portal.memberships""")
    op.execute("REVOKE SELECT ON portal.exam_registrations FROM portal_app")
    op.execute("""GRANT SELECT(institution_id,offering_id,exam_id,user_id,eligibility)
                  ON portal.exam_registrations TO portal_app""")
    op.execute("""ALTER TABLE portal.hall_tickets ADD COLUMN schedule_revision integer NOT NULL DEFAULT 1 CHECK(schedule_revision>0)""")
    op.execute("""CREATE TABLE portal.hall_ticket_history (
      institution_id uuid NOT NULL, id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      offering_id uuid NOT NULL, exam_id uuid NOT NULL, user_id uuid NOT NULL,
      schedule_revision integer NOT NULL CHECK(schedule_revision>0), issued_at timestamptz NOT NULL,
      revoked_at timestamptz NOT NULL, proof_digest bytea NOT NULL CHECK(octet_length(proof_digest)=32),
      FOREIGN KEY(institution_id,offering_id,exam_id,user_id) REFERENCES portal.exam_registrations
    )""")
    op.execute("ALTER TABLE portal.hall_ticket_history ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE portal.notifications DROP CONSTRAINT notifications_check, ADD CONSTRAINT notifications_check "
               + NOTICE_CHECK.format(extra=",'exam_changed','hall_ticket_ready'"))
    exam_schedule()
    eligibility_and_tickets()
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def exam_schedule():
    op.execute("""CREATE FUNCTION portal.exam_cell_offerings()
      RETURNS TABLE(id uuid,title text,code text,department text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT o.id,c.title,c.code,d.name FROM portal.staff_actor() me
      JOIN portal.staff_department_scope x
        ON (x.institution_id,x.user_id,x.binding_id)=(me.institution_id,me.user_id,me.binding_id)
      JOIN portal.departments d ON (d.institution_id,d.id)=(x.institution_id,x.department_id)
      JOIN portal.courses c ON (c.institution_id,c.department_id)=(d.institution_id,d.id)
      JOIN portal.course_offerings o ON (o.institution_id,o.course_id)=(c.institution_id,c.id)
      WHERE me.role='exam_cell' AND o.published ORDER BY c.code,o.id
      $$""")
    op.execute("""CREATE FUNCTION portal.exam_cell_schedule(offering uuid)
      RETURNS TABLE(id uuid,title text,starts_at timestamptz,ends_at timestamptz,room text,
                    status text,published boolean,schedule_revision integer)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT e.id,e.title,e.starts_at,e.ends_at,e.room,e.status,e.published_at IS NOT NULL,e.schedule_revision
      FROM portal.staff_actor() me JOIN portal.exam_sessions e USING(institution_id)
      JOIN portal.exam_cell_offerings() o ON o.id=e.offering_id
      WHERE o.id=offering ORDER BY e.starts_at DESC,e.id LIMIT 100
      $$""")
    op.execute("""CREATE FUNCTION portal.save_exam_session(target uuid, offering uuid, exam_title text, starts timestamptz,
      ends timestamptz, room_name text, requested_state text, visible boolean)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; old_exam portal.exam_sessions%ROWTYPE; existed boolean; actual_state text;
            next_revision integer; changed boolean; publish_time timestamptz;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='exam_cell';
      IF NOT FOUND OR NOT EXISTS (SELECT 1 FROM portal.exam_cell_offerings() o WHERE o.id=offering)
      THEN RETURN 'missing'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended(me.institution_id::text||'academic-schedule',0));
      SELECT * INTO old_exam FROM portal.exam_sessions WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
      existed:=FOUND;
      IF existed AND old_exam.offering_id<>offering THEN RETURN 'missing'; END IF;
      IF requested_state NOT IN ('scheduled','cancelled') OR ends<=starts
        OR (requested_state='cancelled' AND NOT existed) THEN RETURN 'invalid'; END IF;
      IF existed AND (old_exam.status='cancelled' AND requested_state<>'cancelled'
        OR old_exam.published_at IS NOT NULL AND NOT visible) THEN RETURN 'conflict'; END IF;
      changed:=NOT existed OR (old_exam.title,old_exam.starts_at,old_exam.ends_at,old_exam.room)
         IS DISTINCT FROM (exam_title,starts,ends,room_name)
        OR (old_exam.status='cancelled') IS DISTINCT FROM (requested_state='cancelled')
        OR (old_exam.published_at IS NOT NULL) IS DISTINCT FROM visible;
      IF NOT changed THEN RETURN 'ok'; END IF;
      IF requested_state='scheduled' AND starts<=statement_timestamp() THEN RETURN 'invalid'; END IF;
      IF visible AND requested_state<>'cancelled' AND (
        EXISTS (SELECT 1 FROM portal.exam_sessions e WHERE e.institution_id=me.institution_id AND e.id<>target
          AND e.published_at IS NOT NULL AND e.status<>'cancelled' AND e.starts_at<ends AND e.ends_at>starts
          AND (e.offering_id=offering OR (room_name IS NOT NULL AND lower(e.room)=lower(room_name))))
        OR EXISTS (SELECT 1 FROM portal.class_sessions s WHERE s.institution_id=me.institution_id AND s.published
          AND s.status<>'cancelled' AND s.starts_at<ends AND s.ends_at>starts
          AND (s.offering_id=offering OR (room_name IS NOT NULL AND lower(s.classroom)=lower(room_name)))))
      THEN RETURN 'conflict'; END IF;
      actual_state:=requested_state;
      IF existed AND requested_state='scheduled' AND old_exam.published_at IS NOT NULL THEN actual_state:='rescheduled'; END IF;
      next_revision:=coalesce(old_exam.schedule_revision+1,1);
      IF visible THEN publish_time:=coalesce(old_exam.published_at,statement_timestamp()); END IF;
      INSERT INTO portal.exam_sessions(institution_id,offering_id,id,reference,title,starts_at,ends_at,room,status,published_at,schedule_revision)
        VALUES(me.institution_id,offering,target,target::text,exam_title,starts,ends,room_name,actual_state,publish_time,next_revision)
      ON CONFLICT(institution_id,id) DO UPDATE SET title=EXCLUDED.title,starts_at=EXCLUDED.starts_at,
        ends_at=EXCLUDED.ends_at,room=EXCLUDED.room,status=EXCLUDED.status,published_at=EXCLUDED.published_at,
        schedule_revision=EXCLUDED.schedule_revision;
      IF visible AND requested_state<>'cancelled' THEN
        INSERT INTO portal.exam_registrations(institution_id,offering_id,exam_id,user_id,eligibility)
          SELECT e.institution_id,e.offering_id,target,e.user_id,'pending' FROM portal.enrollments e
          JOIN portal.memberships m ON (m.institution_id,m.user_id)=(e.institution_id,e.user_id)
          JOIN portal.users u ON u.id=e.user_id
          WHERE (e.institution_id,e.offering_id)=(me.institution_id,offering) AND m.active AND u.active
          ON CONFLICT DO NOTHING;
      END IF;
      IF visible THEN
        UPDATE portal.hall_tickets SET revoked_at=clock_timestamp()
          WHERE (institution_id,exam_id)=(me.institution_id,target) AND revoked_at IS NULL;
        INSERT INTO portal.notifications(institution_id,user_id,event_key,kind,record_id)
          SELECT r.institution_id,r.user_id,gen_random_uuid(),'exam_changed',target FROM portal.exam_registrations r
          WHERE (r.institution_id,r.exam_id)=(me.institution_id,target);
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'exam_cell','schedule',target,
               CASE WHEN existed THEN old_exam.status END,CASE WHEN visible THEN actual_state ELSE 'draft' END);
      RETURN 'ok';
    END $$""")


def eligibility_and_tickets():
    op.execute("""CREATE FUNCTION portal.exam_cell_roster(target uuid)
      RETURNS TABLE(user_id uuid,student text,roll_number text,eligibility text,eligibility_note text,has_ticket boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT s.user_id,s.full_name,s.roll_number,coalesce(r.eligibility,'unregistered'),r.eligibility_note,
        coalesce(h.revoked_at IS NULL AND h.schedule_revision=e.schedule_revision AND h.exam_id IS NOT NULL,false)
      FROM portal.staff_actor() me JOIN portal.exam_sessions e USING(institution_id)
      JOIN portal.exam_cell_offerings() o ON o.id=e.offering_id
      JOIN portal.enrollments n ON (n.institution_id,n.offering_id)=(e.institution_id,e.offering_id)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(n.institution_id,n.user_id)
      LEFT JOIN portal.exam_registrations r ON (r.institution_id,r.offering_id,r.exam_id,r.user_id)
         =(e.institution_id,e.offering_id,e.id,s.user_id)
      LEFT JOIN portal.hall_tickets h ON (h.institution_id,h.offering_id,h.exam_id,h.user_id)
         =(r.institution_id,r.offering_id,r.exam_id,r.user_id)
      WHERE e.id=target ORDER BY s.roll_number LIMIT 250
      $$""")
    op.execute("""CREATE FUNCTION portal.set_exam_eligibility(target uuid, learner uuid, outcome text, evidence text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; exam portal.exam_sessions%ROWTYPE; prior text;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='exam_cell';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT e.* INTO exam FROM portal.exam_sessions e JOIN portal.exam_cell_offerings() o ON o.id=e.offering_id
        WHERE (e.institution_id,e.id)=(me.institution_id,target) FOR UPDATE OF e;
      IF NOT FOUND OR me.user_id=learner OR NOT EXISTS (
        SELECT 1 FROM portal.enrollments n JOIN portal.memberships m USING(institution_id,user_id)
        JOIN portal.users u ON u.id=n.user_id WHERE (n.institution_id,n.offering_id,n.user_id)=(me.institution_id,exam.offering_id,learner)
          AND m.active AND u.active) THEN RETURN 'missing'; END IF;
      IF exam.status='cancelled' OR outcome NOT IN ('pending','eligible','ineligible') OR btrim(evidence)='' THEN RETURN 'invalid'; END IF;
      SELECT eligibility INTO prior FROM portal.exam_registrations
        WHERE (institution_id,offering_id,exam_id,user_id)=(me.institution_id,exam.offering_id,target,learner);
      IF prior=outcome THEN RETURN 'ok'; END IF;
      INSERT INTO portal.exam_registrations(institution_id,offering_id,exam_id,user_id,eligibility,
                                            eligibility_note,eligibility_decided_at,eligibility_decided_by)
        VALUES(me.institution_id,exam.offering_id,target,learner,outcome,evidence,clock_timestamp(),me.user_id)
      ON CONFLICT(institution_id,offering_id,exam_id,user_id) DO UPDATE SET eligibility=EXCLUDED.eligibility,
        eligibility_note=EXCLUDED.eligibility_note,eligibility_decided_at=EXCLUDED.eligibility_decided_at,
        eligibility_decided_by=EXCLUDED.eligibility_decided_by;
      IF outcome<>'eligible' THEN UPDATE portal.hall_tickets SET revoked_at=clock_timestamp()
        WHERE (institution_id,offering_id,exam_id,user_id)=(me.institution_id,exam.offering_id,target,learner)
          AND revoked_at IS NULL; END IF;
      IF exam.published_at IS NOT NULL THEN
        INSERT INTO portal.notifications(institution_id,user_id,event_key,kind,record_id)
          VALUES(me.institution_id,learner,gen_random_uuid(),'exam_changed',target);
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'exam_cell','eligibility',target,prior,outcome);
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.prepare_exam_ticket(target uuid, learner uuid)
      RETURNS TABLE(institution_name text,student text,roll_number text,title text,starts_at timestamptz,
                    ends_at timestamptz,room text,schedule_revision integer,existing_pdf bytea)
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT i.name,s.full_name,s.roll_number,e.title,e.starts_at,e.ends_at,e.room,e.schedule_revision,
        CASE WHEN h.revoked_at IS NULL AND h.schedule_revision=e.schedule_revision THEN h.pdf END
      FROM portal.staff_actor() me JOIN portal.exam_sessions e USING(institution_id)
      JOIN portal.exam_cell_offerings() o ON o.id=e.offering_id
      JOIN portal.exam_registrations r ON (r.institution_id,r.offering_id,r.exam_id)=(e.institution_id,e.offering_id,e.id)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(r.institution_id,r.user_id)
      JOIN portal.institutions i ON i.id=e.institution_id
      LEFT JOIN portal.hall_tickets h ON (h.institution_id,h.offering_id,h.exam_id,h.user_id)
        =(r.institution_id,r.offering_id,r.exam_id,r.user_id)
      WHERE e.id=target AND r.user_id=learner AND learner<>me.user_id AND r.eligibility='eligible'
        AND e.published_at<=statement_timestamp() AND e.status<>'cancelled' FOR UPDATE OF e,r
      $$""")
    op.execute("""CREATE FUNCTION portal.write_exam_ticket(target uuid, learner uuid, document bytea)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; exam portal.exam_sessions%ROWTYPE; old_ticket portal.hall_tickets%ROWTYPE; candidate record;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='exam_cell';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO candidate FROM portal.prepare_exam_ticket(target,learner);
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF candidate.existing_pdf IS NOT NULL THEN RETURN 'ok'; END IF;
      SELECT * INTO exam FROM portal.exam_sessions WHERE (institution_id,id)=(me.institution_id,target);
      SELECT * INTO old_ticket FROM portal.hall_tickets
        WHERE (institution_id,offering_id,exam_id,user_id)=(me.institution_id,exam.offering_id,target,learner) FOR UPDATE;
      IF FOUND THEN
        INSERT INTO portal.hall_ticket_history(institution_id,offering_id,exam_id,user_id,schedule_revision,
                                               issued_at,revoked_at,proof_digest)
        VALUES(old_ticket.institution_id,old_ticket.offering_id,old_ticket.exam_id,old_ticket.user_id,
          old_ticket.schedule_revision,old_ticket.issued_at,coalesce(old_ticket.revoked_at,clock_timestamp()),sha256(old_ticket.pdf));
      END IF;
      INSERT INTO portal.hall_tickets(institution_id,offering_id,exam_id,user_id,issued_at,issued_by,pdf,schedule_revision)
        VALUES(me.institution_id,exam.offering_id,target,learner,clock_timestamp(),me.user_id,document,exam.schedule_revision)
      ON CONFLICT(institution_id,offering_id,exam_id,user_id) DO UPDATE SET issued_at=EXCLUDED.issued_at,revoked_at=NULL,
          issued_by=EXCLUDED.issued_by,pdf=EXCLUDED.pdf,schedule_revision=EXCLUDED.schedule_revision;
      INSERT INTO portal.notifications(institution_id,user_id,event_key,kind,record_id)
        VALUES(me.institution_id,learner,gen_random_uuid(),'hall_ticket_ready',target);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'exam_cell','hall_ticket',target,exam.schedule_revision::text);
      RETURN 'ok';
    END $$""")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM portal.hall_ticket_history)
      OR EXISTS (SELECT 1 FROM portal.notifications WHERE kind IN ('exam_changed','hall_ticket_ready'))
      THEN RAISE EXCEPTION 'Preserve exam and hall ticket history before downgrading'; END IF; END $$""")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP TABLE portal.hall_ticket_history")
    op.execute("""ALTER TABLE portal.exam_registrations DROP COLUMN eligibility_note,
        DROP COLUMN eligibility_decided_at,DROP COLUMN eligibility_decided_by""")
    op.execute("GRANT SELECT ON portal.exam_registrations TO portal_app")
    op.execute("ALTER TABLE portal.hall_tickets DROP COLUMN schedule_revision")
    op.execute("ALTER TABLE portal.exam_sessions DROP COLUMN schedule_revision")
    op.execute("ALTER TABLE portal.notifications DROP CONSTRAINT notifications_check, ADD CONSTRAINT notifications_check "
               + NOTICE_CHECK.format(extra=""))
