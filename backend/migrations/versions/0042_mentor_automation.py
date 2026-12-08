"""Verify guardian authorizations and persist background mentor alerts."""

from alembic import op

revision = "0042_mentor_automation"
down_revision = "0041_mentor_followups"
branch_labels = None
depends_on = None

SCHEDULE = "(uuid,uuid,text,timestamptz,text,text)"
ACTIVE_MENTORS = """
  JOIN portal.staff_role_bindings b ON (b.institution_id,b.user_id,b.id)=(x.institution_id,x.user_id,x.binding_id)
  JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(b.institution_id,b.user_id)
  JOIN portal.memberships m ON (m.institution_id,m.user_id)=(b.institution_id,b.user_id)
  JOIN portal.institutions i ON i.id=b.institution_id
  JOIN portal.users u ON u.id=b.user_id
"""
ACTIVE = "b.role='mentor' AND b.active AND p.active AND m.active AND i.active AND u.active"


def upgrade():
    op.execute("""CREATE TABLE portal.guardian_authorizations (
      institution_id uuid NOT NULL, student_user_id uuid NOT NULL, reference text NOT NULL,
      channel text NOT NULL CHECK(channel IN ('phone','email','meeting')),
      email text CHECK(email ~ '^[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+[.][A-Za-z]{2,63}$' AND length(email)<=254),
      expires_at timestamptz NOT NULL, revoked_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(institution_id,student_user_id,reference),
      FOREIGN KEY(institution_id,student_user_id) REFERENCES portal.students(institution_id,user_id),
      CHECK(length(btrim(reference)) BETWEEN 1 AND 180),
      CHECK((channel='email')=(email IS NOT NULL))
    )""")
    op.execute("""CREATE TABLE portal.mentor_risk_notices (
      institution_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(),
      user_id uuid NOT NULL, binding_id uuid NOT NULL, student_user_id uuid NOT NULL,
      kind text NOT NULL CHECK(kind IN ('attendance','assignments')),
      created_at timestamptz NOT NULL DEFAULT statement_timestamp(), cleared_at timestamptz, read_at timestamptz,
      PRIMARY KEY(institution_id,id),
      FOREIGN KEY(institution_id,user_id,binding_id) REFERENCES portal.staff_role_bindings(institution_id,user_id,id),
      FOREIGN KEY(institution_id,student_user_id) REFERENCES portal.students(institution_id,user_id)
    )""")
    op.execute("""CREATE UNIQUE INDEX mentor_one_open_risk ON portal.mentor_risk_notices
      (institution_id,user_id,binding_id,student_user_id,kind) WHERE cleared_at IS NULL""")
    op.execute("""ALTER TABLE portal.mentor_guardian_followups
      ADD COLUMN authorization_verified boolean NOT NULL DEFAULT false,
      ADD COLUMN delivered_at timestamptz, ADD COLUMN retry_after timestamptz""")
    for table in ("guardian_authorizations", "mentor_risk_notices"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")

    op.execute("""CREATE FUNCTION portal.manage_guardian_authorization(
      student uuid, ref text, method text, destination text, expiry timestamptz, revoke boolean
    ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE actor record;
    BEGIN
      SELECT me.*,s.user_id AS student_user_id INTO actor FROM portal.staff_actor() me
      JOIN portal.students s USING(institution_id) WHERE me.role='management' AND s.id=student;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF revoke THEN
        UPDATE portal.guardian_authorizations SET revoked_at=statement_timestamp()
        WHERE (institution_id,student_user_id,reference)=(actor.institution_id,actor.student_user_id,ref)
          AND revoked_at IS NULL;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
      ELSE
        IF expiry IS NULL OR expiry<=statement_timestamp() THEN RETURN 'invalid'; END IF;
        INSERT INTO portal.guardian_authorizations(institution_id,student_user_id,reference,channel,email,expires_at)
        VALUES(actor.institution_id,actor.student_user_id,ref,method,destination,expiry)
        ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN RETURN 'conflict'; END IF;
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(actor.institution_id,actor.user_id,actor.binding_id,actor.role,'mentoring',
               'guardian_authorization',student,CASE WHEN revoke THEN 'revoked' ELSE 'registered' END);
      RETURN 'ok';
    END $$""")
    op.execute(f"ALTER FUNCTION portal.schedule_guardian_followup{SCHEDULE} RENAME TO record_guardian_followup")
    op.execute(f"REVOKE EXECUTE ON FUNCTION portal.record_guardian_followup{SCHEDULE} FROM portal_app")
    op.execute("""CREATE FUNCTION portal.schedule_guardian_followup(
      target uuid, student uuid, notes text, follow_up timestamptz, contact_channel text, reference text
    ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE campus uuid; outcome text;
    BEGIN
      SELECT x.institution_id INTO campus FROM portal.staff_actor() me JOIN portal.staff_mentee_scope x
        ON (x.institution_id,x.user_id,x.binding_id)=(me.institution_id,me.user_id,me.binding_id)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(x.institution_id,x.student_user_id)
      JOIN portal.guardian_authorizations a ON (a.institution_id,a.student_user_id)=(s.institution_id,s.user_id)
      WHERE me.role='mentor' AND s.id=student AND a.reference=schedule_guardian_followup.reference
        AND a.channel=contact_channel AND a.revoked_at IS NULL
        AND a.expires_at>greatest(statement_timestamp(),follow_up)
      FOR SHARE OF a;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      outcome := portal.record_guardian_followup(target,student,notes,follow_up,contact_channel,reference);
      IF outcome='ok' THEN
        UPDATE portal.mentor_guardian_followups SET authorization_verified=true
        WHERE (institution_id,case_id)=(campus,target);
      END IF;
      RETURN outcome;
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.refresh_mentor_risk_notices() RETURNS void
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    BEGIN
      PERFORM pg_advisory_xact_lock(410042);
      WITH signals AS MATERIALIZED (
        SELECT x.institution_id,x.user_id,x.binding_id,x.student_user_id,signal.kind
        FROM portal.staff_mentee_scope x {ACTIVE_MENTORS}
        LEFT JOIN portal.academic_settings cfg ON cfg.institution_id=x.institution_id
        LEFT JOIN portal.mentor_risk_settings risk ON risk.institution_id=x.institution_id
        CROSS JOIN LATERAL (
          SELECT 'attendance' AS kind WHERE cfg.minimum_attendance > (
            SELECT round(100*avg(a.credit),2) FROM portal.attendance_marks a
            JOIN portal.class_sessions c ON (c.institution_id,c.offering_id,c.id)=(a.institution_id,a.offering_id,a.session_id)
            WHERE (a.institution_id,a.user_id)=(x.institution_id,x.student_user_id)
              AND c.attendance_published_at<=statement_timestamp()
          )
          UNION ALL
          SELECT 'assignments' WHERE risk.overdue_assignment_threshold <= (
            SELECT count(*) FROM portal.enrollments e
            JOIN portal.course_offerings o ON (o.institution_id,o.id)=(e.institution_id,e.offering_id)
            JOIN portal.assignments a ON (a.institution_id,a.offering_id)=(o.institution_id,o.id)
            WHERE (e.institution_id,e.user_id)=(x.institution_id,x.student_user_id)
              AND o.published AND a.published AND a.due_at<statement_timestamp()
              AND NOT EXISTS (SELECT 1 FROM portal.assignment_submissions s
                WHERE (s.institution_id,s.assignment_id,s.user_id)=(a.institution_id,a.id,e.user_id))
          )
        ) signal WHERE {ACTIVE}
      ), cleared AS (
        UPDATE portal.mentor_risk_notices n SET cleared_at=statement_timestamp()
        WHERE n.cleared_at IS NULL AND NOT EXISTS (SELECT 1 FROM signals s
          WHERE (s.institution_id,s.user_id,s.binding_id,s.student_user_id,s.kind)=
                (n.institution_id,n.user_id,n.binding_id,n.student_user_id,n.kind))
      )
      INSERT INTO portal.mentor_risk_notices(institution_id,user_id,binding_id,student_user_id,kind)
      SELECT * FROM signals ON CONFLICT DO NOTHING;
    END $$""")
    op.execute("""CREATE FUNCTION portal.mentor_risk_inbox()
      RETURNS TABLE(id uuid,kind text,created_at timestamptz,read_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT n.id,'mentor_risk',n.created_at,n.read_at FROM portal.staff_actor() me
      JOIN portal.mentor_risk_notices n USING(institution_id,user_id,binding_id)
      JOIN portal.staff_mentee_scope x USING(institution_id,user_id,binding_id,student_user_id)
      WHERE me.role='mentor' AND n.cleared_at IS NULL
      ORDER BY n.created_at DESC,n.id DESC LIMIT 100
    $$""")
    op.execute("""CREATE FUNCTION portal.read_mentor_risk_notice(target uuid) RETURNS boolean
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      WITH updated AS (
        UPDATE portal.mentor_risk_notices n SET read_at=coalesce(n.read_at,statement_timestamp())
        FROM portal.staff_actor() me JOIN portal.staff_mentee_scope x USING(institution_id,user_id,binding_id)
        WHERE me.role='mentor' AND n.id=target AND n.cleared_at IS NULL AND
          (n.institution_id,n.user_id,n.binding_id,n.student_user_id)=
          (x.institution_id,x.user_id,x.binding_id,x.student_user_id)
        RETURNING 1
      ) SELECT EXISTS(SELECT 1 FROM updated)
    $$""")
    op.execute(f"""CREATE FUNCTION portal.next_guardian_message()
      RETURNS TABLE(campus uuid,case_id uuid,destination text)
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT g.institution_id,g.case_id,a.email
      FROM portal.staff_mentee_scope x {ACTIVE_MENTORS}
      JOIN portal.staff_mentor_cases c ON (c.institution_id,c.mentor_user_id,c.binding_id,c.student_user_id)=
        (x.institution_id,x.user_id,x.binding_id,x.student_user_id)
      JOIN portal.mentor_guardian_followups g ON (g.institution_id,g.case_id)=(c.institution_id,c.id)
      JOIN portal.guardian_authorizations a ON (a.institution_id,a.student_user_id,a.reference)=
        (c.institution_id,c.student_user_id,g.authorization_reference)
      WHERE {ACTIVE} AND g.authorization_verified AND g.channel='email' AND a.channel='email'
        AND g.delivered_at IS NULL AND coalesce(g.retry_after,'-infinity')<=statement_timestamp()
        AND c.resolved_at IS NULL AND c.follow_up_at<=statement_timestamp()
        AND a.revoked_at IS NULL AND a.expires_at>statement_timestamp()
      ORDER BY c.follow_up_at,g.case_id LIMIT 1 FOR UPDATE OF g,c,a SKIP LOCKED
    $$""")
    op.execute("""CREATE FUNCTION portal.finish_guardian_message(campus uuid,target uuid,delivered boolean) RETURNS void
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      UPDATE portal.mentor_guardian_followups
      SET delivered_at=CASE WHEN delivered THEN statement_timestamp() END,
          retry_after=CASE WHEN NOT delivered THEN statement_timestamp()+interval '15 minutes' END
      WHERE (institution_id,case_id)=(campus,target) AND delivered_at IS NULL
    $$""")
    for function in (*APP_FUNCTIONS, *WORKER_FUNCTIONS):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
    for function in APP_FUNCTIONS:
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


APP_FUNCTIONS = (
    "manage_guardian_authorization(uuid,text,text,text,timestamptz,boolean)",
    "schedule_guardian_followup" + SCHEDULE, "mentor_risk_inbox()", "read_mentor_risk_notice(uuid)",
)
WORKER_FUNCTIONS = ("refresh_mentor_risk_notices()", "next_guardian_message()", "finish_guardian_message(uuid,uuid,boolean)")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.guardian_authorizations)
      OR EXISTS(SELECT 1 FROM portal.mentor_risk_notices)
      THEN RAISE EXCEPTION 'Preserve mentor automation records before downgrading'; END IF; END $$""")
    for function in (*APP_FUNCTIONS, *WORKER_FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{function}")
    op.execute(f"ALTER FUNCTION portal.record_guardian_followup{SCHEDULE} RENAME TO schedule_guardian_followup")
    op.execute(f"GRANT EXECUTE ON FUNCTION portal.schedule_guardian_followup{SCHEDULE} TO portal_app")
    op.execute("ALTER TABLE portal.mentor_guardian_followups DROP COLUMN authorization_verified, DROP COLUMN delivered_at, DROP COLUMN retry_after")
    op.execute("DROP TABLE portal.mentor_risk_notices, portal.guardian_authorizations")
