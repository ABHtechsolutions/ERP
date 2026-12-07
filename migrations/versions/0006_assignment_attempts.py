"""Allow a student to keep multiple submissions for an assignment."""

from alembic import op

revision = "0006_assignment_attempts"
down_revision = "0005_student_academic_records"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE portal.assignment_submissions
        ADD COLUMN attempt_number integer NOT NULL DEFAULT 1 CHECK (attempt_number > 0),
        DROP CONSTRAINT assignment_submissions_pkey,
        ADD PRIMARY KEY (institution_id, offering_id, assignment_id, user_id, attempt_number)""")
    op.execute("GRANT INSERT (attempt_number) ON portal.assignment_submissions TO portal_app")


def downgrade():
    # Restoring the original key must fail if it would require discarding submissions.
    op.execute("""DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM portal.assignment_submissions WHERE attempt_number > 1) THEN
            RAISE EXCEPTION 'Cannot downgrade while additional assignment submissions exist';
        END IF;
    END;
    $$""")
    op.execute("REVOKE INSERT (attempt_number) ON portal.assignment_submissions FROM portal_app")
    op.execute("""ALTER TABLE portal.assignment_submissions
        DROP CONSTRAINT assignment_submissions_pkey,
        DROP COLUMN attempt_number,
        ADD PRIMARY KEY (institution_id, offering_id, assignment_id, user_id)""")
