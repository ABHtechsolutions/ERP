"""Add explicitly allocated staff dashboard scopes."""

from alembic import op

revision = "0025_staff_dashboard"
down_revision = "0024_staff_identity"
branch_labels = None
depends_on = None

CONTEXT = """
    WHERE s.id = session_id AND s.institution_id = nullif(current_setting('portal.institution_id', true), '')::uuid
      AND s.user_id = nullif(current_setting('portal.user_id', true), '')::uuid
      AND s.staff AND s.role_version = session_version AND s.revoked_at IS NULL
      AND s.expires_at > statement_timestamp() AND b.active AND i.active AND m.active AND u.active AND p.active
"""


def upgrade():
    for table, target, parent, parent_id in (
        ("staff_offering_scope", "offering_id", "course_offerings", "id"),
        ("staff_mentee_scope", "student_user_id", "students", "user_id"),
        ("staff_department_scope", "department_id", "departments", "id"),
    ):
        op.execute(f"""CREATE TABLE portal.{table} (
            institution_id uuid NOT NULL, user_id uuid NOT NULL, binding_id uuid NOT NULL,
            {target} uuid NOT NULL,
            PRIMARY KEY (institution_id, user_id, binding_id, {target}),
            FOREIGN KEY (institution_id, user_id, binding_id)
                REFERENCES portal.staff_role_bindings (institution_id, user_id, id),
            FOREIGN KEY (institution_id, {target}) REFERENCES portal.{parent} (institution_id, {parent_id})
        )""")
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"""CREATE FUNCTION portal.staff_dashboard_metrics(session_id uuid, session_version bigint)
    RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    WITH selected AS (
        SELECT s.institution_id, s.user_id, b.id, b.role FROM portal.sessions s
        JOIN portal.staff_role_bindings b ON (b.institution_id, b.user_id, b.id)
          = (s.institution_id, s.user_id, s.staff_binding_id)
        JOIN portal.institutions i ON i.id = s.institution_id
        JOIN portal.memberships m ON (m.institution_id, m.user_id) = (s.institution_id, s.user_id)
        JOIN portal.users u ON u.id = s.user_id
        JOIN portal.staff_profiles p ON (p.institution_id, p.user_id) = (s.institution_id, s.user_id)
        {CONTEXT}
    ), offerings AS (
        SELECT o.id, o.institution_id FROM selected a
        JOIN portal.course_offerings o USING (institution_id)
        JOIN portal.courses c ON (c.institution_id, c.id) = (o.institution_id, o.course_id)
        WHERE (a.role IN ('professor', 'assistant_professor') AND EXISTS (
            SELECT 1 FROM portal.staff_offering_scope x
            WHERE (x.institution_id, x.user_id, x.binding_id, x.offering_id)
                = (a.institution_id, a.user_id, a.id, o.id)))
        OR (a.role IN ('hod', 'academic_coordinator', 'exam_cell') AND EXISTS (
            SELECT 1 FROM portal.staff_department_scope x
            WHERE (x.institution_id, x.user_id, x.binding_id, x.department_id)
                = (a.institution_id, a.user_id, a.id, c.department_id)))
    )
    SELECT CASE
      WHEN a.role IN ('professor', 'assistant_professor', 'hod', 'academic_coordinator') THEN jsonb_build_object(
        'Course offerings', (SELECT count(*) FROM offerings),
        'Enrolled students', (SELECT count(DISTINCT e.user_id) FROM portal.enrollments e
                             JOIN offerings o ON (o.institution_id, o.id) = (e.institution_id, e.offering_id)))
      WHEN a.role = 'mentor' THEN jsonb_build_object(
        'Assigned mentees', (SELECT count(*) FROM portal.staff_mentee_scope x
           WHERE (x.institution_id, x.user_id, x.binding_id) = (a.institution_id, a.user_id, a.id)))
      WHEN a.role = 'management' THEN jsonb_build_object(
        'Students', (SELECT count(*) FROM portal.students x WHERE x.institution_id = a.institution_id),
        'Published course offerings', (SELECT count(*) FROM portal.course_offerings x
                                       WHERE x.institution_id = a.institution_id AND x.published),
        'Active staff', (SELECT count(*) FROM portal.staff_profiles x
                         JOIN portal.memberships m USING (institution_id, user_id)
                         JOIN portal.users u ON u.id = x.user_id
                         WHERE x.institution_id = a.institution_id AND x.active AND m.active AND u.active))
      WHEN a.role = 'exam_cell' THEN jsonb_build_object(
        'Upcoming exams', (SELECT count(*) FROM portal.exam_sessions e
            JOIN offerings o ON (o.institution_id, o.id) = (e.institution_id, e.offering_id)
            WHERE e.starts_at >= statement_timestamp() AND e.status <> 'cancelled'))
      WHEN a.role = 'support' THEN jsonb_build_object(
        'My open tickets', (SELECT count(*) FROM portal.support_tickets x
            WHERE x.institution_id = a.institution_id AND x.assignee_id = a.user_id
              AND x.status = 'in_progress' AND x.category <> 'doubt'))
      ELSE '{{}}'::jsonb
    END FROM selected a
    $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.staff_dashboard_metrics(uuid, bigint) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.staff_dashboard_metrics(uuid, bigint) TO portal_app")


def downgrade():
    op.execute("DROP FUNCTION portal.staff_dashboard_metrics(uuid, bigint)")
    for table in ("staff_department_scope", "staff_mentee_scope", "staff_offering_scope"):
        op.execute(f"DROP TABLE portal.{table}")
