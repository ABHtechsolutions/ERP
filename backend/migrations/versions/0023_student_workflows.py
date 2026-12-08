"""Add faculty publication, attendance drafts, support routing and workflow notifications."""

from alembic import op

revision = "0023_student_workflows"
down_revision = "0022_support_assignment"
branch_labels = None
depends_on = None

TENANT = "nullif(current_setting('portal.institution_id', true), '')::uuid"
ACTOR = "nullif(current_setting('portal.user_id', true), '')::uuid"


def upgrade():
    op.execute(f"""CREATE FUNCTION portal.authored_assignments()
        RETURNS TABLE(id uuid, offering_id uuid, title text, instructions text, due_at timestamptz,
                      maximum_marks integer, file_types text[], published boolean)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT a.id,a.offering_id,a.title,a.instructions,a.due_at,a.maximum_marks,a.file_types,a.published
        FROM portal.assignments a JOIN portal.assessment_courses() c ON c.id=a.offering_id
        WHERE a.institution_id={TENANT} ORDER BY a.published,a.due_at DESC,a.id LIMIT 100
        $$""")
    op.execute(f"""CREATE FUNCTION portal.save_authored_assignment(target uuid, course uuid, name text,
        directions text, due timestamptz, marks integer, accepted text[]) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE campus uuid := {TENANT};
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM portal.assessment_courses() WHERE id=course) THEN RETURN 'missing'; END IF;
        INSERT INTO portal.assignments AS a (institution_id,offering_id,id,code,title,instructions,due_at,maximum_marks,file_types)
        VALUES (campus,course,target,target::text,name,directions,due,marks,accepted)
        ON CONFLICT (institution_id,id) DO UPDATE SET title=EXCLUDED.title,instructions=EXCLUDED.instructions,
            due_at=EXCLUDED.due_at,maximum_marks=EXCLUDED.maximum_marks,file_types=EXCLUDED.file_types
        WHERE NOT a.published AND a.offering_id=course AND NOT EXISTS (
            SELECT 1 FROM portal.assignment_submissions s WHERE s.institution_id=campus AND s.assignment_id=target);
        IF FOUND THEN RETURN 'ok'; END IF;
        IF EXISTS (SELECT 1 FROM portal.assignments a JOIN portal.assessment_courses() c ON c.id=a.offering_id
                   WHERE a.institution_id=campus AND a.id=target AND a.offering_id=course)
          THEN RETURN 'closed'; END IF;
        RETURN 'missing';
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.publish_authored_assignment(target uuid) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE item portal.assignments%ROWTYPE;
    BEGIN
        SELECT a.* INTO item FROM portal.assignments a JOIN portal.assessment_courses() c ON c.id=a.offering_id
        WHERE a.institution_id={TENANT} AND a.id=target FOR UPDATE OF a;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF item.published THEN RETURN 'ok'; END IF;
        IF item.due_at <= statement_timestamp() THEN RETURN 'invalid'; END IF;
        UPDATE portal.assignments SET published=true WHERE institution_id=item.institution_id AND id=target;
        RETURN 'ok';
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.attendance_draft_queue(target uuid DEFAULT NULL)
        RETURNS TABLE(id uuid, course text, title text, starts_at timestamptz, roster jsonb)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT c.id, a.title,c.title,c.starts_at,
            CASE WHEN target IS NOT NULL THEN coalesce((
                SELECT jsonb_agg(jsonb_build_object('student_id',s.user_id,'name',s.full_name,
                           'status',m.status,'credit',m.credit,'remarks',m.remarks) ORDER BY s.full_name,s.user_id)
                FROM portal.enrollments e JOIN portal.students s USING(institution_id,user_id)
                LEFT JOIN portal.attendance_marks m ON (m.institution_id,m.offering_id,m.session_id,m.user_id)
                    = (e.institution_id,e.offering_id,c.id,e.user_id)
                WHERE (e.institution_id,e.offering_id)=(c.institution_id,c.offering_id)
            ),'[]') END
        FROM portal.class_sessions c JOIN portal.assessment_courses() a ON a.id=c.offering_id
        WHERE c.institution_id={TENANT} AND c.published AND c.status<>'cancelled'
          AND c.attendance_published_at IS NULL AND (target IS NULL OR c.id=target)
          AND c.starts_at <= statement_timestamp()
        ORDER BY c.starts_at DESC,c.id LIMIT 100
        $$""")
    op.execute(f"""CREATE FUNCTION portal.mutate_attendance_draft(target uuid, student uuid, mark text,
              units numeric, notes text, publish boolean) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE item portal.class_sessions%ROWTYPE;
    BEGIN
        SELECT c.* INTO item FROM portal.class_sessions c JOIN portal.assessment_courses() a ON a.id=c.offering_id
        WHERE c.institution_id={TENANT} AND c.id=target AND c.published AND c.status<>'cancelled'
          AND c.starts_at<=statement_timestamp() FOR UPDATE OF c;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF item.attendance_published_at IS NOT NULL THEN
            IF publish THEN RETURN 'ok'; END IF;
            RETURN 'closed';
        END IF;
        IF publish THEN
            IF NOT EXISTS (SELECT 1 FROM portal.attendance_marks m WHERE m.institution_id=item.institution_id AND m.session_id=target)
              OR EXISTS (SELECT 1 FROM portal.enrollments e WHERE (e.institution_id,e.offering_id)=(item.institution_id,item.offering_id)
                AND NOT EXISTS (SELECT 1 FROM portal.attendance_marks m WHERE (m.institution_id,m.offering_id,m.session_id,m.user_id)
                    =(e.institution_id,e.offering_id,target,e.user_id))) THEN RETURN 'invalid'; END IF;
            UPDATE portal.class_sessions SET attendance_published_at=statement_timestamp(), attendance_published_by={ACTOR}
            WHERE institution_id=item.institution_id AND id=target;
            RETURN 'ok';
        END IF;
        INSERT INTO portal.attendance_marks (institution_id,offering_id,session_id,user_id,status,credit,remarks)
        SELECT e.institution_id,e.offering_id,target,e.user_id,mark,units,notes FROM portal.enrollments e
        WHERE (e.institution_id,e.offering_id,e.user_id)=(item.institution_id,item.offering_id,student) AND e.user_id<>{ACTOR}
        ON CONFLICT (institution_id,offering_id,session_id,user_id) DO UPDATE
          SET status=EXCLUDED.status,credit=EXCLUDED.credit,remarks=EXCLUDED.remarks;
        IF FOUND THEN RETURN 'ok'; END IF;
        RETURN 'missing';
    END $$""")
    op.execute("""ALTER TABLE portal.class_sessions ADD COLUMN attendance_published_by uuid,
        ADD FOREIGN KEY (institution_id,attendance_published_by) REFERENCES portal.memberships""")
    for signature in (
        "authored_assignments()", "save_authored_assignment(uuid,uuid,text,text,timestamptz,integer,text[])",
        "publish_authored_assignment(uuid)", "attendance_draft_queue(uuid)",
        "mutate_attendance_draft(uuid,uuid,text,numeric,text,boolean)",
    ):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")
    add_support_routes()
    add_notifications()


