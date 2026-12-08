"""Add tenant-scoped class sessions and published attendance records."""

from alembic import op

revision = "0005_student_academic_records"
down_revision = "0004_assignment_receipts"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.academic_settings (
        institution_id uuid PRIMARY KEY REFERENCES portal.institutions,
        timezone text NOT NULL DEFAULT 'UTC',
        minimum_attendance numeric(5,2) CHECK (minimum_attendance BETWEEN 0 AND 100)
    )""")
    op.execute("""CREATE TABLE portal.class_sessions (
        institution_id uuid NOT NULL,
        offering_id uuid NOT NULL,
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        reference text NOT NULL,
        title text NOT NULL,
        starts_at timestamptz NOT NULL,
        ends_at timestamptz NOT NULL CHECK (ends_at > starts_at),
        original_starts_at timestamptz,
        instructor_name text,
        classroom text,
        live_url text CHECK (live_url LIKE 'https://%'),
        status text NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled', 'rescheduled', 'cancelled')),
        published boolean NOT NULL DEFAULT false,
        attendance_published_at timestamptz,
        PRIMARY KEY (institution_id, offering_id, id),
        UNIQUE (institution_id, id),
        UNIQUE (institution_id, offering_id, reference),
        FOREIGN KEY (institution_id, offering_id) REFERENCES portal.course_offerings,
        CHECK (status <> 'rescheduled' OR original_starts_at IS NOT NULL),
        CHECK (attendance_published_at IS NULL OR (published AND status <> 'cancelled'))
    )""")
    op.execute("""CREATE TABLE portal.attendance_marks (
        institution_id uuid NOT NULL,
        offering_id uuid NOT NULL,
        session_id uuid NOT NULL,
        user_id uuid NOT NULL,
        status text NOT NULL CHECK (status IN ('present', 'absent', 'late', 'excused')),
        remarks text,
        credit numeric(5,4) CHECK (credit BETWEEN 0 AND 1),
        PRIMARY KEY (institution_id, offering_id, session_id, user_id),
        FOREIGN KEY (institution_id, offering_id, session_id) REFERENCES portal.class_sessions,
        FOREIGN KEY (institution_id, user_id, offering_id)
            REFERENCES portal.enrollments (institution_id, user_id, offering_id)
    )""")
    op.execute("""CREATE INDEX class_sessions_offering_time
        ON portal.class_sessions (institution_id, offering_id, starts_at) WHERE published""")
    op.execute("""CREATE INDEX attendance_marks_student
        ON portal.attendance_marks (institution_id, user_id, offering_id)""")

    tenant = "nullif(current_setting('portal.institution_id', true), '')::uuid"
    student = "nullif(current_setting('portal.user_id', true), '')::uuid"
    for table in ("academic_settings", "class_sessions", "attendance_marks"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT ON portal.{table} TO portal_app")
    op.execute(f"""CREATE POLICY student_read ON portal.academic_settings FOR SELECT TO portal_app
        USING (institution_id = {tenant})""")
    op.execute(f"""CREATE POLICY student_read ON portal.class_sessions FOR SELECT TO portal_app
        USING (institution_id = {tenant} AND published AND EXISTS (
            SELECT 1 FROM portal.course_offerings o
            WHERE (o.institution_id, o.id) = (class_sessions.institution_id, class_sessions.offering_id)
        ))""")
    op.execute(f"""CREATE POLICY student_read ON portal.attendance_marks FOR SELECT TO portal_app
        USING (institution_id = {tenant} AND user_id = {student} AND EXISTS (
            SELECT 1 FROM portal.class_sessions s
            WHERE (s.institution_id, s.offering_id, s.id) =
                  (attendance_marks.institution_id, attendance_marks.offering_id, attendance_marks.session_id)
              AND s.attendance_published_at IS NOT NULL
        ))""")


def downgrade():
    op.execute("DROP TABLE portal.attendance_marks")
    op.execute("DROP TABLE portal.class_sessions")
    op.execute("DROP TABLE portal.academic_settings")
