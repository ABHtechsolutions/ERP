"""Record legacy Student service decisions without copying private request contents."""

from alembic import op

revision = "0087_legacy_decision_audit"
down_revision = "0086_admission_calendar_sync"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.legacy_decision_audit (
      institution_id uuid NOT NULL,id uuid NOT NULL DEFAULT gen_random_uuid(),
      actor_id uuid NOT NULL,service text NOT NULL CHECK(service IN ('student_documents','leave_requests')),
      record_id uuid NOT NULL,before_status text NOT NULL,after_status text NOT NULL,
      occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      PRIMARY KEY(institution_id,id),FOREIGN KEY(institution_id,actor_id) REFERENCES portal.memberships
    );
    ALTER TABLE portal.legacy_decision_audit ENABLE ROW LEVEL SECURITY;
    CREATE INDEX legacy_decision_recent ON portal.legacy_decision_audit(institution_id,occurred_at DESC,id);
    """)
    op.execute("""CREATE FUNCTION portal.record_legacy_service_decision() RETURNS trigger
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      BEGIN
        IF NEW.status IS DISTINCT FROM OLD.status AND NEW.reviewed_by IS NOT NULL THEN
          INSERT INTO portal.legacy_decision_audit(institution_id,actor_id,service,record_id,before_status,after_status)
          VALUES(NEW.institution_id,NEW.reviewed_by,TG_TABLE_NAME,NEW.id,OLD.status,NEW.status);
        END IF;
        RETURN NEW;
      END $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.record_legacy_service_decision() FROM PUBLIC")
    for table in ("student_documents", "leave_requests"):
        op.execute(f"CREATE TRIGGER audit_legacy_decision AFTER UPDATE OF status ON portal.{table} "
                   "FOR EACH ROW EXECUTE FUNCTION portal.record_legacy_service_decision()")
    op.execute("""CREATE FUNCTION portal.legacy_decision_report(page_offset integer)
      RETURNS TABLE(actor_id uuid,service text,record_id uuid,before_status text,after_status text,occurred_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT l.actor_id,l.service,l.record_id,l.before_status,l.after_status,l.occurred_at
      FROM portal.staff_actor() me JOIN portal.legacy_decision_audit l USING(institution_id)
      WHERE me.role='management' ORDER BY l.occurred_at DESC,l.id LIMIT 100 OFFSET greatest(page_offset,0)
    $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.legacy_decision_report(integer) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.legacy_decision_report(integer) TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.legacy_decision_audit)
      THEN RAISE EXCEPTION 'Preserve legacy decision audit history before downgrading'; END IF; END $$""")
    op.execute("DROP FUNCTION portal.legacy_decision_report(integer)")
    for table in ("student_documents", "leave_requests"):
        op.execute(f"DROP TRIGGER audit_legacy_decision ON portal.{table}")
    op.execute("DROP FUNCTION portal.record_legacy_service_decision()")
    op.execute("DROP TABLE portal.legacy_decision_audit")
