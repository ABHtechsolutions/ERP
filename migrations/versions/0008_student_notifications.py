"""Add student-owned in-portal notification receipts."""

from alembic import op

revision = "0008_student_notifications"
down_revision = "0007_student_leave_requests"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.notifications (
        institution_id uuid NOT NULL,
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        event_key uuid NOT NULL,
        assignment_id uuid,
        leave_request_id uuid,
        created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        read_at timestamptz,
        PRIMARY KEY (institution_id, id),
        FOREIGN KEY (institution_id, user_id) REFERENCES portal.students (institution_id, user_id),
        FOREIGN KEY (institution_id, assignment_id) REFERENCES portal.assignments (institution_id, id),
        FOREIGN KEY (institution_id, leave_request_id) REFERENCES portal.leave_requests (institution_id, id),
        UNIQUE (institution_id, user_id, event_key),
        CHECK ((assignment_id IS NULL) <> (leave_request_id IS NULL)),
        CHECK (read_at IS NULL OR read_at >= created_at)
    )""")
    op.execute("""CREATE INDEX notifications_student_recent
        ON portal.notifications (institution_id, user_id, created_at DESC, id DESC)""")
    op.execute("""CREATE INDEX notifications_unread
        ON portal.notifications (institution_id, user_id) WHERE read_at IS NULL""")
    identity = """institution_id = nullif(current_setting('portal.institution_id', true), '')::uuid
              AND user_id = nullif(current_setting('portal.user_id', true), '')::uuid"""
    op.execute("ALTER TABLE portal.notifications ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY student_read ON portal.notifications FOR SELECT TO portal_app USING ({identity})")
    op.execute(f"""CREATE POLICY student_mark_read ON portal.notifications FOR UPDATE TO portal_app
        USING ({identity}) WITH CHECK ({identity})""")
    op.execute(f"""CREATE POLICY student_record_own_event ON portal.notifications FOR INSERT TO portal_app
        WITH CHECK ({identity} AND (
            EXISTS (SELECT 1 FROM portal.assignment_submissions s
                    WHERE s.institution_id = notifications.institution_id
                      AND s.assignment_id = notifications.assignment_id
                      AND s.user_id = notifications.user_id AND s.receipt_id = notifications.event_key)
            OR EXISTS (SELECT 1 FROM portal.leave_requests r
                       WHERE r.institution_id = notifications.institution_id
                         AND r.id = notifications.leave_request_id
                         AND r.user_id = notifications.user_id AND r.id = notifications.event_key)
        ))""")
    op.execute("GRANT SELECT ON portal.notifications TO portal_app")
    op.execute("GRANT UPDATE (read_at) ON portal.notifications TO portal_app")
    op.execute("""GRANT INSERT (institution_id, user_id, event_key, assignment_id, leave_request_id)
        ON portal.notifications TO portal_app""")


def downgrade():
    op.execute("""DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM portal.notifications) THEN
            RAISE EXCEPTION 'Cannot downgrade while student notifications exist';
        END IF;
    END;
    $$""")
    op.execute("DROP TABLE portal.notifications")
