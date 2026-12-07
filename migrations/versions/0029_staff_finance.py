"""Bind existing offline payment verification and its audit to the active finance role."""

from alembic import op

revision = "0029_staff_finance"
down_revision = "0028_mentor_support"
branch_labels = None
depends_on = None

LEGACY = """
  EXISTS (SELECT 1 FROM portal.student_service_staff s WHERE s.institution_id=target
          AND s.user_id=nullif(current_setting('portal.user_id',true),'')::uuid AND s.permission=capability)
"""


def service_access(check):
    op.execute(f"""CREATE OR REPLACE FUNCTION portal.service_access(target uuid, capability text)
      RETURNS boolean LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
      SELECT target=nullif(current_setting('portal.institution_id',true),'')::uuid AND ({check})
      $$""")


def upgrade():
    service_access(f"""CASE WHEN nullif(current_setting('portal.staff_session',true),'') IS NULL THEN {LEGACY}
      ELSE capability IN ('finance','support') AND EXISTS (
        SELECT 1 FROM portal.staff_actor() me WHERE me.institution_id=target AND me.role=capability)
      END""")
    op.execute("""CREATE TRIGGER staff_domain_audit AFTER UPDATE OF status ON portal.fee_payments
      FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status)
      EXECUTE FUNCTION portal.audit_staff_domain('id','status','finance')""")
    op.execute("""CREATE FUNCTION portal.audit_staff_payment_download(target uuid) RETURNS void
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id)
      SELECT me.institution_id,me.user_id,me.binding_id,me.role,'finance','download',target
      FROM portal.staff_actor() me
      JOIN portal.fee_payments p ON (p.institution_id,p.id)=(me.institution_id,target)
      WHERE me.role='finance' AND p.mode='offline' AND p.user_id<>me.user_id AND p.proof IS NOT NULL
      $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.audit_staff_payment_download(uuid) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.audit_staff_payment_download(uuid) TO portal_app")


def downgrade():
    op.execute("DROP FUNCTION portal.audit_staff_payment_download(uuid)")
    op.execute("DROP TRIGGER staff_domain_audit ON portal.fee_payments")
    service_access(LEGACY)
