"""Add published course assignments and private student submissions."""

from alembic import op

revision = "0003_student_assignments"
down_revision = "0002_student_learning"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.assignments (
        institution_id uuid NOT NULL,
        offering_id uuid NOT NULL,
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        code text NOT NULL,
        title text NOT NULL,
        instructions text NOT NULL,
        due_at timestamptz NOT NULL,
        published boolean NOT NULL DEFAULT false,
        PRIMARY KEY (institution_id, offering_id, id),
        UNIQUE (institution_id, id),
        UNIQUE (institution_id, offering_id, code),
        FOREIGN KEY (institution_id, offering_id) REFERENCES portal.course_offerings
    )""")
    op.execute("""CREATE TABLE portal.assignment_submissions (
        institution_id uuid NOT NULL,
        offering_id uuid NOT NULL,
        assignment_id uuid NOT NULL,
        user_id uuid NOT NULL,
        filename text NOT NULL CHECK (char_length(filename) BETWEEN 5 AND 180),
        file_data bytea NOT NULL CHECK (octet_length(file_data) BETWEEN 1 AND 5242880),
        submitted_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        PRIMARY KEY (institution_id, offering_id, assignment_id, user_id),
        FOREIGN KEY (institution_id, offering_id, assignment_id) REFERENCES portal.assignments,
        FOREIGN KEY (institution_id, user_id, offering_id)
            REFERENCES portal.enrollments (institution_id, user_id, offering_id)
    )""")
    tenant = "nullif(current_setting('portal.institution_id', true), '')::uuid"
    student = "nullif(current_setting('portal.user_id', true), '')::uuid"
    assignment_reference = """
        (a.institution_id, a.offering_id, a.id) =
        (assignment_submissions.institution_id, assignment_submissions.offering_id,
         assignment_submissions.assignment_id)
    """
    own_submission = f"institution_id = {tenant} AND user_id = {student}"
    op.execute("ALTER TABLE portal.assignments ENABLE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY student_read ON portal.assignments FOR SELECT TO portal_app
        USING (institution_id = {tenant} AND published AND EXISTS (
            SELECT 1 FROM portal.course_offerings o
            WHERE (o.institution_id, o.id) = (assignments.institution_id, assignments.offering_id)
        ))""")
    op.execute("ALTER TABLE portal.assignment_submissions ENABLE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY student_read ON portal.assignment_submissions FOR SELECT TO portal_app
        USING ({own_submission} AND EXISTS (
            SELECT 1 FROM portal.assignments a WHERE {assignment_reference}
        ))""")
    op.execute(f"""CREATE POLICY student_submit ON portal.assignment_submissions FOR INSERT TO portal_app
        WITH CHECK ({own_submission} AND EXISTS (
            SELECT 1 FROM portal.assignments a
            WHERE {assignment_reference} AND a.due_at >= statement_timestamp()
        ))""")
    op.execute("GRANT SELECT ON portal.assignments, portal.assignment_submissions TO portal_app")
    op.execute("""GRANT INSERT (institution_id, offering_id, assignment_id, user_id, filename, file_data)
        ON portal.assignment_submissions TO portal_app""")


def downgrade():
    op.execute("DROP TABLE portal.assignment_submissions")
    op.execute("DROP TABLE portal.assignments")
