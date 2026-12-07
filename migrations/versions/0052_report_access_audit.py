"""Audit sensitive Staff report exports and offer letter downloads."""

from alembic import op

revision = "0052_report_access_audit"
down_revision = "0051_payroll_export"
branch_labels = None
depends_on = None

SIGNATURE = "audit_staff_report_access(text,uuid)"


def upgrade():
    op.execute("""CREATE FUNCTION portal.audit_staff_report_access(report text,target uuid) RETURNS void
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      SELECT a.institution_id,a.user_id,a.binding_id,a.role,
        CASE WHEN report='admission_offer' THEN 'admissions' ELSE 'reports' END,
        CASE WHEN report='admission_offer' THEN 'download_offer' ELSE 'export' END,
        coalesce(target,a.institution_id),report
      FROM portal.staff_actor() a
      WHERE (report IN ('management_analytics','operations_summary','audit_summary')
          AND a.role='management' AND target IS NULL)
        OR (report='finance_reconciliation' AND a.role IN ('management','finance') AND target IS NULL)
        OR (report='admission_offer' AND a.role IN ('management','admissions')
            AND EXISTS(SELECT 1 FROM portal.admission_offer_pdf_data(target)))
    $$""")
    op.execute(f"REVOKE ALL ON FUNCTION portal.{SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION portal.{SIGNATURE} TO portal_app")


def downgrade():
    op.execute(f"DROP FUNCTION portal.{SIGNATURE}")