def downgrade():
    raise RuntimeError("Published workflows and their histories must be preserved.")


def add_support_routes():
    op.execute("""CREATE TABLE portal.support_category_routes (
        institution_id uuid NOT NULL, category text NOT NULL
            CHECK (category IN ('academic','fees','hostel','technical','certificate')),
        assignee_id uuid NOT NULL,
        PRIMARY KEY (institution_id,category,assignee_id),
        FOREIGN KEY (institution_id,assignee_id) REFERENCES portal.memberships (institution_id,user_id)
    )""")
    op.execute("ALTER TABLE portal.support_category_routes ENABLE ROW LEVEL SECURITY")
    op.execute(f"""CREATE OR REPLACE FUNCTION portal.create_support_ticket(target uuid, course uuid, kind text,
        title text, description text, name text, document bytea) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE
        student uuid := {ACTOR};
        campus uuid := {TENANT};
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
            LEFT JOIN portal.support_category_routes route ON
                (route.institution_id,route.assignee_id,route.category)=(r.institution_id,r.user_id,kind)
            WHERE r.institution_id = campus AND r.permission = 'support' AND m.active AND r.user_id <> student
              AND (route.assignee_id IS NOT NULL OR NOT EXISTS (
                  SELECT 1 FROM portal.support_category_routes configured
                  WHERE (configured.institution_id,configured.category)=(campus,kind)))
            ORDER BY r.user_id LIMIT 1;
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


def add_notifications():
    op.execute("""ALTER TABLE portal.notifications DROP CONSTRAINT notifications_check,
        DROP CONSTRAINT notifications_kind_check, ADD COLUMN record_id uuid,
        ADD CHECK (
          (kind = 'submission' AND record_id IS NULL AND num_nonnulls(assignment_id,leave_request_id)=1)
          OR (kind = 'leave_decision' AND record_id IS NULL AND assignment_id IS NULL AND leave_request_id IS NOT NULL)
          OR (kind IN ('assignment_published','assignment_feedback') AND assignment_id IS NOT NULL
              AND leave_request_id IS NULL AND record_id IS NULL)
          OR (kind IN ('attendance_published','support_response','document_decision','payment_outcome')
              AND record_id IS NOT NULL AND assignment_id IS NULL AND leave_request_id IS NULL))""")
    op.execute("""CREATE FUNCTION portal.notify_workflow() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    BEGIN
        CASE TG_TABLE_NAME
        WHEN 'assignments' THEN
            IF NEW.published AND NOT OLD.published THEN
                INSERT INTO portal.notifications (institution_id,user_id,event_key,assignment_id,kind)
                SELECT e.institution_id,e.user_id,md5('assignment-published:' || NEW.id)::uuid,NEW.id,'assignment_published'
                FROM portal.enrollments e WHERE (e.institution_id,e.offering_id)=(NEW.institution_id,NEW.offering_id)
                ON CONFLICT DO NOTHING;
            END IF;
        WHEN 'assignment_reviews' THEN
            IF NEW.state IN ('Graded','Resubmit') THEN
                INSERT INTO portal.notifications (institution_id,user_id,event_key,assignment_id,kind)
                SELECT s.institution_id,s.user_id,md5('assignment-feedback:' || NEW.id)::uuid,s.assignment_id,'assignment_feedback'
                FROM portal.assignment_submissions s WHERE (s.institution_id,s.receipt_id)=(NEW.institution_id,NEW.receipt_id)
                ON CONFLICT DO NOTHING;
            END IF;
        WHEN 'class_sessions' THEN
            IF OLD.attendance_published_at IS NULL AND NEW.attendance_published_at IS NOT NULL THEN
                INSERT INTO portal.notifications (institution_id,user_id,event_key,record_id,kind)
                SELECT m.institution_id,m.user_id,md5('attendance-published:' || NEW.id)::uuid,NEW.id,'attendance_published'
                FROM portal.attendance_marks m
                WHERE (m.institution_id,m.offering_id,m.session_id)=(NEW.institution_id,NEW.offering_id,NEW.id)
                ON CONFLICT DO NOTHING;
            END IF;
        WHEN 'support_events' THEN
            IF NEW.action IN ('reply','resolved') THEN
                INSERT INTO portal.notifications (institution_id,user_id,event_key,record_id,kind)
                SELECT t.institution_id,t.user_id,md5('support-event:' || NEW.ticket_id || ':' || NEW.id)::uuid,t.id,'support_response'
                FROM portal.support_tickets t WHERE (t.institution_id,t.id)=(NEW.institution_id,NEW.ticket_id)
                  AND t.user_id <> NEW.actor_id
                ON CONFLICT DO NOTHING;
            END IF;
        WHEN 'student_documents' THEN
            IF NEW.status IS DISTINCT FROM OLD.status THEN
                INSERT INTO portal.notifications (institution_id,user_id,event_key,record_id,kind)
                VALUES (NEW.institution_id,NEW.user_id,md5('document-decision:' || NEW.id)::uuid,NEW.id,'document_decision')
                ON CONFLICT DO NOTHING;
            END IF;
        WHEN 'fee_payments' THEN
            IF NEW.status IS DISTINCT FROM OLD.status THEN
                INSERT INTO portal.notifications (institution_id,user_id,event_key,record_id,kind)
                VALUES (NEW.institution_id,NEW.user_id,md5('payment-outcome:' || NEW.id || ':' || NEW.status)::uuid,
                        NEW.id,'payment_outcome') ON CONFLICT DO NOTHING;
            END IF;
        END CASE;
        RETURN NEW;
    END $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.notify_workflow() FROM PUBLIC")
    for table, event in (
        ("assignments", "UPDATE OF published"), ("assignment_reviews", "INSERT"),
        ("class_sessions", "UPDATE OF attendance_published_at"), ("support_events", "INSERT"),
        ("student_documents", "UPDATE OF status"), ("fee_payments", "UPDATE OF status"),
    ):
        op.execute(f"CREATE TRIGGER workflow_notification AFTER {event} ON portal.{table} "
                   "FOR EACH ROW EXECUTE FUNCTION portal.notify_workflow()")
