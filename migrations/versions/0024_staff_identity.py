"""Add tenant memberships for staff authentication and active role selection."""

from alembic import op

revision = "0024_staff_identity"
down_revision = "0023_student_workflows"
branch_labels = None
depends_on = None

SELF = """institution_id = nullif(current_setting('portal.institution_id', true), '')::uuid
          AND user_id = nullif(current_setting('portal.user_id', true), '')::uuid"""


def upgrade():
    op.execute("""CREATE TABLE portal.staff_profiles (
        institution_id uuid NOT NULL,
        user_id uuid NOT NULL,
        full_name text NOT NULL CHECK (btrim(full_name) <> ''),
        active boolean NOT NULL DEFAULT true,
        PRIMARY KEY (institution_id, user_id),
        FOREIGN KEY (institution_id, user_id) REFERENCES portal.memberships
    )""")
    op.execute("""CREATE TABLE portal.staff_logins (
        institution_id uuid NOT NULL,
        user_id uuid NOT NULL,
        identifier text NOT NULL CHECK (identifier <> '' AND identifier = lower(btrim(identifier))),
        PRIMARY KEY (institution_id, identifier),
        FOREIGN KEY (institution_id, user_id) REFERENCES portal.staff_profiles
    )""")
    op.execute("""CREATE TABLE portal.staff_role_bindings (
        institution_id uuid NOT NULL,
        user_id uuid NOT NULL,
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        role text NOT NULL CHECK (role IN ('professor', 'assistant_professor', 'mentor', 'hod',
            'management', 'admissions', 'finance', 'exam_cell', 'academic_coordinator', 'hr',
            'support', 'hostel_transport', 'user_admin')),
        active boolean NOT NULL DEFAULT true,
        PRIMARY KEY (institution_id, user_id, id),
        UNIQUE (institution_id, user_id, role),
        FOREIGN KEY (institution_id, user_id) REFERENCES portal.staff_profiles
    )""")
    for table in ("staff_profiles", "staff_logins", "staff_role_bindings"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
    for table in ("staff_profiles", "staff_role_bindings"):
        op.execute(f"CREATE POLICY staff_self ON portal.{table} FOR SELECT TO portal_app USING ({SELF})")
        op.execute(f"GRANT SELECT ON portal.{table} TO portal_app")
    op.execute("""ALTER TABLE portal.sessions
        ADD COLUMN staff boolean NOT NULL DEFAULT false,
        ADD COLUMN staff_binding_id uuid,
        ADD COLUMN role_version bigint NOT NULL DEFAULT 0 CHECK (role_version >= 0),
        ADD CONSTRAINT session_role_requires_staff CHECK (staff OR staff_binding_id IS NULL),
        ADD FOREIGN KEY (institution_id, user_id, staff_binding_id)
            REFERENCES portal.staff_role_bindings (institution_id, user_id, id)""")
    op.execute("GRANT UPDATE (staff_binding_id, role_version) ON portal.sessions TO portal_app")
    op.execute("""CREATE FUNCTION portal.staff_credentials(campus text, login_identifier text, allow_demo boolean)
        RETURNS TABLE(institution_id uuid, user_id uuid, password_hash text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT i.id, u.id, u.password_hash
        FROM portal.staff_logins l
        JOIN portal.staff_profiles p USING (institution_id, user_id)
        JOIN portal.memberships m USING (institution_id, user_id)
        JOIN portal.institutions i ON i.id = l.institution_id
        JOIN portal.users u ON u.id = l.user_id
        WHERE i.slug = campus AND l.identifier = login_identifier AND i.active AND m.active
          AND u.active AND p.active AND (allow_demo OR NOT i.demo_only)
          AND EXISTS (SELECT 1 FROM portal.staff_role_bindings b
                      WHERE (b.institution_id, b.user_id) = (l.institution_id, l.user_id) AND b.active)
        $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.staff_credentials(text, text, boolean) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.staff_credentials(text, text, boolean) TO portal_app")


def downgrade():
    op.execute("DROP FUNCTION portal.staff_credentials(text, text, boolean)")
    op.execute("DELETE FROM portal.sessions WHERE staff")
    op.execute("""ALTER TABLE portal.sessions
        DROP COLUMN staff_binding_id, DROP COLUMN role_version, DROP COLUMN staff""")
    for table in ("staff_role_bindings", "staff_logins", "staff_profiles"):
        op.execute(f"DROP TABLE portal.{table}")
