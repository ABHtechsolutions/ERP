"""Assign and track institution-scoped Staff tasks."""

from alembic import op

revision = "0072_staff_tasks"
down_revision = "0071_staff_directory_filters"
branch_labels = None
depends_on = None

FUNCTIONS = ("staff_task_assignees()", "staff_tasks()",
             "assign_staff_task(uuid,uuid,text,text,date)", "complete_staff_task(uuid)")


def upgrade():
    op.execute("""CREATE TABLE portal.staff_tasks (
      institution_id uuid NOT NULL, id uuid NOT NULL, assignee_id uuid NOT NULL,
      assigned_by uuid NOT NULL, title text NOT NULL, details text NOT NULL, due_on date,
      created_at timestamptz NOT NULL DEFAULT clock_timestamp(), completed_at timestamptz,
      PRIMARY KEY(institution_id,id),
      FOREIGN KEY(institution_id,assignee_id) REFERENCES portal.staff_profiles,
      FOREIGN KEY(institution_id,assigned_by) REFERENCES portal.staff_profiles
    );
    ALTER TABLE portal.staff_tasks ENABLE ROW LEVEL SECURITY;
    CREATE INDEX staff_tasks_assignee ON portal.staff_tasks(institution_id,assignee_id,created_at DESC);
    """)
    op.execute("""CREATE FUNCTION portal.staff_task_assignees()
      RETURNS TABLE(id uuid,name text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT p.user_id,p.full_name FROM portal.staff_actor() me JOIN portal.staff_profiles p USING(institution_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(p.institution_id,p.user_id)
      JOIN portal.users u ON u.id=p.user_id
      WHERE me.role='management' AND p.active AND m.active AND u.active AND EXISTS (
        SELECT 1 FROM portal.staff_role_bindings b
        WHERE (b.institution_id,b.user_id)=(p.institution_id,p.user_id) AND b.active)
      ORDER BY p.full_name,p.user_id
    $$""")
    op.execute("""CREATE FUNCTION portal.staff_tasks()
      RETURNS TABLE(id uuid,title text,details text,assignee text,due_on date,completed_at timestamptz,can_complete boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT t.id,t.title,t.details,p.full_name,t.due_on,t.completed_at,t.assignee_id=me.user_id
      FROM portal.staff_actor() me JOIN portal.staff_tasks t USING(institution_id)
      JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(t.institution_id,t.assignee_id)
      WHERE me.role='management' OR t.assignee_id=me.user_id
      ORDER BY (t.completed_at IS NOT NULL),t.due_on NULLS LAST,t.created_at DESC,t.id LIMIT 100
    $$""")
    op.execute("""CREATE FUNCTION portal.assign_staff_task(target uuid,recipient uuid,subject text,body text,deadline date)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record; prior portal.staff_tasks%ROWTYPE;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        INSERT INTO portal.staff_tasks(institution_id,id,assignee_id,assigned_by,title,details,due_on)
        SELECT me.institution_id,target,recipient,me.user_id,subject,body,deadline
        WHERE EXISTS(SELECT 1 FROM portal.staff_task_assignees() WHERE id=recipient)
        ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN
          SELECT * INTO prior FROM portal.staff_tasks WHERE (institution_id,id)=(me.institution_id,target);
          IF NOT FOUND THEN RETURN 'missing'; END IF;
          IF (prior.assignee_id,prior.assigned_by,prior.title,prior.details,prior.due_on)
             IS NOT DISTINCT FROM (recipient,me.user_id,subject,body,deadline) THEN RETURN 'ok'; END IF;
          RETURN 'conflict';
        END IF;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'staff_tasks','assign',target,'assigned');
        RETURN 'ok';
      END $$""")
    op.execute("""CREATE FUNCTION portal.complete_staff_task(target uuid)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor();
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        UPDATE portal.staff_tasks SET completed_at=clock_timestamp()
          WHERE (institution_id,id,assignee_id)=(me.institution_id,target,me.user_id) AND completed_at IS NULL;
        IF NOT FOUND THEN
          IF EXISTS(SELECT 1 FROM portal.staff_tasks WHERE (institution_id,id,assignee_id)=
                     (me.institution_id,target,me.user_id)) THEN RETURN 'ok'; END IF;
          RETURN 'missing';
        END IF;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'staff_tasks','complete',target,'completed');
        RETURN 'ok';
      END $$""")
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM portal.staff_tasks) THEN RAISE EXCEPTION 'Preserve Staff tasks before downgrading'; END IF;
    END $$""")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP TABLE portal.staff_tasks")
