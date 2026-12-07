"""Add private mentor follow-ups and bind Staff support access to assigned tickets."""

from alembic import op

revision = "0028_mentor_support"
down_revision = "0027_staff_teaching"
branch_labels = None
depends_on = None

FUNCTIONS = (
    "staff_mentees()", "staff_mentor_cases(uuid)", "save_staff_mentor_case(uuid,uuid,text,timestamptz)",
    "resolve_staff_mentor_case(uuid)", "staff_support_ticket(uuid,boolean)",
)

SCOPE = """portal.staff_actor() me JOIN portal.staff_mentee_scope x
    ON (x.institution_id,x.user_id,x.binding_id)=(me.institution_id,me.user_id,me.binding_id)"""


def upgrade():
    op.execute("""CREATE TABLE portal.staff_mentor_cases (
        institution_id uuid NOT NULL, id uuid NOT NULL,
        mentor_user_id uuid NOT NULL, binding_id uuid NOT NULL, student_user_id uuid NOT NULL,
        note text NOT NULL CHECK(length(btrim(note)) BETWEEN 1 AND 4000),
        follow_up_at timestamptz, created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        resolved_at timestamptz,
        PRIMARY KEY(institution_id,id),
        FOREIGN KEY(institution_id,mentor_user_id,binding_id)
          REFERENCES portal.staff_role_bindings(institution_id,user_id,id),
        FOREIGN KEY(institution_id,student_user_id) REFERENCES portal.students(institution_id,user_id)
    )""")
    op.execute("ALTER TABLE portal.staff_mentor_cases ENABLE ROW LEVEL SECURITY")
    op.execute(f"""CREATE FUNCTION portal.staff_mentees()
        RETURNS TABLE(student_id uuid,full_name text,attendance_percent numeric,open_follow_ups bigint)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT s.id,s.full_name,
          (SELECT round(100*avg(m.credit),2) FROM portal.attendance_marks m JOIN portal.class_sessions c
             ON (c.institution_id,c.offering_id,c.id)=(m.institution_id,m.offering_id,m.session_id)
           WHERE (m.institution_id,m.user_id)=(s.institution_id,s.user_id)
             AND c.attendance_published_at<=statement_timestamp()),
          (SELECT count(*) FROM portal.staff_mentor_cases cases
           WHERE (cases.institution_id,cases.mentor_user_id,cases.binding_id,cases.student_user_id)
                 =(me.institution_id,me.user_id,me.binding_id,s.user_id) AND cases.resolved_at IS NULL)
        FROM {SCOPE}
        JOIN portal.students s ON (s.institution_id,s.user_id)=(x.institution_id,x.student_user_id)
        WHERE me.role='mentor' ORDER BY s.full_name,s.id LIMIT 100
        $$""")
    op.execute(f"""CREATE FUNCTION portal.staff_mentor_cases(student uuid)
        RETURNS TABLE(id uuid,note text,follow_up_at timestamptz,created_at timestamptz,resolved_at timestamptz)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT c.id,c.note,c.follow_up_at,c.created_at,c.resolved_at FROM {SCOPE}
        JOIN portal.students s ON (s.institution_id,s.user_id)=(x.institution_id,x.student_user_id)
        JOIN portal.staff_mentor_cases c ON (c.institution_id,c.mentor_user_id,c.binding_id,c.student_user_id)
                  =(x.institution_id,x.user_id,x.binding_id,x.student_user_id)
        WHERE me.role='mentor' AND s.id=student ORDER BY c.created_at DESC,c.id DESC LIMIT 100
        $$""")
    op.execute(f"""CREATE FUNCTION portal.save_staff_mentor_case(target uuid, student uuid, notes text, follow_up timestamptz)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE scope record;
    BEGIN
        SELECT me.*,x.student_user_id INTO scope FROM {SCOPE}
        JOIN portal.students s ON (s.institution_id,s.user_id)=(x.institution_id,x.student_user_id)
        WHERE me.role='mentor' AND s.id=student;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        INSERT INTO portal.staff_mentor_cases(institution_id,id,mentor_user_id,binding_id,student_user_id,note,follow_up_at)
        VALUES(scope.institution_id,target,scope.user_id,scope.binding_id,scope.student_user_id,notes,follow_up)
        ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN
          IF EXISTS (SELECT 1 FROM portal.staff_mentor_cases c WHERE (c.institution_id,c.id,c.mentor_user_id,
                    c.binding_id,c.student_user_id,c.note)=(scope.institution_id,target,scope.user_id,
                    scope.binding_id,scope.student_user_id,notes) AND c.follow_up_at IS NOT DISTINCT FROM follow_up)
          THEN RETURN 'ok'; END IF;
          RETURN 'conflict';
        END IF;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(scope.institution_id,scope.user_id,scope.binding_id,scope.role,'mentoring','create',target,'open');
        RETURN 'ok';
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.resolve_staff_mentor_case(target uuid)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE scope record; completed timestamptz;
    BEGIN
        SELECT me.*,c.resolved_at INTO scope FROM {SCOPE}
        JOIN portal.staff_mentor_cases c ON (c.institution_id,c.mentor_user_id,c.binding_id,c.student_user_id)
               =(x.institution_id,x.user_id,x.binding_id,x.student_user_id)
        WHERE me.role='mentor' AND c.id=target FOR UPDATE OF c;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF scope.resolved_at IS NOT NULL THEN RETURN 'ok'; END IF;
        UPDATE portal.staff_mentor_cases SET resolved_at=statement_timestamp()
          WHERE institution_id=scope.institution_id AND id=target RETURNING resolved_at INTO completed;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,
                                               record_id,before_state,after_state)
        VALUES(scope.institution_id,scope.user_id,scope.binding_id,scope.role,'mentoring','resolve',
               target,'open','resolved');
        RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.staff_support_ticket(target uuid, lock_record boolean)
        RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    BEGIN
        IF lock_record THEN
          PERFORM 1 FROM portal.staff_actor() me JOIN portal.support_tickets t USING(institution_id)
          WHERE me.role='support' AND t.id=target AND t.assignee_id=me.user_id
            AND t.user_id<>me.user_id AND t.category<>'doubt' FOR UPDATE OF t;
        ELSE
          PERFORM 1 FROM portal.staff_actor() me JOIN portal.support_tickets t USING(institution_id)
          WHERE me.role='support' AND t.id=target AND t.assignee_id=me.user_id
            AND t.user_id<>me.user_id AND t.category<>'doubt';
        END IF;
        RETURN FOUND;
    END $$""")
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM portal.staff_mentor_cases)
      THEN RAISE EXCEPTION 'Preserve mentor case history before downgrading'; END IF;
    END $$""")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP TABLE portal.staff_mentor_cases")
