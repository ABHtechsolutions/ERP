"""Preview bulk invoice writes using the same eligibility and unique references as issuance."""

from alembic import op

revision = "0049_bulk_finance"
down_revision = "0048_admissions_intake"
branch_labels = None
depends_on = None

SIGNATURE = "preview_finance_invoices(jsonb)"


def upgrade():
    op.execute("""CREATE FUNCTION portal.preview_finance_invoices(batch jsonb)
      RETURNS TABLE(id uuid,student text,roll_number text,status text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT input.id,s.full_name,s.roll_number,
        CASE WHEN u.id IS NULL THEN 'student_unavailable'
             WHEN existing.id=input.id AND
                (existing.user_id,existing.reference,existing.description,existing.due_on,existing.amount_paise)
                =(s.user_id,input.reference,input.description,input.due_on,input.amount_paise) THEN 'already_issued'
             WHEN existing.id IS NOT NULL OR duplicate.id IS NOT NULL THEN 'invoice_conflict'
             ELSE 'ready' END
      FROM portal.staff_actor() me
      CROSS JOIN LATERAL jsonb_to_recordset(batch) AS input(id uuid,student_id uuid,reference text,
        description text,due_on date,amount_paise bigint)
      LEFT JOIN portal.students s ON (s.institution_id,s.id)=(me.institution_id,input.student_id)
        AND s.user_id<>me.user_id
      LEFT JOIN portal.memberships m ON (m.institution_id,m.user_id)=(s.institution_id,s.user_id) AND m.active
      LEFT JOIN portal.users u ON u.id=m.user_id AND u.active
      LEFT JOIN portal.fee_invoices existing ON (existing.institution_id,existing.id)=(me.institution_id,input.id)
      LEFT JOIN portal.fee_invoices duplicate
        ON (duplicate.institution_id,duplicate.user_id,duplicate.reference)=(me.institution_id,s.user_id,input.reference)
      WHERE me.role='finance'
    $$""")
    op.execute(f"REVOKE ALL ON FUNCTION portal.{SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION portal.{SIGNATURE} TO portal_app")


def downgrade():
    op.execute(f"DROP FUNCTION portal.{SIGNATURE}")
