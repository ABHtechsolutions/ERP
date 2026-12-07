"""Allow a ticket assignee to transfer an active ticket within its authorized queue."""

from alembic import op

revision = "0022_support_assignment"
down_revision = "0021_account_setup"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE portal.support_events ADD COLUMN recipient_id uuid,
        ADD FOREIGN KEY (institution_id,recipient_id) REFERENCES portal.memberships (institution_id,user_id)""")
    op.execute("""CREATE FUNCTION portal.support_assignees(target uuid)
        RETURNS TABLE (user_id uuid, identifier text) LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT m.user_id, min(l.identifier)
        FROM portal.support_tickets t
        JOIN portal.memberships m ON m.institution_id = t.institution_id AND m.active
        JOIN portal.users u ON u.id = m.user_id AND u.active
        JOIN portal.student_logins l ON (l.institution_id,l.user_id) = (m.institution_id,m.user_id)
        WHERE t.institution_id = nullif(current_setting('portal.institution_id',true),'')::uuid
          AND t.id = target AND t.status = 'in_progress'
          AND t.assignee_id = nullif(current_setting('portal.user_id',true),'')::uuid
          AND m.user_id NOT IN (t.user_id,t.assignee_id)
          AND ((t.offering_id IS NULL AND portal.service_access(t.institution_id,'support') AND EXISTS (
                SELECT 1 FROM portal.student_service_staff s WHERE s.institution_id = t.institution_id
                   AND s.user_id = m.user_id AND s.permission = 'support'))
            OR (t.offering_id IS NOT NULL AND EXISTS (
                SELECT 1 FROM portal.assignment_reviewers r WHERE r.institution_id = t.institution_id
                   AND r.offering_id = t.offering_id AND r.user_id = t.assignee_id) AND EXISTS (
                SELECT 1 FROM portal.assignment_reviewers r WHERE r.institution_id = t.institution_id
                   AND r.offering_id = t.offering_id AND r.user_id = m.user_id)))
        GROUP BY m.user_id ORDER BY min(l.identifier), m.user_id
    $$""")
    op.execute("""CREATE FUNCTION portal.reassign_support_ticket(target uuid, operation uuid, recipient uuid, note text)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE
        campus uuid := nullif(current_setting('portal.institution_id',true),'')::uuid;
        actor uuid := nullif(current_setting('portal.user_id',true),'')::uuid;
        ticket portal.support_tickets%ROWTYPE;
        previous portal.support_events%ROWTYPE;
    BEGIN
        SELECT * INTO ticket FROM portal.support_tickets WHERE institution_id = campus AND id = target FOR UPDATE;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        SELECT * INTO previous FROM portal.support_events WHERE institution_id = campus AND ticket_id = target AND id = operation;
        IF FOUND AND previous.actor_id = actor AND previous.action = 'assigned'
            AND previous.recipient_id = recipient AND previous.detail = note THEN RETURN 'ok'; END IF;
        IF ticket.assignee_id IS DISTINCT FROM actor THEN RETURN 'missing'; END IF;
        IF FOUND OR ticket.status <> 'in_progress' THEN RETURN 'conflict'; END IF;
        IF length(btrim(note)) NOT BETWEEN 1 AND 4000 THEN RETURN 'invalid'; END IF;
        IF NOT EXISTS (SELECT 1 FROM portal.support_assignees(target) WHERE user_id = recipient)
            THEN RETURN 'invalid'; END IF;
        INSERT INTO portal.support_events(institution_id,ticket_id,id,actor_id,action,detail,recipient_id)
        VALUES (campus,target,operation,actor,'assigned',note,recipient);
        UPDATE portal.support_tickets SET assignee_id = recipient WHERE institution_id = campus AND id = target;
        RETURN 'ok';
    END $$""")
    for function in ("support_assignees(uuid)", "reassign_support_ticket(uuid, uuid, uuid, text)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


def downgrade():
    raise RuntimeError("Support reassignment history must be preserved.")
