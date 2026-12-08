"""Publish scope-checked portal notices and count delivery and reads."""

from alembic import op

revision = "0054_targeted_notices"
down_revision = "0053_staff_leave_balances"
branch_labels = None
depends_on = None

FUNCTIONS = ("send_targeted_notice(uuid,text,uuid,text,text,timestamptz)", "targeted_notice_report()")
TENANT = "nullif(current_setting('portal.institution_id',true),'')::uuid"
ACTOR = "nullif(current_setting('portal.user_id',true),'')::uuid"
VISIBLE = f"""institution_id={TENANT} AND published_at<=statement_timestamp()
    AND EXISTS (SELECT 1 FROM portal.students s WHERE (s.institution_id,s.user_id)=({TENANT},{ACTOR}))
    AND (offering_id IS NULL OR EXISTS (SELECT 1 FROM portal.course_offerings o
      WHERE (o.institution_id,o.id)=(student_announcements.institution_id,student_announcements.offering_id)))"""


def upgrade():
    op.execute("""ALTER TABLE portal.student_announcements
      ADD COLUMN audience text CHECK(audience IN ('program','course','mentees')),
      ADD COLUMN audience_target uuid,
      ADD COLUMN requested_publish_at timestamptz,
      ADD CHECK(audience IS NOT NULL OR (audience_target IS NULL AND requested_publish_at IS NULL)),
      ADD CHECK(audience IS NULL OR (audience='mentees')=(audience_target IS NULL))""")
    op.execute(f"""ALTER POLICY student_announcements ON portal.student_announcements USING (
      {VISIBLE} AND (audience IS NULL OR EXISTS(SELECT 1 FROM portal.notifications n
        WHERE (n.institution_id,n.user_id,n.event_key,n.record_id)=
          (student_announcements.institution_id,{ACTOR},student_announcements.id,student_announcements.id)
        AND n.kind='announcement_published' AND n.created_at<=statement_timestamp()))
    )""")
    op.execute("""CREATE FUNCTION portal.send_targeted_notice(
      target uuid, audience_code text, scope_id uuid, subject text, message text, schedule timestamptz
    ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; prior portal.student_announcements%ROWTYPE; starts timestamptz;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor();
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF NOT (
        me.role='management' AND audience_code='program' AND EXISTS (SELECT 1 FROM portal.programs p
          WHERE (p.institution_id,p.id)=(me.institution_id,scope_id))
        OR me.role IN ('professor','assistant_professor') AND audience_code='course'
          AND EXISTS(SELECT 1 FROM portal.assessment_courses() WHERE id=scope_id)
        OR me.role='mentor' AND audience_code='mentees' AND scope_id IS NULL
      ) THEN RETURN 'missing'; END IF;
      starts:=greatest(statement_timestamp(),schedule);
      INSERT INTO portal.student_announcements(institution_id,id,author_id,offering_id,title,body,
        published_at,audience,audience_target,requested_publish_at,decided_by,decided_at)
      VALUES(me.institution_id,target,me.user_id,CASE WHEN audience_code='course' THEN scope_id END,
             subject,message,starts,audience_code,scope_id,schedule,me.user_id,statement_timestamp())
      ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN
        SELECT * INTO prior FROM portal.student_announcements WHERE (institution_id,id)=(me.institution_id,target);
        IF FOUND AND (prior.author_id,prior.audience,prior.title,prior.body)=(me.user_id,audience_code,subject,message)
          AND prior.audience_target IS NOT DISTINCT FROM scope_id
          AND prior.requested_publish_at IS NOT DISTINCT FROM schedule THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      INSERT INTO portal.notifications(institution_id,user_id,event_key,record_id,kind,created_at)
      SELECT s.institution_id,s.user_id,target,target,'announcement_published',starts
      FROM portal.students s JOIN portal.memberships m USING(institution_id,user_id)
      JOIN portal.users u ON u.id=s.user_id
      WHERE s.institution_id=me.institution_id AND m.active AND u.active AND (
        audience_code='program' AND s.program_id=scope_id OR audience_code='course'
          AND EXISTS(SELECT 1 FROM portal.enrollments e WHERE
            (e.institution_id,e.user_id,e.offering_id)=(s.institution_id,s.user_id,scope_id))
        OR audience_code='mentees' AND EXISTS(SELECT 1 FROM portal.staff_mentee_scope x
          WHERE (x.institution_id,x.user_id,x.binding_id,x.student_user_id)=
            (me.institution_id,me.user_id,me.binding_id,s.user_id))
      ) ON CONFLICT DO NOTHING;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'communications','publish_targeted_notice',target,audience_code);
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.targeted_notice_report()
      RETURNS TABLE(id uuid,title text,audience text,published_at timestamptz,recipients bigint,delivered bigint,read_count bigint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT a.id,a.title,a.audience,a.published_at,count(n.id),
        count(n.id) FILTER(WHERE n.created_at<=statement_timestamp()),
        count(n.read_at) FILTER(WHERE n.created_at<=statement_timestamp())
      FROM portal.staff_actor() me JOIN portal.student_announcements a USING(institution_id)
      LEFT JOIN portal.notifications n ON (n.institution_id,n.kind,n.record_id,n.event_key)=
        (a.institution_id,'announcement_published',a.id,a.id)
      WHERE a.audience IS NOT NULL AND (
        me.role='management' OR a.author_id=me.user_id AND
          (me.role IN ('professor','assistant_professor') AND a.audience='course'
           AND EXISTS(SELECT 1 FROM portal.assessment_courses() WHERE id=a.audience_target)
           OR me.role='mentor' AND a.audience='mentees'))
      GROUP BY a.institution_id,a.id ORDER BY a.published_at DESC,a.id LIMIT 100
    $$""")
    for function in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.student_announcements WHERE audience IS NOT NULL)
      THEN RAISE EXCEPTION 'Preserve targeted notices and delivery records before downgrading'; END IF; END $$""")
    for function in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{function}")
    op.execute(f"ALTER POLICY student_announcements ON portal.student_announcements USING ({VISIBLE})")
    op.execute("ALTER TABLE portal.student_announcements DROP COLUMN audience, DROP COLUMN audience_target,"
               " DROP COLUMN requested_publish_at")
