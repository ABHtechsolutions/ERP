"""Export complete tenant-scoped invoice details for a due-date range."""

from alembic import op

revision = "0055_invoice_detail_export"
down_revision = "0054_targeted_notices"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE FUNCTION portal.finance_invoice_export(first_due date,last_due date,overdue_only boolean)
      RETURNS TABLE(id uuid,roll_number text,reference text,description text,due_on date,
                    face_paise bigint,credits_paise bigint,refunds_paise bigint,net_paid_paise bigint,outstanding_paise bigint)
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; exported bigint;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role IN ('finance','management');
      IF NOT FOUND THEN RETURN; END IF;
      IF first_due IS NULL OR last_due IS NULL OR last_due-first_due NOT BETWEEN 0 AND 366 THEN RETURN; END IF;
      RETURN QUERY SELECT i.id,s.roll_number,i.reference,i.description,i.due_on,
        f.face_paise,f.credits_paise,f.refunds_paise,f.net_paid_paise,f.outstanding_paise
        FROM portal.fee_invoices i JOIN portal.students s USING(institution_id,user_id)
        CROSS JOIN LATERAL portal.fee_position(i.institution_id,i.id) f
        WHERE i.institution_id=me.institution_id AND i.user_id<>me.user_id AND i.due_on BETWEEN first_due AND last_due
          AND (NOT overdue_only OR (i.due_on<current_date AND f.outstanding_paise>0))
        ORDER BY i.due_on,i.id;
      GET DIAGNOSTICS exported = ROW_COUNT;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'reports','export',me.institution_id,
        'invoice_details:'||first_due::text||':'||last_due::text||':'||exported::text);
    END $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.finance_invoice_export(date,date,boolean) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.finance_invoice_export(date,date,boolean) TO portal_app")


def downgrade():
    op.execute("DROP FUNCTION portal.finance_invoice_export(date,date,boolean)")
