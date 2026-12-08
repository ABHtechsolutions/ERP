"""Add delegated student services and preserve existing student policies."""

from alembic import op

revision = "0013_student_services"
down_revision = "0012_student_quizzes"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.student_service_staff (
        institution_id uuid NOT NULL, user_id uuid NOT NULL,
        permission text NOT NULL CHECK (permission IN ('leave', 'exam', 'revaluation', 'attendance',
            'support', 'documents', 'announcements', 'management', 'finance')),
        PRIMARY KEY (institution_id, user_id, permission),
        FOREIGN KEY (institution_id, user_id) REFERENCES portal.memberships
    )""")
    op.execute("ALTER TABLE portal.student_service_staff ENABLE ROW LEVEL SECURITY")
    tenant = "nullif(current_setting('portal.institution_id', true), '')::uuid"
    actor = "nullif(current_setting('portal.user_id', true), '')::uuid"
    op.execute(f"""CREATE POLICY own_permissions ON portal.student_service_staff FOR SELECT TO portal_app
        USING (institution_id = {tenant} AND user_id = {actor})""")
    op.execute("GRANT SELECT ON portal.student_service_staff TO portal_app")
    op.execute(f"""CREATE FUNCTION portal.service_access(target uuid, capability text)
        RETURNS boolean LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog AS $$
        SELECT target = {tenant} AND EXISTS (
            SELECT 1 FROM portal.student_service_staff s
            WHERE s.institution_id = target AND s.user_id = {actor} AND s.permission = capability
        )
        $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.service_access(uuid, text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.service_access(uuid, text) TO portal_app")

    op.execute("""ALTER TABLE portal.notifications
        ADD COLUMN kind text NOT NULL DEFAULT 'submission' CHECK (kind IN ('submission', 'leave_decision'))""")
    op.execute(f"""CREATE FUNCTION portal.review_leave(target uuid, outcome text, note text)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE
        item portal.leave_requests%ROWTYPE;
    BEGIN
        SELECT * INTO item FROM portal.leave_requests
        WHERE institution_id = {tenant} AND id = target AND user_id <> {actor}
          AND portal.service_access(institution_id, 'leave')
        FOR UPDATE;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF item.status = outcome AND item.review_note = note THEN RETURN 'ok'; END IF;
        IF item.status <> 'pending' THEN RETURN 'closed'; END IF;
        IF outcome NOT IN ('approved', 'rejected') OR note IS NULL OR char_length(btrim(note)) NOT BETWEEN 1 AND 1000
            THEN RETURN 'invalid'; END IF;
        UPDATE portal.leave_requests SET status = outcome, review_note = note,
            reviewed_by = {actor}, reviewed_at = clock_timestamp()
        WHERE institution_id = item.institution_id AND id = item.id;
        INSERT INTO portal.notifications (institution_id, user_id, event_key, leave_request_id, kind)
        VALUES (item.institution_id, item.user_id, gen_random_uuid(), item.id, 'leave_decision');
        RETURN 'ok';
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.leave_review_queue()
        RETURNS TABLE(id uuid, student text, starts_on date, ends_on date, reason text, proof_filename text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT r.id, s.full_name, r.starts_on, r.ends_on, r.reason, r.proof_filename
        FROM portal.leave_requests r JOIN portal.students s USING (institution_id, user_id)
        WHERE r.institution_id = {tenant} AND portal.service_access(r.institution_id, 'leave')
          AND r.user_id <> {actor} AND r.status = 'pending'
        ORDER BY r.submitted_at, r.id LIMIT 100
        $$""")
    op.execute(f"""CREATE FUNCTION portal.leave_review_proof(target uuid)
        RETURNS bytea LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT proof_data FROM portal.leave_requests
        WHERE institution_id = {tenant} AND id = target AND user_id <> {actor}
          AND portal.service_access(institution_id, 'leave')
        $$""")

    op.execute("""ALTER TABLE portal.hall_tickets
        ADD COLUMN issued_by uuid,
        ADD FOREIGN KEY (institution_id, issued_by) REFERENCES portal.memberships (institution_id, user_id)""")
    op.execute(f"""CREATE FUNCTION portal.eligible_ticket_queue()
        RETURNS TABLE(exam_id uuid, user_id uuid, title text, starts_at timestamptz, roll_number text, student text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT e.id, r.user_id, e.title, e.starts_at, s.roll_number, s.full_name
        FROM portal.exam_sessions e JOIN portal.exam_registrations r
          ON (e.institution_id, e.offering_id, e.id) = (r.institution_id, r.offering_id, r.exam_id)
        JOIN portal.students s ON (r.institution_id, r.user_id) = (s.institution_id, s.user_id)
        WHERE e.institution_id = {tenant} AND portal.service_access(e.institution_id, 'exam')
          AND e.published_at <= statement_timestamp() AND e.status <> 'cancelled' AND r.eligibility = 'eligible'
          AND NOT EXISTS (SELECT 1 FROM portal.hall_tickets h WHERE (h.institution_id, h.offering_id, h.exam_id, h.user_id)
              = (r.institution_id, r.offering_id, r.exam_id, r.user_id))
        ORDER BY e.starts_at, e.id, s.roll_number LIMIT 100
        $$""")
    op.execute(f"""CREATE FUNCTION portal.issue_hall_ticket(target uuid, student_id uuid, document bytea)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE
        registration portal.exam_registrations%ROWTYPE;
        existing portal.hall_tickets%ROWTYPE;
    BEGIN
        SELECT r.* INTO registration FROM portal.exam_registrations r
        JOIN portal.exam_sessions e ON (e.institution_id, e.offering_id, e.id) = (r.institution_id, r.offering_id, r.exam_id)
        WHERE r.institution_id = {tenant} AND portal.service_access(r.institution_id, 'exam')
          AND r.exam_id = target AND r.user_id = student_id AND r.eligibility = 'eligible'
          AND e.status <> 'cancelled' AND e.published_at <= statement_timestamp()
        FOR UPDATE OF r, e;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        SELECT * INTO existing FROM portal.hall_tickets h
        WHERE (h.institution_id, h.offering_id, h.exam_id, h.user_id) =
          (registration.institution_id, registration.offering_id, registration.exam_id, registration.user_id);
        IF FOUND THEN
            IF existing.revoked_at IS NULL AND existing.pdf = document THEN RETURN 'ok'; END IF;
            RETURN 'closed';
        END IF;
        INSERT INTO portal.hall_tickets (institution_id, offering_id, exam_id, user_id, issued_by, pdf)
        VALUES (registration.institution_id, registration.offering_id, registration.exam_id, registration.user_id, {actor}, document);
        RETURN 'ok';
    END $$""")
    for name in ("review_leave(uuid, text, text)", "leave_review_queue()", "leave_review_proof(uuid)",
                 "eligible_ticket_queue()", "issue_hall_ticket(uuid, uuid, bytea)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{name} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{name} TO portal_app")


def downgrade():
    raise RuntimeError("Student service decisions and issued documents must be preserved.")
