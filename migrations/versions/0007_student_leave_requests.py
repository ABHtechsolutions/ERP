"""Add student-owned leave requests and private optional PDF proof."""

from alembic import op

revision = "0007_student_leave_requests"
down_revision = "0006_assignment_attempts"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.leave_requests (
        institution_id uuid NOT NULL,
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        starts_on date NOT NULL,
        ends_on date NOT NULL CHECK (ends_on >= starts_on),
        reason text NOT NULL CHECK (char_length(btrim(reason)) BETWEEN 1 AND 1000),
        proof_filename text,
        proof_data bytea,
        submission_key uuid NOT NULL,
        submission_digest bytea NOT NULL CHECK (octet_length(submission_digest) = 32),
        status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
        submitted_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        reviewed_by uuid,
        reviewed_at timestamptz,
        review_note text,
        PRIMARY KEY (institution_id, id),
        FOREIGN KEY (institution_id, user_id) REFERENCES portal.students (institution_id, user_id),
        FOREIGN KEY (institution_id, reviewed_by) REFERENCES portal.memberships,
        UNIQUE (institution_id, user_id, submission_key),
        CHECK ((proof_filename IS NULL) = (proof_data IS NULL)),
        CHECK (proof_filename IS NULL OR char_length(proof_filename) BETWEEN 5 AND 180),
        CHECK (proof_data IS NULL OR octet_length(proof_data) BETWEEN 1 AND 5242880),
        CHECK (
            (status = 'pending' AND reviewed_by IS NULL AND reviewed_at IS NULL AND review_note IS NULL)
            OR (status IN ('approved', 'rejected') AND reviewed_by IS NOT NULL AND reviewed_at >= submitted_at
                AND reviewed_at IS NOT NULL)
        )
    )""")
    op.execute("""CREATE INDEX leave_requests_student_recent
        ON portal.leave_requests (institution_id, user_id, submitted_at DESC, id DESC)""")
    identity = """institution_id = nullif(current_setting('portal.institution_id', true), '')::uuid
              AND user_id = nullif(current_setting('portal.user_id', true), '')::uuid"""
    op.execute("ALTER TABLE portal.leave_requests ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY student_read ON portal.leave_requests FOR SELECT TO portal_app USING ({identity})")
    op.execute(f"""CREATE POLICY student_submit ON portal.leave_requests FOR INSERT TO portal_app
        WITH CHECK ({identity} AND status = 'pending')""")
    op.execute("""GRANT SELECT (id, institution_id, user_id, starts_on, ends_on, reason, proof_filename,
        submission_key, submission_digest, status, submitted_at, reviewed_at, review_note)
        ON portal.leave_requests TO portal_app""")
    op.execute("""GRANT INSERT (institution_id, user_id, starts_on, ends_on, reason, proof_filename,
        proof_data, submission_key, submission_digest) ON portal.leave_requests TO portal_app""")


def downgrade():
    op.execute("""DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM portal.leave_requests) THEN
            RAISE EXCEPTION 'Cannot downgrade while leave requests exist';
        END IF;
    END;
    $$""")
    op.execute("DROP TABLE portal.leave_requests")
