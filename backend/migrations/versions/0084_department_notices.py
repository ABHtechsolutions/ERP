"""Target notices by the institution's explicit program department mapping."""

from alembic import op

revision = "0084_department_notices"
down_revision = "0083_academic_sections"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE portal.student_announcements DROP CONSTRAINT student_announcements_audience_check,
      ADD CONSTRAINT student_announcements_audience_check CHECK(
        audience IN ('program','course','mentees','batch','department'))""")
    op.execute(PUBLISH)


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS(SELECT 1 FROM portal.student_announcements WHERE audience='department')
      THEN RAISE EXCEPTION 'Preserve department notices before downgrading'; END IF;
    END $$""")
    op.execute(ORIGINAL.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
    op.execute("""ALTER TABLE portal.student_announcements DROP CONSTRAINT student_announcements_audience_check,
      ADD CONSTRAINT student_announcements_audience_check CHECK(audience IN ('program','course','mentees','batch'))""")


ORIGINAL = """CREATE FUNCTION portal.send_targeted_notice(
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


PUBLISH = """CREATE OR REPLACE FUNCTION portal.send_targeted_notice(
      target uuid, audience_code text, scope_id uuid, subject text, message text, schedule timestamptz, cohort smallint
    ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; prior portal.student_announcements%ROWTYPE; starts timestamptz;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor();
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF NOT (
        me.role='management' AND audience_code IN ('program','batch') AND EXISTS (SELECT 1 FROM portal.programs p
          WHERE (p.institution_id,p.id)=(me.institution_id,scope_id))
        OR me.role='management' AND audience_code='department' AND EXISTS(
          SELECT 1 FROM portal.departments d WHERE (d.institution_id,d.id)=(me.institution_id,scope_id))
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
        OR audience_code='department' AND EXISTS (
          SELECT 1 FROM portal.program_departments d
          WHERE (d.institution_id,d.program_id,d.department_id)=(s.institution_id,s.program_id,scope_id))
        OR audience_code='mentees' AND EXISTS(SELECT 1 FROM portal.staff_mentee_scope x
          WHERE (x.institution_id,x.user_id,x.binding_id,x.student_user_id)=
            (me.institution_id,me.user_id,me.binding_id,s.user_id))
      ) ON CONFLICT DO NOTHING;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'communications','publish_targeted_notice',target,audience_code);
      RETURN 'ok';
    END $$"""
