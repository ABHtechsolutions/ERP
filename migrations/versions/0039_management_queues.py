"""Use one scoped source for operational counts and pageable Management queues."""

from alembic import op

revision = "0039_management_queues"
down_revision = "0038_teaching_operations"
branch_labels = None
depends_on = None

FUNCTIONS = ("management_work_items(text)", "management_work_counts()", "management_work_page(text,integer,integer)")


def upgrade():
    op.execute("""CREATE FUNCTION portal.management_work_items(category text)
      RETURNS TABLE(id uuid,label text,status text,updated_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      WITH manager AS MATERIALIZED (SELECT * FROM portal.staff_actor() WHERE role='management')
      SELECT a.id,a.kind,a.status,a.requested_at FROM manager m JOIN portal.staff_approvals a USING(institution_id)
      WHERE category='approvals' AND a.status='pending' AND a.requested_by<>m.user_id
      UNION ALL
      SELECT d.id,'Application '||left(d.id::text,8),d.stage,d.updated_at
      FROM manager m JOIN portal.admissions d USING(institution_id)
      WHERE category='admissions' AND d.stage IN ('interviewed','waitlisted') AND d.counselor_id<>m.user_id
      UNION ALL
      SELECT p.id,i.reference,p.status,p.created_at FROM manager m JOIN portal.fee_payments p USING(institution_id)
      JOIN portal.fee_invoices i ON (i.institution_id,i.id)=(p.institution_id,p.invoice_id)
      WHERE category='payments' AND p.mode='offline' AND p.status='pending' AND p.user_id<>m.user_id
      UNION ALL
      SELECT t.id,t.category,t.status,t.created_at FROM manager m JOIN portal.support_tickets t USING(institution_id)
      WHERE category='support' AND t.category<>'doubt' AND t.status='in_progress' AND t.user_id<>m.user_id
      $$""")
    op.execute("""CREATE FUNCTION portal.management_work_counts()
      RETURNS TABLE(category text,total bigint) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT categories.category,(SELECT count(*) FROM portal.management_work_items(categories.category))
      FROM (VALUES ('approvals'),('admissions'),('payments'),('support')) categories(category)
      WHERE EXISTS (SELECT 1 FROM portal.staff_actor() WHERE role='management')
      $$""")
    op.execute("""CREATE FUNCTION portal.management_work_page(category text, page_size int, start_at int)
      RETURNS TABLE(id uuid,label text,status text,updated_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT w.* FROM portal.management_work_items(category) w
      ORDER BY w.updated_at DESC,w.id LIMIT greatest(1,least(page_size,100)) OFFSET greatest(start_at,0)
      $$""")
    for fn in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{fn} FROM PUBLIC")
        if not fn.startswith("management_work_items"):
            op.execute(f"GRANT EXECUTE ON FUNCTION portal.{fn} TO portal_app")


def downgrade():
    for fn in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{fn}")
