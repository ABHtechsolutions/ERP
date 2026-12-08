"""Add mentor risk queues, published result history and guardian follow-up records."""

from alembic import op

revision = "0041_mentor_followups"
down_revision = "0040_mentor_overview"
branch_labels = None
depends_on = None

SCOPE = """portal.staff_actor() me JOIN portal.staff_mentee_scope x
  ON (x.institution_id,x.user_id,x.binding_id)=(me.institution_id,me.user_id,me.binding_id)
  JOIN portal.students s ON (s.institution_id,s.user_id)=(x.institution_id,x.student_user_id)"""


def upgrade():
    op.execute("""CREATE TABLE portal.mentor_guardian_followups (
      institution_id uuid NOT NULL, case_id uuid NOT NULL,
      channel text NOT NULL CHECK(channel IN ('phone','email','meeting')),
      authorization_reference text NOT NULL CHECK(length(btrim(authorization_reference)) BETWEEN 1 AND 180),
      PRIMARY KEY(institution_id,case_id),
      FOREIGN KEY(institution_id,case_id) REFERENCES portal.staff_mentor_cases(institution_id,id)
    )""")
    op.execute("ALTER TABLE portal.mentor_guardian_followups ENABLE ROW LEVEL SECURITY")
    op.execute(f"""CREATE FUNCTION portal.schedule_guardian_followup(
      target uuid, student uuid, notes text, follow_up timestamptz, contact_channel text, reference text
    ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE scope record;
    BEGIN
      SELECT me.* INTO scope FROM {SCOPE} WHERE me.role='mentor' AND s.id=student;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF follow_up IS NULL THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.staff_mentor_cases(institution_id,id,mentor_user_id,binding_id,student_user_id,note,follow_up_at)
      SELECT scope.institution_id,target,scope.user_id,scope.binding_id,s.user_id,notes,follow_up
      FROM portal.students s WHERE s.institution_id=scope.institution_id AND s.id=student
      ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN
        IF EXISTS (
          SELECT 1 FROM portal.staff_mentor_cases c JOIN portal.mentor_guardian_followups g
            ON (g.institution_id,g.case_id)=(c.institution_id,c.id)
          JOIN portal.students s ON (s.institution_id,s.user_id)=(c.institution_id,c.student_user_id)
          WHERE (c.institution_id,c.id,c.mentor_user_id,c.binding_id,s.id)=
            (scope.institution_id,target,scope.user_id,scope.binding_id,student)
            AND (c.note,c.follow_up_at,g.channel,g.authorization_reference)=(notes,follow_up,contact_channel,reference)
        ) THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      INSERT INTO portal.mentor_guardian_followups VALUES(scope.institution_id,target,contact_channel,reference);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(scope.institution_id,scope.user_id,scope.binding_id,scope.role,'mentoring','guardian_schedule',target,'open');
      RETURN 'ok';
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.mentees_at_risk()
      RETURNS TABLE(student_id uuid,full_name text,attendance_risk boolean,assignment_risk boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      WITH profiles AS MATERIALIZED (
        SELECT s.id,s.full_name,portal.mentee_academic_profile(s.id) profile
        FROM {SCOPE} WHERE me.role='mentor'
      )
      SELECT id,full_name,(profile->>'attendance_risk')::boolean,(profile->>'assignment_risk')::boolean
      FROM profiles
      WHERE (profile->>'attendance_risk')::boolean OR (profile->>'assignment_risk')::boolean
      ORDER BY full_name,id
    $$""")
    op.execute(f"""CREATE FUNCTION portal.mentee_student_overview(target uuid) RETURNS jsonb
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT portal.mentee_academic_profile(target) || jsonb_build_object(
        'published_results',coalesce(results.items,'[]'::jsonb),
        'guardian_followups',coalesce(guardian.items,'[]'::jsonb))
      FROM {SCOPE}
      CROSS JOIN LATERAL (
        SELECT jsonb_agg(to_jsonb(history) ORDER BY history.published_at DESC,history.version DESC) items
        FROM (
          SELECT t.label term,r.version,r.sgpa,r.cgpa,r.promotion_status,r.published_at
          FROM portal.term_results r JOIN portal.semesters t ON (t.institution_id,t.id)=(r.institution_id,r.semester_id)
          WHERE (r.institution_id,r.user_id)=(s.institution_id,s.user_id) AND r.published_at<=statement_timestamp()
          ORDER BY r.published_at DESC,r.version DESC,r.id LIMIT 100
        ) history
      ) results
      CROSS JOIN LATERAL (
        SELECT jsonb_agg(to_jsonb(followups) ORDER BY followups.follow_up_at,followups.id) items
        FROM (
          SELECT c.id,c.follow_up_at,c.resolved_at,g.channel
          FROM portal.staff_mentor_cases c JOIN portal.mentor_guardian_followups g
            ON (g.institution_id,g.case_id)=(c.institution_id,c.id)
          WHERE (c.institution_id,c.mentor_user_id,c.binding_id,c.student_user_id)=
            (me.institution_id,me.user_id,me.binding_id,s.user_id)
          ORDER BY c.follow_up_at,c.id LIMIT 100
        ) followups
      ) guardian
      WHERE me.role='mentor' AND s.id=target
    $$""")
    for function in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


FUNCTIONS = (
    "schedule_guardian_followup(uuid,uuid,text,timestamptz,text,text)",
    "mentees_at_risk()",
    "mentee_student_overview(uuid)",
)


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.mentor_guardian_followups)
      THEN RAISE EXCEPTION 'Preserve guardian follow-up records before downgrading'; END IF; END $$""")
    for function in FUNCTIONS:
        op.execute(f"DROP FUNCTION portal.{function}")
    op.execute("DROP TABLE portal.mentor_guardian_followups")
