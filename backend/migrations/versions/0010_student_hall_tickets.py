"""Add private PDF hall tickets for student exam registrations."""

from alembic import op

revision = "0010_student_hall_tickets"
down_revision = "0009_student_exams_results"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.hall_tickets (
        institution_id uuid NOT NULL,
        offering_id uuid NOT NULL,
        exam_id uuid NOT NULL,
        user_id uuid NOT NULL,
        issued_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        revoked_at timestamptz CHECK (revoked_at >= issued_at),
        pdf bytea NOT NULL CHECK (
            octet_length(pdf) BETWEEN 8 AND 5242880
            AND substring(pdf FROM 1 FOR 5) = decode('255044462d', 'hex')
        ),
        PRIMARY KEY (institution_id, offering_id, exam_id, user_id),
        FOREIGN KEY (institution_id, offering_id, exam_id, user_id)
            REFERENCES portal.exam_registrations (institution_id, offering_id, exam_id, user_id)
    )""")
    op.execute("ALTER TABLE portal.hall_tickets ENABLE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON portal.hall_tickets TO portal_app")
    op.execute("""CREATE POLICY student_read ON portal.hall_tickets FOR SELECT TO portal_app USING (
        institution_id = nullif(current_setting('portal.institution_id', true), '')::uuid
        AND user_id = nullif(current_setting('portal.user_id', true), '')::uuid
        AND issued_at <= statement_timestamp() AND revoked_at IS NULL
        AND EXISTS (
            SELECT 1 FROM portal.exam_registrations r
            JOIN portal.exam_sessions e USING (institution_id, offering_id)
            WHERE (r.institution_id, r.offering_id, r.exam_id, r.user_id) =
                  (hall_tickets.institution_id, hall_tickets.offering_id, hall_tickets.exam_id, hall_tickets.user_id)
              AND e.id = r.exam_id AND r.eligibility = 'eligible'
              AND e.status <> 'cancelled' AND e.published_at <= statement_timestamp()
        )
    )""")


def downgrade():
    op.execute("""DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM portal.hall_tickets) THEN
            RAISE EXCEPTION 'Cannot downgrade while hall tickets exist';
        END IF;
    END;
    $$""")
    op.execute("DROP TABLE portal.hall_tickets")
