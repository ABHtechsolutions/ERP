"""Add staff approvals, notifications and append-only workflow audit."""

from alembic import op

revision = "0026_staff_approvals"
down_revision = "0025_staff_dashboard"
branch_labels = None
depends_on = None

FUNCTIONS = (
    "staff_actor()", "request_staff_approval(uuid,text,uuid,text,text,timestamptz)",
    "decide_staff_approval(uuid,text,text)", "staff_approval_queue()",
    "staff_inbox()", "read_staff_notice(uuid)", "staff_audit_log()",
)


def upgrade():
    op.execute("""CREATE FUNCTION portal.staff_actor()
    RETURNS TABLE(institution_id uuid, user_id uuid, binding_id uuid, role text)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
      SELECT s.institution_id,s.user_id,b.id,b.role
      FROM portal.sessions s
      JOIN portal.staff_role_bindings b ON (b.institution_id,b.user_id,b.id)
         = (s.institution_id,s.user_id,s.staff_binding_id)
      JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(s.institution_id,s.user_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(s.institution_id,s.user_id)
      JOIN portal.institutions i ON i.id=s.institution_id
      JOIN portal.users u ON u.id=s.user_id
      WHERE s.id=nullif(current_setting('portal.staff_session',true),'')::uuid
        AND s.role_version=nullif(current_setting('portal.staff_version',true),'')::bigint
        AND s.institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid
        AND s.user_id=nullif(current_setting('portal.user_id',true),'')::uuid
        AND s.staff AND s.expires_at>statement_timestamp() AND s.revoked_at IS NULL
        AND b.active AND p.active AND m.active AND i.active AND u.active
    $$""")
    op.execute("""CREATE TABLE portal.staff_approvals (
      institution_id uuid NOT NULL, id uuid NOT NULL, kind text NOT NULL,
      offering_id uuid, result_id uuid, announcement_id uuid,
      requested_by uuid NOT NULL, requester_binding uuid NOT NULL,
      status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected','changes_requested')),
      payload_version bytea, publish_at timestamptz, requested_at timestamptz NOT NULL DEFAULT statement_timestamp(),
      decided_by uuid, decided_at timestamptz, reason text,
      PRIMARY KEY(institution_id,id),
      FOREIGN KEY(institution_id,requested_by,requester_binding)
        REFERENCES portal.staff_role_bindings(institution_id,user_id,id),
      FOREIGN KEY(institution_id,decided_by) REFERENCES portal.memberships,
      FOREIGN KEY(institution_id,offering_id) REFERENCES portal.course_offerings,
      FOREIGN KEY(institution_id,result_id) REFERENCES portal.term_results,
      FOREIGN KEY(institution_id,announcement_id) REFERENCES portal.student_announcements,
      CHECK ((kind='course_publication' AND offering_id IS NOT NULL AND num_nonnulls(result_id,announcement_id,publish_at)=0)
          OR (kind='result_publication' AND result_id IS NOT NULL AND num_nonnulls(offering_id,announcement_id,publish_at)=0)
          OR (kind='institution_notice' AND announcement_id IS NOT NULL AND num_nonnulls(offering_id,result_id)=0)),
      CHECK ((status='pending' AND num_nonnulls(decided_by,decided_at,reason)=0)
          OR (status<>'pending' AND num_nonnulls(decided_by,decided_at,reason)=3 AND decided_by<>requested_by))
    )""")
    for col in ("offering_id", "result_id", "announcement_id"):
        op.execute(f"""CREATE UNIQUE INDEX staff_approval_pending_{col}
          ON portal.staff_approvals(institution_id,{col}) WHERE status='pending' AND {col} IS NOT NULL""")
    op.execute("""CREATE TABLE portal.staff_notifications (
      institution_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(), user_id uuid NOT NULL,
      approval_id uuid NOT NULL, kind text NOT NULL CHECK(kind IN ('approval_requested','approval_decided')),
      created_at timestamptz NOT NULL DEFAULT statement_timestamp(), read_at timestamptz,
      PRIMARY KEY(institution_id,id), UNIQUE(institution_id,user_id,approval_id,kind),
      FOREIGN KEY(institution_id,user_id) REFERENCES portal.memberships,
      FOREIGN KEY(institution_id,approval_id) REFERENCES portal.staff_approvals
    )""")
    op.execute("""CREATE TABLE portal.staff_audit_events (
      institution_id uuid NOT NULL REFERENCES portal.institutions, id uuid NOT NULL DEFAULT gen_random_uuid(),
      actor_id uuid NOT NULL, binding_id uuid NOT NULL, role text NOT NULL,
      module text NOT NULL, action text NOT NULL, record_id uuid NOT NULL,
      before_state text, after_state text, occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      PRIMARY KEY(institution_id,id),
      FOREIGN KEY(institution_id,actor_id,binding_id) REFERENCES portal.staff_role_bindings(institution_id,user_id,id)
    )""")
    for table in ("staff_approvals", "staff_notifications", "staff_audit_events"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
    op.execute("""ALTER TABLE portal.notifications DROP CONSTRAINT notifications_check,
      ADD CONSTRAINT notifications_check CHECK (
        (kind='submission' AND record_id IS NULL AND num_nonnulls(assignment_id,leave_request_id)=1)
        OR (kind='leave_decision' AND record_id IS NULL AND assignment_id IS NULL AND leave_request_id IS NOT NULL)
        OR (kind IN ('assignment_published','assignment_feedback') AND assignment_id IS NOT NULL
             AND leave_request_id IS NULL AND record_id IS NULL)
        OR (kind IN ('attendance_published','support_response','document_decision','payment_outcome',
                     'result_published','announcement_published','course_published')
             AND record_id IS NOT NULL AND num_nonnulls(assignment_id,leave_request_id)=0))""")
    op.execute("""CREATE FUNCTION portal.staff_approval_source_version(campus uuid, workflow_kind text, target uuid)
      RETURNS bytea LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
      SELECT CASE workflow_kind
        WHEN 'course_publication' THEN (
          SELECT sha256(convert_to(jsonb_build_array(to_jsonb(o),to_jsonb(c))::text,'UTF8'))
          FROM portal.course_offerings o JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
          WHERE (o.institution_id,o.id)=(campus,target))
        WHEN 'result_publication' THEN (
          SELECT sha256(convert_to(jsonb_build_array(to_jsonb(r),(
            SELECT jsonb_agg(to_jsonb(l) ORDER BY l.offering_id) FROM portal.term_result_lines l
            WHERE (l.institution_id,l.result_id)=(r.institution_id,r.id)))::text,'UTF8'))
          FROM portal.term_results r WHERE (r.institution_id,r.id)=(campus,target))
        ELSE NULL END
      $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.staff_approval_source_version(uuid,text,uuid) FROM PUBLIC")
    add_workflow_functions()
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")

    op.execute("""CREATE FUNCTION portal.protect_managed_notice() RETURNS trigger
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    BEGIN
      IF EXISTS (SELECT 1 FROM portal.staff_approvals a
                 WHERE (a.institution_id,a.announcement_id)=(OLD.institution_id,OLD.id))
        AND NOT EXISTS (SELECT 1 FROM portal.staff_actor() me WHERE me.role='management'
                        AND me.institution_id=OLD.institution_id AND me.user_id<>OLD.author_id)
      THEN RAISE EXCEPTION 'This notice requires a Staff approval' USING ERRCODE='42501'; END IF;
      RETURN NEW;
    END $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.protect_managed_notice() FROM PUBLIC")
    op.execute("""CREATE TRIGGER protect_managed_notice BEFORE UPDATE ON portal.student_announcements
                FOR EACH ROW EXECUTE FUNCTION portal.protect_managed_notice()""")


def add_workflow_functions():
    op.execute("""CREATE FUNCTION portal.request_staff_approval(
      request_id uuid, workflow_kind text, target uuid, subject text, message text, schedule timestamptz)
    RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE actor record; item portal.staff_approvals%ROWTYPE; existing_notice portal.student_announcements%ROWTYPE;
    BEGIN
      SELECT * INTO actor FROM portal.staff_actor();
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended(actor.institution_id::text || request_id::text,0));
      SELECT * INTO item FROM portal.staff_approvals WHERE institution_id=actor.institution_id AND id=request_id;
      IF FOUND THEN
        IF item.requested_by<>actor.user_id OR item.requester_binding<>actor.binding_id
          OR item.kind<>workflow_kind OR (coalesce(item.offering_id,item.result_id)
              IS DISTINCT FROM target) OR (item.publish_at IS DISTINCT FROM schedule) THEN RETURN 'conflict'; END IF;
        IF workflow_kind='institution_notice' THEN
          SELECT * INTO existing_notice FROM portal.student_announcements
          WHERE institution_id=actor.institution_id AND id=item.announcement_id;
          IF existing_notice.title IS DISTINCT FROM subject OR existing_notice.body IS DISTINCT FROM message
            THEN RETURN 'conflict'; END IF;
        END IF;
        RETURN 'ok';
      END IF;
      CASE workflow_kind
      WHEN 'course_publication' THEN
        IF NOT EXISTS (
          SELECT 1 FROM portal.course_offerings o JOIN portal.courses c
            ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
          WHERE o.institution_id=actor.institution_id AND o.id=target AND NOT o.published
            AND ((actor.role='professor' AND EXISTS (SELECT 1 FROM portal.staff_offering_scope x
                  WHERE (x.institution_id,x.user_id,x.binding_id,x.offering_id)
                      =(actor.institution_id,actor.user_id,actor.binding_id,o.id)))
              OR (actor.role IN ('hod','academic_coordinator') AND EXISTS (SELECT 1 FROM portal.staff_department_scope x
                  WHERE (x.institution_id,x.user_id,x.binding_id,x.department_id)
                      =(actor.institution_id,actor.user_id,actor.binding_id,c.department_id))))
        ) THEN RETURN 'missing'; END IF;
      WHEN 'result_publication' THEN
        IF actor.role<>'exam_cell' OR NOT EXISTS (
          SELECT 1 FROM portal.term_results r WHERE r.institution_id=actor.institution_id AND r.id=target
           AND r.published_at IS NULL
           AND EXISTS (SELECT 1 FROM portal.term_result_lines l
                       WHERE (l.institution_id,l.result_id)=(r.institution_id,r.id))
           AND NOT EXISTS (
             SELECT 1 FROM portal.term_result_lines l JOIN portal.course_offerings o
               ON (o.institution_id,o.id)=(l.institution_id,l.offering_id)
             JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
             WHERE (l.institution_id,l.result_id)=(r.institution_id,r.id)
               AND (l.total_marks IS NULL OR l.grade IS NULL OR NOT EXISTS (
                    SELECT 1 FROM portal.staff_department_scope x
                    WHERE (x.institution_id,x.user_id,x.binding_id,x.department_id)
                         =(actor.institution_id,actor.user_id,actor.binding_id,c.department_id))))
        ) THEN RETURN 'missing'; END IF;
      WHEN 'institution_notice' THEN
        IF target IS NOT NULL OR subject IS NULL OR message IS NULL THEN RETURN 'invalid'; END IF;
        INSERT INTO portal.student_announcements(institution_id,id,author_id,title,body)
        VALUES(actor.institution_id,request_id,actor.user_id,subject,message)
        ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN RETURN 'conflict'; END IF;
      ELSE RETURN 'invalid';
      END CASE;
      INSERT INTO portal.staff_approvals(institution_id,id,kind,offering_id,result_id,announcement_id,
                                         requested_by,requester_binding,publish_at,payload_version)
      VALUES(actor.institution_id,request_id,workflow_kind,
        CASE WHEN workflow_kind='course_publication' THEN target END,
        CASE WHEN workflow_kind='result_publication' THEN target END,
        CASE WHEN workflow_kind='institution_notice' THEN request_id END,
        actor.user_id,actor.binding_id,schedule,
        portal.staff_approval_source_version(actor.institution_id,workflow_kind,target))
      ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN
        IF workflow_kind='institution_notice' THEN
          DELETE FROM portal.student_announcements WHERE institution_id=actor.institution_id AND id=request_id;
        END IF;
        RETURN 'conflict';
      END IF;
      INSERT INTO portal.staff_notifications(institution_id,user_id,approval_id,kind)
      SELECT DISTINCT b.institution_id,b.user_id,request_id,'approval_requested'
      FROM portal.staff_role_bindings b JOIN portal.staff_profiles p USING(institution_id,user_id)
      JOIN portal.memberships m USING(institution_id,user_id)
      JOIN portal.users u ON u.id=b.user_id
      WHERE b.institution_id=actor.institution_id AND b.user_id<>actor.user_id
        AND b.role='management' AND b.active AND p.active AND m.active AND u.active;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(actor.institution_id,actor.user_id,actor.binding_id,actor.role,'approvals','submit',request_id,'pending');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.decide_staff_approval(request_id uuid, decision text, decision_reason text)
    RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE actor record; item portal.staff_approvals%ROWTYPE; student uuid; visible_from timestamptz;
    BEGIN
      SELECT * INTO actor FROM portal.staff_actor() WHERE role='management';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF decision NOT IN ('approved','rejected','changes_requested') OR decision_reason IS NULL
        OR length(btrim(decision_reason)) NOT BETWEEN 1 AND 4000 THEN RETURN 'invalid'; END IF;
      SELECT * INTO item FROM portal.staff_approvals
        WHERE institution_id=actor.institution_id AND id=request_id AND requested_by<>actor.user_id FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF item.status<>'pending' THEN
        IF item.status=decision AND item.decided_by=actor.user_id AND item.reason=decision_reason THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      IF decision='approved' THEN
        IF item.kind='course_publication' THEN
          PERFORM 1 FROM portal.course_offerings o JOIN portal.courses c
            ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
          WHERE (o.institution_id,o.id)=(item.institution_id,item.offering_id) FOR UPDATE OF o,c;
        ELSIF item.kind='result_publication' THEN
          PERFORM 1 FROM portal.term_results r
            WHERE (r.institution_id,r.id)=(item.institution_id,item.result_id) FOR UPDATE;
          PERFORM 1 FROM portal.term_result_lines l
            WHERE (l.institution_id,l.result_id)=(item.institution_id,item.result_id) FOR UPDATE;
        END IF;
        IF item.payload_version IS DISTINCT FROM portal.staff_approval_source_version(
            item.institution_id,item.kind,coalesce(item.offering_id,item.result_id)) THEN RETURN 'conflict'; END IF;
        CASE item.kind
        WHEN 'course_publication' THEN
          UPDATE portal.course_offerings SET published=true
            WHERE institution_id=actor.institution_id AND id=item.offering_id AND NOT published;
          IF NOT FOUND THEN RETURN 'conflict'; END IF;
          INSERT INTO portal.notifications(institution_id,user_id,event_key,record_id,kind)
            SELECT e.institution_id,e.user_id,request_id,item.offering_id,'course_published'
            FROM portal.enrollments e WHERE (e.institution_id,e.offering_id)=(actor.institution_id,item.offering_id)
            ON CONFLICT DO NOTHING;
        WHEN 'result_publication' THEN
          UPDATE portal.term_results SET published_at=statement_timestamp()
            WHERE institution_id=actor.institution_id AND id=item.result_id AND published_at IS NULL
            RETURNING user_id INTO student;
          IF NOT FOUND THEN RETURN 'conflict'; END IF;
          INSERT INTO portal.notifications(institution_id,user_id,event_key,record_id,kind)
            VALUES(actor.institution_id,student,request_id,item.result_id,'result_published') ON CONFLICT DO NOTHING;
        WHEN 'institution_notice' THEN
          visible_from := greatest(statement_timestamp(),item.publish_at);
          UPDATE portal.student_announcements SET published_at=visible_from, decided_at=statement_timestamp(),
            decided_by=actor.user_id, decision_note=decision_reason
          WHERE institution_id=actor.institution_id AND id=item.announcement_id AND decided_at IS NULL;
          IF NOT FOUND THEN RETURN 'conflict'; END IF;
          INSERT INTO portal.notifications(institution_id,user_id,event_key,record_id,kind,created_at)
            SELECT s.institution_id,s.user_id,request_id,item.announcement_id,'announcement_published',visible_from
            FROM portal.students s WHERE s.institution_id=actor.institution_id ON CONFLICT DO NOTHING;
        END CASE;
      ELSIF item.kind='institution_notice' THEN
        UPDATE portal.student_announcements SET decided_at=statement_timestamp(),decided_by=actor.user_id,
          decision_note=decision_reason
          WHERE institution_id=actor.institution_id AND id=item.announcement_id AND decided_at IS NULL;
        IF NOT FOUND THEN RETURN 'conflict'; END IF;
      END IF;
      UPDATE portal.staff_approvals SET status=decision,decided_by=actor.user_id,
        decided_at=statement_timestamp(),reason=decision_reason
        WHERE institution_id=actor.institution_id AND id=request_id;
      INSERT INTO portal.staff_notifications(institution_id,user_id,approval_id,kind)
        VALUES(actor.institution_id,item.requested_by,request_id,'approval_decided');
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,
                                             record_id,before_state,after_state)
        VALUES(actor.institution_id,actor.user_id,actor.binding_id,actor.role,'approvals','decide',
               request_id,'pending',decision);
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.staff_approval_queue()
      RETURNS TABLE(id uuid,kind text,status text,target_id uuid,title text,body text,requested_at timestamptz,
        publish_at timestamptz,reason text,may_decide boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT a.id,a.kind,a.status,coalesce(a.offering_id,a.result_id,a.announcement_id),n.title,n.body,
          a.requested_at,a.publish_at,a.reason,(me.role='management' AND me.user_id<>a.requested_by AND a.status='pending')
        FROM portal.staff_actor() me JOIN portal.staff_approvals a USING(institution_id)
        LEFT JOIN portal.student_announcements n ON (n.institution_id,n.id)=(a.institution_id,a.announcement_id)
        WHERE me.role='management' OR (a.requested_by,a.requester_binding)=(me.user_id,me.binding_id)
        ORDER BY a.requested_at DESC,a.id DESC LIMIT 100
      $$""")
    op.execute("""CREATE FUNCTION portal.staff_inbox()
      RETURNS TABLE(id uuid,approval_id uuid,kind text,created_at timestamptz,read_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT n.id,n.approval_id,n.kind,n.created_at,n.read_at
        FROM portal.staff_actor() me JOIN portal.staff_notifications n USING(institution_id,user_id)
        JOIN portal.staff_approvals a ON (a.institution_id,a.id)=(n.institution_id,n.approval_id)
        WHERE (n.kind='approval_requested' AND me.role='management')
           OR (n.kind='approval_decided' AND a.requester_binding=me.binding_id)
        ORDER BY n.created_at DESC,n.id DESC LIMIT 100
      $$""")
    op.execute("""CREATE FUNCTION portal.read_staff_notice(target uuid) RETURNS boolean
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
        WITH updated AS (
          UPDATE portal.staff_notifications n SET read_at=coalesce(n.read_at,statement_timestamp())
          FROM portal.staff_actor() me, portal.staff_approvals a
          WHERE (n.institution_id,n.user_id,n.id)=(me.institution_id,me.user_id,target)
            AND (a.institution_id,a.id)=(n.institution_id,n.approval_id)
            AND ((n.kind='approval_requested' AND me.role='management')
               OR (n.kind='approval_decided' AND a.requester_binding=me.binding_id))
          RETURNING 1
        ) SELECT EXISTS(SELECT 1 FROM updated)
      $$""")
    op.execute("""CREATE FUNCTION portal.staff_audit_log()
      RETURNS TABLE(id uuid,actor_id uuid,role text,module text,action text,record_id uuid,
                    before_state text,after_state text,occurred_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT e.id,e.actor_id,e.role,e.module,e.action,e.record_id,e.before_state,e.after_state,e.occurred_at
        FROM portal.staff_actor() me JOIN portal.staff_audit_events e USING(institution_id)
        WHERE me.role='management'
        ORDER BY e.occurred_at DESC,e.id DESC LIMIT 100
      $$""")


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM portal.staff_approvals) OR EXISTS (SELECT 1 FROM portal.staff_audit_events)
      THEN RAISE EXCEPTION 'Preserve existing staff approvals and audit history before downgrading'; END IF;
    END $$""")
    op.execute("DROP TRIGGER protect_managed_notice ON portal.student_announcements")
    op.execute("DROP FUNCTION portal.protect_managed_notice()")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP FUNCTION portal.staff_approval_source_version(uuid,text,uuid)")
    for table in ("staff_notifications","staff_audit_events","staff_approvals"):
        op.execute(f"DROP TABLE portal.{table}")
    op.execute("""ALTER TABLE portal.notifications DROP CONSTRAINT notifications_check,
      ADD CONSTRAINT notifications_check CHECK (
        (kind='submission' AND record_id IS NULL AND num_nonnulls(assignment_id,leave_request_id)=1)
        OR (kind='leave_decision' AND record_id IS NULL AND assignment_id IS NULL AND leave_request_id IS NOT NULL)
        OR (kind IN ('assignment_published','assignment_feedback') AND assignment_id IS NOT NULL
             AND leave_request_id IS NULL AND record_id IS NULL)
        OR (kind IN ('attendance_published','support_response','document_decision','payment_outcome')
             AND record_id IS NOT NULL AND num_nonnulls(assignment_id,leave_request_id)=0))""")
