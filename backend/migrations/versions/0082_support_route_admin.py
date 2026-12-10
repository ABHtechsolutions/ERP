"""Configure active responders without duplicate ticket or permission records."""

from alembic import op

revision = "0082_support_route_admin"
down_revision = "0081_admissions_readiness"
branch_labels = None
depends_on = None

FUNCTIONS = ("support_route_responders()", "support_route_settings()", "set_support_route(text,uuid,boolean)")
TENANT = "nullif(current_setting('portal.institution_id',true),'')::uuid"
ACTOR = "nullif(current_setting('portal.user_id',true),'')::uuid"


def upgrade():
    op.execute("""CREATE FUNCTION portal.support_route_responders()
      RETURNS TABLE(id uuid,name text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT DISTINCT p.user_id,p.full_name FROM portal.staff_actor() me
      JOIN portal.staff_profiles p USING(institution_id)
      JOIN portal.staff_role_bindings b ON (b.institution_id,b.user_id)=(p.institution_id,p.user_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(p.institution_id,p.user_id)
      JOIN portal.users u ON u.id=p.user_id
      WHERE me.role='management' AND b.role='support' AND b.active AND p.active AND m.active AND u.active
      ORDER BY p.full_name,p.user_id
    $$""")
    op.execute("""CREATE FUNCTION portal.support_route_settings()
      RETURNS TABLE(category text,assignee_id uuid,name text,active boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT r.category,r.assignee_id,coalesce(p.full_name,'Legacy responder'),eligible.id IS NOT NULL
      FROM portal.staff_actor() me JOIN portal.support_category_routes r USING(institution_id)
      LEFT JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(r.institution_id,r.assignee_id)
      LEFT JOIN portal.support_route_responders() eligible ON eligible.id=r.assignee_id
      WHERE me.role='management' ORDER BY r.category,p.full_name,r.assignee_id
    $$""")
    op.execute("""CREATE FUNCTION portal.set_support_route(kind text,responder uuid,enabled boolean)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF kind NOT IN ('academic','fees','hostel','technical','certificate') THEN RETURN 'invalid'; END IF;
        PERFORM 1 FROM portal.institutions WHERE id=me.institution_id FOR UPDATE;
        IF enabled THEN
          IF NOT EXISTS(SELECT 1 FROM portal.support_route_responders() WHERE id=responder) THEN RETURN 'missing'; END IF;
          INSERT INTO portal.support_category_routes VALUES(me.institution_id,kind,responder) ON CONFLICT DO NOTHING;
        ELSE
          DELETE FROM portal.support_category_routes
            WHERE (institution_id,category,assignee_id)=(me.institution_id,kind,responder);
        END IF;
        IF FOUND THEN
          INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
          VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'support','category_route',responder,
            kind||CASE WHEN enabled THEN ' enabled' ELSE ' disabled' END);
        END IF;
        RETURN 'ok';
      END $$""")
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
            IF EXISTS(SELECT 1 FROM portal.support_category_routes r
              WHERE (r.institution_id,r.category)=(campus,kind)) THEN
              SELECT r.assignee_id INTO assignee FROM portal.support_category_routes r
              JOIN portal.memberships m ON (m.institution_id,m.user_id)=(r.institution_id,r.assignee_id)
              JOIN portal.users u ON u.id=r.assignee_id
              WHERE (r.institution_id,r.category)=(campus,kind) AND m.active AND u.active AND r.assignee_id<>student
                AND (EXISTS(SELECT 1 FROM portal.staff_role_bindings b
                     JOIN portal.staff_profiles p USING(institution_id,user_id)
                     WHERE (b.institution_id,b.user_id)=(r.institution_id,r.assignee_id)
                       AND b.role='support' AND b.active AND p.active)
                  OR EXISTS(SELECT 1 FROM portal.student_service_staff legacy
                     WHERE (legacy.institution_id,legacy.user_id,legacy.permission)=(r.institution_id,r.assignee_id,'support')))
              ORDER BY r.assignee_id LIMIT 1;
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
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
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
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
