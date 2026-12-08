"""Export approved payroll inputs through the existing HR authorization model."""

from alembic import op

revision = "0051_payroll_export"
down_revision = "0050_fee_reminder_schedule"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE FUNCTION portal.approved_payroll_export(month_start date)
      RETURNS TABLE(input_id uuid,employee_id uuid,employee text,kind text,amount_paise bigint)
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE actor record; exported bigint;
    BEGIN
      SELECT * INTO actor FROM portal.staff_actor() WHERE role IN ('hr','management');
      IF NOT FOUND THEN RETURN; END IF;
      RETURN QUERY SELECT p.id,p.employee_id,s.full_name,p.kind,p.amount_paise
      FROM portal.staff_payroll_inputs p JOIN portal.staff_profiles s
        ON (s.institution_id,s.user_id)=(p.institution_id,p.employee_id)
      WHERE p.institution_id=actor.institution_id AND p.period=month_start AND p.status='approved'
        AND p.employee_id<>actor.user_id
      ORDER BY p.employee_id,p.kind,p.id;
      GET DIAGNOSTICS exported = ROW_COUNT;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(actor.institution_id,actor.user_id,actor.binding_id,actor.role,'payroll_inputs','export',
             actor.institution_id,month_start::text||':'||exported::text);
    END $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.approved_payroll_export(date) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.approved_payroll_export(date) TO portal_app")


def downgrade():
    op.execute("DROP FUNCTION portal.approved_payroll_export(date)")
