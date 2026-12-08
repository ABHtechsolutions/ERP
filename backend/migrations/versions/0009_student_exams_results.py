"""Add published exams, student registrations and term result snapshots."""

from alembic import op

revision = "0009_student_exams_results"
down_revision = "0008_student_notifications"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE portal.course_offerings ADD CONSTRAINT course_offering_semester_ref
        UNIQUE (institution_id, id, semester_id)""")
    op.execute("""CREATE TABLE portal.exam_sessions (
        institution_id uuid NOT NULL,
        offering_id uuid NOT NULL,
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        reference text NOT NULL,
        title text NOT NULL,
        starts_at timestamptz NOT NULL,
        ends_at timestamptz NOT NULL CHECK (ends_at > starts_at),
        room text,
        status text NOT NULL CHECK (status IN ('scheduled', 'cancelled', 'rescheduled')),
        published_at timestamptz,
        PRIMARY KEY (institution_id, offering_id, id),
        UNIQUE (institution_id, id),
        UNIQUE (institution_id, offering_id, reference),
        FOREIGN KEY (institution_id, offering_id) REFERENCES portal.course_offerings
    )""")
    op.execute("""CREATE TABLE portal.exam_registrations (
        institution_id uuid NOT NULL,
        offering_id uuid NOT NULL,
        exam_id uuid NOT NULL,
        user_id uuid NOT NULL,
        eligibility text NOT NULL CHECK (eligibility IN ('pending', 'eligible', 'ineligible')),
        PRIMARY KEY (institution_id, offering_id, exam_id, user_id),
        FOREIGN KEY (institution_id, offering_id, exam_id) REFERENCES portal.exam_sessions,
        FOREIGN KEY (institution_id, user_id, offering_id)
            REFERENCES portal.enrollments (institution_id, user_id, offering_id)
    )""")
    op.execute("""CREATE INDEX exam_registrations_student
        ON portal.exam_registrations (institution_id, user_id, offering_id, exam_id)""")
    op.execute("""CREATE TABLE portal.term_results (
        institution_id uuid NOT NULL,
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        semester_id uuid NOT NULL,
        version integer NOT NULL CHECK (version > 0),
        gpa_scale numeric(5,2) NOT NULL CHECK (gpa_scale > 0),
        sgpa numeric(5,2) CHECK (sgpa BETWEEN 0 AND gpa_scale),
        cgpa numeric(5,2) CHECK (cgpa BETWEEN 0 AND gpa_scale),
        promotion_status text,
        published_at timestamptz,
        PRIMARY KEY (institution_id, id),
        UNIQUE (institution_id, id, user_id, semester_id),
        UNIQUE (institution_id, user_id, semester_id, version),
        FOREIGN KEY (institution_id, user_id) REFERENCES portal.students (institution_id, user_id),
        FOREIGN KEY (institution_id, semester_id) REFERENCES portal.semesters
    )""")
    op.execute("""CREATE TABLE portal.term_result_lines (
        institution_id uuid NOT NULL,
        result_id uuid NOT NULL,
        user_id uuid NOT NULL,
        semester_id uuid NOT NULL,
        offering_id uuid NOT NULL,
        course_code text NOT NULL,
        course_title text NOT NULL,
        internal_marks numeric(8,2) CHECK (internal_marks >= 0),
        external_marks numeric(8,2) CHECK (external_marks >= 0),
        total_marks numeric(8,2) CHECK (total_marks >= 0),
        grade text,
        PRIMARY KEY (institution_id, result_id, offering_id),
        FOREIGN KEY (institution_id, result_id, user_id, semester_id)
            REFERENCES portal.term_results (institution_id, id, user_id, semester_id),
        FOREIGN KEY (institution_id, user_id, offering_id)
            REFERENCES portal.enrollments (institution_id, user_id, offering_id),
        FOREIGN KEY (institution_id, offering_id, semester_id)
            REFERENCES portal.course_offerings (institution_id, id, semester_id)
    )""")
    tenant = "nullif(current_setting('portal.institution_id', true), '')::uuid"
    user = "nullif(current_setting('portal.user_id', true), '')::uuid"
    for table in ("exam_sessions", "exam_registrations", "term_results", "term_result_lines"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT ON portal.{table} TO portal_app")
    op.execute(f"""CREATE POLICY student_read ON portal.exam_registrations FOR SELECT TO portal_app
        USING (institution_id = {tenant} AND user_id = {user})""")
    op.execute(f"""CREATE POLICY student_read ON portal.exam_sessions FOR SELECT TO portal_app
        USING (institution_id = {tenant} AND published_at IS NOT NULL AND EXISTS (
            SELECT 1 FROM portal.exam_registrations r
            WHERE (r.institution_id, r.offering_id, r.exam_id) =
                  (exam_sessions.institution_id, exam_sessions.offering_id, exam_sessions.id)
        ))""")
    op.execute(f"""CREATE POLICY student_read ON portal.term_results FOR SELECT TO portal_app
        USING (institution_id = {tenant} AND user_id = {user} AND published_at IS NOT NULL)""")
    op.execute(f"""CREATE POLICY student_read ON portal.term_result_lines FOR SELECT TO portal_app
        USING (institution_id = {tenant} AND user_id = {user} AND EXISTS (
            SELECT 1 FROM portal.term_results r
            WHERE (r.institution_id, r.id) = (term_result_lines.institution_id, term_result_lines.result_id)
        ))""")


def downgrade():
    op.execute("""DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM portal.term_results) OR EXISTS (SELECT 1 FROM portal.exam_sessions) THEN
            RAISE EXCEPTION 'Cannot downgrade while exams or results exist';
        END IF;
    END;
    $$""")
    for table in ("term_result_lines", "term_results", "exam_registrations", "exam_sessions"):
        op.execute(f"DROP TABLE portal.{table}")
    op.execute("ALTER TABLE portal.course_offerings DROP CONSTRAINT course_offering_semester_ref")
