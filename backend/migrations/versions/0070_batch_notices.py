"""Target portal notices to an institution's program and semester batch."""

from alembic import op

revision = "0070_batch_notices"
down_revision = "0069_academic_alert_policy"
branch_labels = None
depends_on = None

SEND = "send_targeted_notice(uuid,text,uuid,text,text,timestamptz,smallint)"
PUBLISH = "publish_targeted_notice_with_pdf(uuid,text,uuid,text,text,timestamptz,bytea,smallint)"


def upgrade():
    op.execute("""ALTER TABLE portal.student_announcements
      DROP CONSTRAINT student_announcements_audience_check,
      ADD CONSTRAINT student_announcements_audience_check CHECK(audience IN ('program','course','mentees','batch')),
      ADD COLUMN audience_semester smallint,
      ADD CONSTRAINT student_announcements_batch_semester CHECK (
        (audience IS NOT DISTINCT FROM 'batch')=(audience_semester IS NOT NULL)
        AND (audience_semester IS NULL OR audience_semester>0)
      )""")
    op.execute(SEND_NOTICE)
    op.execute(PUBLISH_NOTICE)
    op.execute(f"REVOKE ALL ON FUNCTION portal.{SEND} FROM PUBLIC")
    op.execute(f"REVOKE ALL ON FUNCTION portal.{PUBLISH} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION portal.{PUBLISH} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS(SELECT 1 FROM portal.student_announcements WHERE audience='batch')
      THEN RAISE EXCEPTION 'Preserve batch notices before downgrading'; END IF;
    END $$""")
    op.execute(f"DROP FUNCTION portal.{PUBLISH}")
    op.execute(f"DROP FUNCTION portal.{SEND}")
    op.execute("""ALTER TABLE portal.student_announcements
      DROP CONSTRAINT student_announcements_batch_semester, DROP COLUMN audience_semester,
      DROP CONSTRAINT student_announcements_audience_check,
      ADD CONSTRAINT student_announcements_audience_check CHECK(audience IN ('program','course','mentees'))""")


SEND_NOTICE = """CREATE FUNCTION portal.send_targeted_notice(
      target uuid, audience_code text, scope_id uuid, subject text, message text, schedule timestamptz, cohort smallint
    ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; prior portal.student_announcements%ROWTYPE; starts timestamptz;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor();
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF NOT (
        me.role='management' AND audience_code IN ('program','batch') AND EXISTS (SELECT 1 FROM portal.programs p
          WHERE (p.institution_id,p.id)=(me.institution_id,scope_id))
        OR me.role IN ('professor','assistant_professor') AND audience_code='course'
          AND EXISTS(SELECT 1 FROM portal.assessment_courses() WHERE id=scope_id)
        OR me.role='mentor' AND audience_code='mentees' AND scope_id IS NULL
      ) THEN RETURN 'missing'; END IF;
      IF (audience_code='batch')<>(cohort IS NOT NULL) THEN RETURN 'invalid'; END IF;
      IF audience_code='batch' AND NOT EXISTS (
        SELECT 1 FROM portal.students s
        WHERE (s.institution_id,s.program_id,s.semester)=(me.institution_id,scope_id,cohort)
      ) THEN RETURN 'missing'; END IF;
      starts:=greatest(statement_timestamp(),schedule);
      INSERT INTO portal.student_announcements(institution_id,id,author_id,offering_id,title,body,
        published_at,audience,audience_target,audience_semester,requested_publish_at,decided_by,decided_at)
      VALUES(me.institution_id,target,me.user_id,CASE WHEN audience_code='course' THEN scope_id END,
             subject,message,starts,audience_code,scope_id,cohort,schedule,me.user_id,statement_timestamp())
      ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN
        SELECT * INTO prior FROM portal.student_announcements WHERE (institution_id,id)=(me.institution_id,target);
        IF FOUND AND (prior.author_id,prior.audience,prior.title,prior.body)=(me.user_id,audience_code,subject,message)
          AND prior.audience_target IS NOT DISTINCT FROM scope_id
          AND prior.audience_semester IS NOT DISTINCT FROM cohort
          AND prior.requested_publish_at IS NOT DISTINCT FROM schedule THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      INSERT INTO portal.notifications(institution_id,user_id,event_key,record_id,kind,created_at)
      SELECT s.institution_id,s.user_id,target,target,'announcement_published',starts
      FROM portal.students s JOIN portal.memberships m USING(institution_id,user_id)
      JOIN portal.users u ON u.id=s.user_id
      WHERE s.institution_id=me.institution_id AND m.active AND u.active AND (
        audience_code='program' AND s.program_id=scope_id
        OR audience_code='batch' AND s.program_id=scope_id AND s.semester=cohort
        OR audience_code='course'
          AND EXISTS(SELECT 1 FROM portal.enrollments e WHERE
            (e.institution_id,e.user_id,e.offering_id)=(s.institution_id,s.user_id,scope_id))
        OR audience_code='mentees' AND EXISTS(SELECT 1 FROM portal.staff_mentee_scope x
          WHERE (x.institution_id,x.user_id,x.binding_id,x.student_user_id)=
            (me.institution_id,me.user_id,me.binding_id,s.user_id))
      ) ON CONFLICT DO NOTHING;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'communications','publish_targeted_notice',target,audience_code);
      RETURN 'ok';
    END $$"""


PUBLISH_NOTICE = """CREATE FUNCTION portal.publish_targeted_notice_with_pdf(
      target uuid,audience_code text,scope_id uuid,subject text,message text,schedule timestamptz,document bytea,cohort smallint
    ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; existed boolean; outcome text; prior bytea;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor();
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended(me.institution_id::text||target::text,0));
      SELECT EXISTS(SELECT 1 FROM portal.student_announcements WHERE (institution_id,id)=(me.institution_id,target))
        INTO existed;
      outcome:=portal.send_targeted_notice(target,audience_code,scope_id,subject,message,schedule,cohort);
      IF outcome<>'ok' THEN RETURN outcome; END IF;
      IF existed THEN
        SELECT n.pdf INTO prior FROM portal.notice_attachments n
          WHERE (n.institution_id,n.notice_id)=(me.institution_id,target);
        IF prior IS DISTINCT FROM document THEN RETURN 'conflict'; END IF;
      ELSIF document IS NOT NULL THEN
        INSERT INTO portal.notice_attachments VALUES(me.institution_id,target,document);
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'communications','attach_notice_pdf',target,'attached');
      END IF;
      RETURN 'ok';
    END $$"""
