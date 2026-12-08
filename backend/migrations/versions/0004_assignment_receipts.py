"""Add stable receipt references and configurable assignment marks."""

from alembic import op

revision = "0004_assignment_receipts"
down_revision = "0003_student_assignments"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE portal.assignments
        ADD COLUMN maximum_marks integer CHECK (maximum_marks > 0)""")
    op.execute("""ALTER TABLE portal.assignment_submissions
        ADD COLUMN receipt_id uuid NOT NULL DEFAULT gen_random_uuid(),
        ADD CONSTRAINT assignment_receipts_unique UNIQUE (institution_id, receipt_id)""")


def downgrade():
    op.execute("""ALTER TABLE portal.assignment_submissions
        DROP CONSTRAINT assignment_receipts_unique, DROP COLUMN receipt_id""")
    op.execute("ALTER TABLE portal.assignments DROP COLUMN maximum_marks")
