"""Add private student tickets and course-scoped doubts."""

from alembic import op

revision = "0016_student_support"
down_revision = "0015_learning_attendance"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.support_tickets (
        institution_id uuid NOT NULL, id uuid NOT NULL, user_id uuid NOT NULL, offering_id uuid,
        assignee_id uuid, category text NOT NULL CHECK (category IN ('academic','fees','hostel','technical','certificate','doubt')),
        subject text NOT NULL, body text NOT NULL, filename text, attachment bytea,
        status text NOT NULL DEFAULT 'in_progress' CHECK (status IN ('in_progress','resolved','closed')),
        feedback text, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY (institution_id,id),
        FOREIGN KEY (institution_id,user_id) REFERENCES portal.students (institution_id,user_id),
        FOREIGN KEY (institution_id,assignee_id) REFERENCES portal.memberships (institution_id,user_id),
        FOREIGN KEY (institution_id,user_id,offering_id) REFERENCES portal.enrollments (institution_id,user_id,offering_id),
        CHECK ((category = 'doubt') = (offering_id IS NOT NULL)),
        CHECK ((filename IS NULL) = (attachment IS NULL)),
        CHECK (attachment IS NULL OR octet_length(attachment) BETWEEN 1 AND 5242880),
        CHECK (length(btrim(subject)) BETWEEN 1 AND 180 AND length(btrim(body)) BETWEEN 1 AND 4000),
        CHECK (feedback IS NULL OR (status = 'closed' AND length(btrim(feedback)) BETWEEN 1 AND 1000))
    )""")
    op.execute("""CREATE TABLE portal.support_events (
        institution_id uuid NOT NULL, ticket_id uuid NOT NULL, id uuid NOT NULL, actor_id uuid NOT NULL,
        action text NOT NULL CHECK (action IN ('reply','resolved','closed','feedback','assigned')),
        detail text NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY (institution_id,ticket_id,id),
        FOREIGN KEY (institution_id,ticket_id) REFERENCES portal.support_tickets (institution_id,id),
        FOREIGN KEY (institution_id,actor_id) REFERENCES portal.memberships (institution_id,user_id)
    )""")
    tenant = "nullif(current_setting('portal.institution_id', true), '')::uuid"
    actor = "nullif(current_setting('portal.user_id', true), '')::uuid"
    for table in ("support_tickets", "support_events"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
    member = f"""institution_id = {tenant} AND (user_id = {actor} OR
        (assignee_id = {actor} AND (
            (offering_id IS NULL AND portal.service_access(institution_id,'support')) OR
            EXISTS (SELECT 1 FROM portal.assignment_reviewers ar
                    WHERE (ar.institution_id,ar.offering_id,ar.user_id) =
                          (support_tickets.institution_id,support_tickets.offering_id,{actor}))
        )))"""
    op.execute(f"CREATE POLICY ticket_member ON portal.support_tickets FOR SELECT TO portal_app USING ({member})")
    op.execute(f"""CREATE POLICY ticket_message_member ON portal.support_events FOR SELECT TO portal_app USING (
        institution_id = {tenant} AND EXISTS (SELECT 1 FROM portal.support_tickets t
          WHERE (t.institution_id,t.id) = (support_events.institution_id,support_events.ticket_id))
    )""")
    op.execute("GRANT SELECT ON portal.support_tickets, portal.support_events TO portal_app")
    op.execute(f"""CREATE FUNCTION portal.create_support_ticket(target uuid, course uuid, kind text,
        title text, description text, name text, document bytea) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE
        student uuid := {actor};
        campus uuid := {tenant};
        assignee uuid;
        existing portal.support_tickets%ROWTYPE;
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM portal.students WHERE institution_id = campus AND user_id = student)
          THEN RETURN 'missing'; END IF;
        IF kind = 'doubt' THEN
            IF NOT EXISTS (SELECT 1 FROM portal.enrollments e JOIN portal.course_offerings o
                ON (o.institution_id,o.id) = (e.institution_id,e.offering_id)
                WHERE e.institution_id = campus AND e.user_id = student AND e.offering_id = course AND o.published)
              THEN RETURN 'missing'; END IF;
            SELECT r.user_id INTO assignee FROM portal.assignment_reviewers r JOIN portal.memberships m USING (institution_id,user_id)
            WHERE r.institution_id = campus AND r.offering_id = course AND m.active AND r.user_id <> student ORDER BY r.user_id LIMIT 1;
        ELSE
            SELECT r.user_id INTO assignee FROM portal.student_service_staff r JOIN portal.memberships m USING (institution_id,user_id)
            WHERE r.institution_id = campus AND r.permission = 'support' AND m.active AND r.user_id <> student ORDER BY r.user_id LIMIT 1;
        END IF;
        IF assignee IS NULL THEN RETURN 'routing'; END IF;
        INSERT INTO portal.support_tickets (institution_id,id,user_id,offering_id,assignee_id,category,subject,body,filename,attachment)
        VALUES (campus,target,student,course,assignee,kind,title,description,name,document)
        ON CONFLICT DO NOTHING;
        IF FOUND THEN RETURN 'ok'; END IF;
        SELECT * INTO existing FROM portal.support_tickets WHERE institution_id = campus AND id = target AND user_id = student;
        IF FOUND AND existing.offering_id IS NOT DISTINCT FROM course AND existing.category = kind
            AND existing.subject = title AND existing.body = description AND existing.filename IS NOT DISTINCT FROM name
            AND existing.attachment IS NOT DISTINCT FROM document THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.update_support_ticket(target uuid, operation uuid, command text, message text)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE
        ticket portal.support_tickets%ROWTYPE;
        previous portal.support_events%ROWTYPE;
        author uuid := {actor};
    BEGIN
        SELECT * INTO ticket FROM portal.support_tickets
        WHERE institution_id = {tenant} AND id = target AND ({member}) FOR UPDATE;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        SELECT * INTO previous FROM portal.support_events WHERE institution_id = ticket.institution_id AND ticket_id = target AND id = operation;
        IF FOUND THEN
            IF previous.actor_id = author AND previous.action = command AND previous.detail = message THEN RETURN 'ok'; END IF;
            RETURN 'conflict';
        END IF;
        IF length(btrim(message)) NOT BETWEEN 1 AND 4000 THEN RETURN 'invalid'; END IF;
        IF command = 'reply' AND ticket.status = 'in_progress' THEN NULL;
        ELSIF command = 'resolved' AND ticket.assignee_id = author AND ticket.status = 'in_progress' THEN
            UPDATE portal.support_tickets SET status = 'resolved' WHERE institution_id = ticket.institution_id AND id = target;
        ELSIF command = 'closed' AND ticket.user_id = author AND ticket.status = 'resolved' THEN
            UPDATE portal.support_tickets SET status = 'closed' WHERE institution_id = ticket.institution_id AND id = target;
        ELSIF command = 'feedback' AND ticket.user_id = author AND ticket.status = 'closed'
          AND ticket.feedback IS NULL AND length(btrim(message)) <= 1000 THEN
            UPDATE portal.support_tickets SET feedback = message WHERE institution_id = ticket.institution_id AND id = target;
        ELSE RETURN 'conflict'; END IF;
        INSERT INTO portal.support_events(institution_id,ticket_id,id,actor_id,action,detail)
        VALUES (ticket.institution_id,target,operation,author,command,message);
        RETURN 'ok';
    END $$""")
    for function in ("create_support_ticket(uuid, uuid, text, text, text, text, bytea)",
                     "update_support_ticket(uuid, uuid, text, text)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


def downgrade():
    raise RuntimeError("Support conversations and attachments must be preserved.")
