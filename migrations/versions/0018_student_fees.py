"""Add student invoices, sandbox settlements and audited offline reconciliation."""

from alembic import op

revision = "0018_student_fees"
down_revision = "0017_student_announcements"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.fee_invoices (
        institution_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(), user_id uuid NOT NULL,
        reference text NOT NULL, description text NOT NULL, due_on date NOT NULL,
        amount_paise bigint NOT NULL CHECK (amount_paise BETWEEN 1 AND 10000000000),
        PRIMARY KEY (institution_id,id), UNIQUE (institution_id,user_id,reference),
        UNIQUE (institution_id,id,user_id),
        FOREIGN KEY (institution_id,user_id) REFERENCES portal.students (institution_id,user_id)
    )""")
    op.execute("""CREATE TABLE portal.fee_payments (
        institution_id uuid NOT NULL, id uuid NOT NULL, invoice_id uuid NOT NULL, user_id uuid NOT NULL,
        amount_paise bigint NOT NULL CHECK (amount_paise > 0),
        method text NOT NULL CHECK (method IN ('upi','card','net_banking','bank_transfer')),
        mode text NOT NULL CHECK (mode IN ('sandbox','offline')),
        status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','settled','failed')),
        proof bytea CHECK (proof IS NULL OR octet_length(proof) BETWEEN 8 AND 5242880),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        verified_by uuid, verified_at timestamptz, verification_note text,
        PRIMARY KEY (institution_id,id),
        FOREIGN KEY (institution_id,invoice_id,user_id) REFERENCES portal.fee_invoices (institution_id,id,user_id),
        FOREIGN KEY (institution_id,verified_by) REFERENCES portal.memberships (institution_id,user_id),
        CHECK ((mode = 'offline') = (proof IS NOT NULL)),
        CHECK ((status = 'pending') = (verified_at IS NULL))
    )""")
    op.execute("""CREATE UNIQUE INDEX fee_payment_pending ON portal.fee_payments(institution_id,invoice_id)
        WHERE status = 'pending'""")
    tenant = "nullif(current_setting('portal.institution_id', true), '')::uuid"
    actor = "nullif(current_setting('portal.user_id', true), '')::uuid"
    for table in ("fee_invoices", "fee_payments"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"""CREATE POLICY own_fees ON portal.{table} FOR SELECT TO portal_app
            USING (institution_id = {tenant} AND user_id = {actor})""")
    op.execute("GRANT SELECT ON portal.fee_invoices TO portal_app")
    op.execute("""GRANT SELECT (institution_id,id,invoice_id,user_id,amount_paise,method,mode,status,
                    created_at,verified_at,verification_note) ON portal.fee_payments TO portal_app""")
    op.execute(f"""CREATE FUNCTION portal.begin_fee_payment(target uuid, operation uuid, channel text, document bytea)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE
        invoice portal.fee_invoices%ROWTYPE;
        existing portal.fee_payments%ROWTYPE;
        outstanding bigint;
    BEGIN
        SELECT i.* INTO invoice FROM portal.fee_invoices i WHERE i.institution_id = {tenant}
            AND i.id = target AND i.user_id = {actor} FOR UPDATE;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF document IS NULL AND NOT EXISTS (SELECT 1 FROM portal.institutions WHERE id = invoice.institution_id AND demo_only)
          THEN RETURN 'disabled'; END IF;
        SELECT * INTO existing FROM portal.fee_payments WHERE institution_id = invoice.institution_id AND id = operation;
        IF FOUND THEN
            IF (existing.invoice_id,existing.user_id,existing.method) = (target,invoice.user_id,channel)
              AND existing.proof IS NOT DISTINCT FROM document THEN RETURN 'ok'; END IF;
            RETURN 'conflict';
        END IF;
        IF EXISTS (SELECT 1 FROM portal.fee_payments p WHERE p.institution_id = invoice.institution_id
            AND p.invoice_id = target AND p.status = 'pending') THEN RETURN 'pending'; END IF;
        SELECT invoice.amount_paise - coalesce(sum(p.amount_paise),0) INTO outstanding
        FROM portal.fee_payments p WHERE p.institution_id = invoice.institution_id AND p.invoice_id = target AND p.status = 'settled';
        IF outstanding <= 0 THEN RETURN 'closed'; END IF;
        INSERT INTO portal.fee_payments (institution_id,id,invoice_id,user_id,amount_paise,method,mode,proof)
        VALUES (invoice.institution_id,operation,invoice.id,invoice.user_id,outstanding,channel,
          CASE WHEN document IS NULL THEN 'sandbox' ELSE 'offline' END,document)
        ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN RETURN 'conflict'; END IF;
        RETURN 'ok';
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.settle_fee_payment(target uuid, success boolean, is_sandbox boolean, note text)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE
        payment portal.fee_payments%ROWTYPE;
        invoice portal.fee_invoices%ROWTYPE;
        outcome text := CASE WHEN success THEN 'settled' ELSE 'failed' END;
        paid bigint;
    BEGIN
        SELECT p.* INTO payment FROM portal.fee_payments p JOIN portal.institutions i ON i.id = p.institution_id
        WHERE p.institution_id = {tenant} AND p.id = target AND (
            (is_sandbox AND i.demo_only AND p.mode = 'sandbox' AND p.user_id = {actor})
            OR (NOT is_sandbox AND p.mode = 'offline' AND p.user_id <> {actor}
                AND portal.service_access(p.institution_id,'finance'))
        );
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        SELECT * INTO invoice FROM portal.fee_invoices WHERE institution_id = payment.institution_id AND id = payment.invoice_id FOR UPDATE;
        SELECT * INTO payment FROM portal.fee_payments WHERE institution_id = invoice.institution_id AND id = target FOR UPDATE;
        IF payment.status = outcome THEN RETURN 'ok'; END IF;
        IF payment.status <> 'pending' THEN RETURN 'conflict'; END IF;
        SELECT coalesce(sum(p.amount_paise),0) INTO paid FROM portal.fee_payments p
        WHERE p.institution_id = invoice.institution_id AND p.invoice_id = invoice.id AND p.status = 'settled';
        IF success AND invoice.amount_paise - paid <> payment.amount_paise THEN RETURN 'conflict'; END IF;
        UPDATE portal.fee_payments SET status = outcome, verified_by = {actor}, verified_at = clock_timestamp(), verification_note = note
        WHERE institution_id = invoice.institution_id AND id = target;
        RETURN 'ok';
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.offline_fee_payments()
        RETURNS TABLE(id uuid, reference text, student text, amount_paise bigint)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT p.id,i.reference,s.full_name,p.amount_paise FROM portal.fee_payments p
        JOIN portal.fee_invoices i ON (i.institution_id,i.id) = (p.institution_id,p.invoice_id)
        JOIN portal.students s ON (s.institution_id,s.user_id) = (p.institution_id,p.user_id)
        WHERE p.institution_id = {tenant} AND portal.service_access(p.institution_id,'finance')
          AND p.mode = 'offline' AND p.status = 'pending' AND p.user_id <> {actor}
        ORDER BY p.created_at,p.id LIMIT 100
        $$""")
    op.execute(f"""CREATE FUNCTION portal.offline_fee_proof(target uuid) RETURNS bytea
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT proof FROM portal.fee_payments WHERE institution_id = {tenant} AND id = target AND mode = 'offline'
          AND user_id <> {actor} AND portal.service_access(institution_id,'finance')
        $$""")
    for name in ("begin_fee_payment(uuid, uuid, text, bytea)", "settle_fee_payment(uuid, boolean, boolean, text)",
                 "offline_fee_payments()", "offline_fee_proof(uuid)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{name} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{name} TO portal_app")


def downgrade():
    raise RuntimeError("Payment records and settlements must be preserved.")
