"""Add invoices, reconciliations, concessions and externally recorded refunds."""

from alembic import op

revision = "0036_finance_operations"
down_revision = "0035_exam_administration"
branch_labels = None
depends_on = None

PUBLIC_FUNCTIONS = (
    "finance_invoice_queue(text,boolean)", "finance_students(text)", "issue_finance_invoice(uuid,uuid,text,text,date,bigint)",
    "finance_reconciliation(date,date)", "send_fee_reminder(uuid)", "finance_adjustment_queue(uuid)",
    "request_fee_adjustment(uuid,uuid,uuid,text,bigint,text)", "review_fee_adjustment(uuid,text,text)",
    "record_fee_refund(uuid,text)", "fee_position(uuid,uuid)", "finance_invoice_payments(uuid)",
)
TENANT = "nullif(current_setting('portal.institution_id',true),'')::uuid"
ACTOR = "nullif(current_setting('portal.user_id',true),'')::uuid"
NOTICES = """CHECK (
 (kind='submission' AND record_id IS NULL AND num_nonnulls(assignment_id,leave_request_id)=1)
 OR (kind='leave_decision' AND record_id IS NULL AND assignment_id IS NULL AND leave_request_id IS NOT NULL)
 OR (kind IN ('assignment_published','assignment_feedback') AND assignment_id IS NOT NULL
      AND leave_request_id IS NULL AND record_id IS NULL)
 OR (kind IN ('attendance_published','support_response','document_decision','payment_outcome','result_published',
     'announcement_published','course_published','timetable_changed','exam_changed','hall_ticket_ready'{extra})
     AND record_id IS NOT NULL AND num_nonnulls(assignment_id,leave_request_id)=0))"""


def upgrade():
    op.execute("""ALTER TABLE portal.fee_payments ADD CONSTRAINT fee_refund_payment_key UNIQUE(institution_id,invoice_id,id,user_id)""")
    op.execute("""CREATE TABLE portal.fee_adjustments (
      institution_id uuid NOT NULL, id uuid NOT NULL, invoice_id uuid NOT NULL, user_id uuid NOT NULL,
      payment_id uuid, kind text NOT NULL CHECK(kind IN ('concession','discount','scholarship','refund')),
      amount_paise bigint NOT NULL CHECK(amount_paise BETWEEN 1 AND 10000000000),
      reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 4000),
      status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected','applied')),
      requested_by uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
      decided_by uuid, decided_at timestamptz, decision_reason text,
      posted_by uuid, posted_at timestamptz, external_reference text,
      PRIMARY KEY(institution_id,id),
      UNIQUE(institution_id,external_reference),
      FOREIGN KEY(institution_id,invoice_id,user_id) REFERENCES portal.fee_invoices(institution_id,id,user_id),
      FOREIGN KEY(institution_id,invoice_id,payment_id,user_id) REFERENCES portal.fee_payments(institution_id,invoice_id,id,user_id),
      FOREIGN KEY(institution_id,requested_by) REFERENCES portal.memberships,
      FOREIGN KEY(institution_id,decided_by) REFERENCES portal.memberships,
      FOREIGN KEY(institution_id,posted_by) REFERENCES portal.memberships,
      CHECK((kind='refund')=(payment_id IS NOT NULL)),
      CHECK(status<>'approved' OR kind='refund'),
      CHECK((status='pending' AND num_nonnulls(decided_by,decided_at,decision_reason)=0)
         OR (status<>'pending' AND num_nonnulls(decided_by,decided_at,decision_reason)=3 AND decided_by<>requested_by)),
      CHECK((status='applied' AND posted_at IS NOT NULL AND posted_by IS NOT NULL)
          OR (status<>'applied' AND num_nonnulls(posted_at,posted_by)=0)),
      CHECK((external_reference IS NOT NULL)=(status='applied' AND kind='refund'))
    )""")
    op.execute("""CREATE INDEX fee_adjustments_invoice ON portal.fee_adjustments(institution_id,invoice_id)
      WHERE status='applied'""")
    op.execute("""CREATE INDEX fee_adjustments_payment ON portal.fee_adjustments(institution_id,payment_id)
      WHERE status='applied' AND kind='refund'""")
    op.execute("ALTER TABLE portal.fee_adjustments ENABLE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY own_applied_fee_adjustments ON portal.fee_adjustments FOR SELECT TO portal_app
        USING(institution_id={TENANT} AND user_id={ACTOR} AND status='applied')""")
    op.execute("""GRANT SELECT(institution_id,invoice_id,user_id,kind,amount_paise,status)
                  ON portal.fee_adjustments TO portal_app""")
    op.execute("""CREATE FUNCTION portal.fee_position(campus uuid, bill uuid)
      RETURNS TABLE(face_paise bigint,credits_paise bigint,refunds_paise bigint,gross_paid_paise bigint,
                    due_amount_paise bigint,net_paid_paise bigint,outstanding_paise bigint)
      LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
      SELECT i.amount_paise,adjustments.credits,adjustments.refunds,payments.gross_paid,
        i.amount_paise-adjustments.credits, payments.gross_paid-adjustments.refunds,
        i.amount_paise-adjustments.credits-payments.gross_paid+adjustments.refunds
      FROM portal.fee_invoices i
      CROSS JOIN LATERAL (
        SELECT coalesce(sum(a.amount_paise) FILTER(WHERE a.kind<>'refund'),0)::bigint AS credits,
               coalesce(sum(a.amount_paise) FILTER(WHERE a.kind='refund'),0)::bigint AS refunds
        FROM portal.fee_adjustments a WHERE (a.institution_id,a.invoice_id)=(i.institution_id,i.id) AND a.status='applied'
      ) adjustments
      CROSS JOIN LATERAL (
        SELECT coalesce(sum(p.amount_paise),0)::bigint AS gross_paid FROM portal.fee_payments p
        WHERE (p.institution_id,p.invoice_id)=(i.institution_id,i.id) AND p.status='settled'
      ) payments WHERE (i.institution_id,i.id)=(campus,bill)
      $$""")
    op.execute("ALTER TABLE portal.notifications DROP CONSTRAINT notifications_check, ADD CONSTRAINT notifications_check "
               + NOTICES.format(extra=",'fee_invoice_issued','fee_due','fee_adjusted','fee_refund_recorded'"))
    replace_payment_commands(True)
    replace_logistics_positions(True)
    finance_queries()
    finance_commands()
    fee_adjustments()
    for signature in PUBLIC_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def finance_queries():
    op.execute("""CREATE FUNCTION portal.finance_students(term text)
      RETURNS TABLE(id uuid,student text,roll_number text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT s.id,s.full_name,s.roll_number FROM portal.staff_actor() me JOIN portal.students s USING(institution_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(s.institution_id,s.user_id)
      JOIN portal.users u ON u.id=s.user_id
      WHERE me.role='finance' AND s.user_id<>me.user_id AND m.active AND u.active
        AND (strpos(lower(s.roll_number),lower(term))>0 OR strpos(lower(s.full_name),lower(term))>0)
      ORDER BY s.full_name,s.id LIMIT 50
      $$""")
    op.execute("""CREATE FUNCTION portal.finance_invoice_queue(term text, overdue_only boolean)
      RETURNS TABLE(id uuid,student_id uuid,student text,roll_number text,reference text,description text,due_on date,
                    face_paise bigint,credits_paise bigint,refunds_paise bigint,net_paid_paise bigint,outstanding_paise bigint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT i.id,s.id,s.full_name,s.roll_number,i.reference,i.description,i.due_on,
        f.face_paise,f.credits_paise,f.refunds_paise,f.net_paid_paise,f.outstanding_paise
      FROM portal.staff_actor() me JOIN portal.fee_invoices i USING(institution_id)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(i.institution_id,i.user_id)
      CROSS JOIN LATERAL portal.fee_position(i.institution_id,i.id) f
      WHERE me.role IN ('finance','management') AND i.user_id<>me.user_id
        AND (NOT overdue_only OR (i.due_on<current_date AND f.outstanding_paise>0))
        AND (term='' OR strpos(lower(i.reference),lower(term))>0 OR strpos(lower(s.roll_number),lower(term))>0
                     OR strpos(lower(s.full_name),lower(term))>0)
      ORDER BY i.due_on DESC,i.id LIMIT 200
      $$""")
    op.execute("""CREATE FUNCTION portal.finance_reconciliation(from_on date, through_on date)
      RETURNS TABLE(method text,mode text,status text,payments bigint,amount_paise bigint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT p.method,p.mode,p.status,count(*),sum(p.amount_paise)::bigint
      FROM portal.staff_actor() me JOIN portal.fee_payments p USING(institution_id)
      LEFT JOIN portal.academic_settings cfg ON cfg.institution_id=p.institution_id
      WHERE me.role IN ('finance','management') AND p.user_id<>me.user_id
        AND (coalesce(p.verified_at,p.created_at) AT TIME ZONE coalesce(cfg.timezone,'UTC'))::date BETWEEN from_on AND through_on
      GROUP BY p.method,p.mode,p.status
      UNION ALL
      SELECT p.method,p.mode,'refunded',count(*),sum(a.amount_paise)::bigint
      FROM portal.staff_actor() me JOIN portal.fee_adjustments a USING(institution_id)
      JOIN portal.fee_payments p ON (p.institution_id,p.id)=(a.institution_id,a.payment_id)
      LEFT JOIN portal.academic_settings cfg ON cfg.institution_id=a.institution_id
      WHERE me.role IN ('finance','management') AND a.user_id<>me.user_id AND a.kind='refund' AND a.status='applied'
        AND (a.posted_at AT TIME ZONE coalesce(cfg.timezone,'UTC'))::date BETWEEN from_on AND through_on
      GROUP BY p.method,p.mode
      ORDER BY 1,2,3
      $$""")
    op.execute("""CREATE FUNCTION portal.finance_adjustment_queue(bill uuid)
      RETURNS TABLE(id uuid,invoice_id uuid,payment_id uuid,reference text,student text,kind text,amount_paise bigint,
                    status text,reason text,decision_reason text,external_reference text,may_review boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT a.id,a.invoice_id,a.payment_id,i.reference,s.full_name,a.kind,a.amount_paise,a.status,a.reason,
        a.decision_reason,a.external_reference,me.role='management' AND me.user_id<>a.requested_by AND a.status='pending'
      FROM portal.staff_actor() me JOIN portal.fee_adjustments a USING(institution_id)
      JOIN portal.fee_invoices i ON (i.institution_id,i.id)=(a.institution_id,a.invoice_id)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(a.institution_id,a.user_id)
      WHERE me.role IN ('finance','management') AND a.user_id<>me.user_id AND (bill IS NULL OR a.invoice_id=bill)
      ORDER BY a.created_at DESC,a.id DESC LIMIT 150
      $$""")


def finance_commands():
    op.execute("""CREATE FUNCTION portal.issue_finance_invoice(target uuid, student uuid, ref text, item text, due date, amount bigint)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; learner uuid; previous portal.fee_invoices%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='finance';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT s.user_id INTO learner FROM portal.students s JOIN portal.memberships m USING(institution_id,user_id)
      JOIN portal.users u ON u.id=s.user_id
      WHERE (s.institution_id,s.id)=(me.institution_id,student) AND s.user_id<>me.user_id AND m.active AND u.active;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      INSERT INTO portal.fee_invoices(institution_id,id,user_id,reference,description,due_on,amount_paise)
        VALUES(me.institution_id,target,learner,ref,item,due,amount) ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN
        SELECT * INTO previous FROM portal.fee_invoices WHERE (institution_id,id)=(me.institution_id,target);
        IF FOUND AND (previous.user_id,previous.reference,previous.description,previous.due_on,previous.amount_paise)
           =(learner,ref,item,due,amount) THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      INSERT INTO portal.notifications(institution_id,user_id,event_key,kind,record_id)
        VALUES(me.institution_id,learner,gen_random_uuid(),'fee_invoice_issued',target);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'finance','issue_invoice',target,'issued');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.send_fee_reminder(target uuid)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; invoice portal.fee_invoices%ROWTYPE; overdue bigint; reminder_on date;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='finance';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO invoice FROM portal.fee_invoices WHERE (institution_id,id)=(me.institution_id,target)
        AND user_id<>me.user_id FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT outstanding_paise INTO overdue FROM portal.fee_position(me.institution_id,target);
      IF overdue<=0 THEN RETURN 'conflict'; END IF;
      reminder_on:=coalesce((SELECT (statement_timestamp() AT TIME ZONE timezone)::date
                               FROM portal.academic_settings WHERE institution_id=me.institution_id),current_date);
      INSERT INTO portal.notifications(institution_id,user_id,event_key,kind,record_id)
        VALUES(me.institution_id,invoice.user_id,md5('fee-reminder:'||target::text||':'||reminder_on::text)::uuid,
               'fee_due',target) ON CONFLICT DO NOTHING;
      IF FOUND THEN
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
          VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'finance','reminder',target,'sent');
      END IF;
      RETURN 'ok';
    END $$""")


def fee_adjustments():
    op.execute("""CREATE FUNCTION portal.refundable_fee_payment(campus uuid,bill uuid, payment uuid)
      RETURNS bigint LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
      SELECT p.amount_paise-coalesce((SELECT sum(a.amount_paise) FROM portal.fee_adjustments a
        WHERE (a.institution_id,a.payment_id)=(p.institution_id,p.id) AND a.kind='refund' AND a.status='applied'),0)::bigint
      FROM portal.fee_payments p WHERE (p.institution_id,p.invoice_id,p.id)=(campus,bill,payment)
        AND p.status='settled' AND p.mode='offline'
      $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.refundable_fee_payment(uuid,uuid,uuid) FROM PUBLIC")
    op.execute("""CREATE FUNCTION portal.finance_invoice_payments(bill uuid)
      RETURNS TABLE(id uuid,method text,mode text,status text,amount_paise bigint,refundable_paise bigint,created_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT p.id,p.method,p.mode,p.status,p.amount_paise,
        coalesce(portal.refundable_fee_payment(p.institution_id,bill,p.id),0),p.created_at
      FROM portal.staff_actor() me JOIN portal.fee_payments p USING(institution_id)
      WHERE me.role IN ('finance','management') AND p.invoice_id=bill AND p.user_id<>me.user_id
      ORDER BY p.created_at DESC,p.id LIMIT 100
      $$""")
    op.execute("""CREATE FUNCTION portal.request_fee_adjustment(
      target uuid, bill uuid, payment uuid, adjustment_kind text, amount bigint, note text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; invoice portal.fee_invoices%ROWTYPE; prior portal.fee_adjustments%ROWTYPE; available bigint;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='finance';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO invoice FROM portal.fee_invoices WHERE (institution_id,id)=(me.institution_id,bill)
        AND user_id<>me.user_id FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO prior FROM portal.fee_adjustments WHERE (institution_id,id)=(me.institution_id,target);
      IF FOUND THEN
        IF (prior.invoice_id,prior.kind,prior.amount_paise,prior.reason,prior.requested_by)
           =(bill,adjustment_kind,amount,note,me.user_id) AND prior.payment_id IS NOT DISTINCT FROM payment
        THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      IF EXISTS (SELECT 1 FROM portal.admissions a WHERE (a.institution_id,a.invoice_id)=(me.institution_id,bill)
        AND a.stage='accepted') THEN RETURN 'conflict'; END IF;
      IF adjustment_kind='refund' THEN
        available:=portal.refundable_fee_payment(me.institution_id,bill,payment);
        IF available IS NULL THEN RETURN 'missing'; END IF;
      ELSE
        SELECT outstanding_paise INTO available FROM portal.fee_position(me.institution_id,bill);
      END IF;
      IF amount>available THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.fee_adjustments(institution_id,id,invoice_id,user_id,payment_id,kind,amount_paise,reason,requested_by)
      VALUES(me.institution_id,target,bill,invoice.user_id,payment,adjustment_kind,amount,note,me.user_id)
      ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'finance','request_adjustment',target,'pending');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.review_fee_adjustment(target uuid, outcome text, decision_note text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; adjustment portal.fee_adjustments%ROWTYPE; next_state text; available bigint;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF outcome NOT IN ('approved','rejected') THEN RETURN 'invalid'; END IF;
      SELECT * INTO adjustment FROM portal.fee_adjustments WHERE (institution_id,id)=(me.institution_id,target)
        AND requested_by<>me.user_id AND user_id<>me.user_id;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM 1 FROM portal.fee_invoices WHERE (institution_id,id)=(me.institution_id,adjustment.invoice_id) FOR UPDATE;
      SELECT * INTO adjustment FROM portal.fee_adjustments WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
      next_state:=CASE WHEN outcome='approved' AND adjustment.kind<>'refund' THEN 'applied' ELSE outcome END;
      IF adjustment.status<>'pending' THEN
        IF (adjustment.status=next_state OR (next_state='approved' AND adjustment.status='applied'))
          AND adjustment.decided_by=me.user_id AND adjustment.decision_reason=decision_note THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      IF outcome='approved' THEN
        IF EXISTS (SELECT 1 FROM portal.fee_payments p WHERE (p.institution_id,p.invoice_id)=(me.institution_id,adjustment.invoice_id)
          AND p.status='pending') THEN RETURN 'conflict'; END IF;
        IF adjustment.kind='refund' THEN
          available:=portal.refundable_fee_payment(me.institution_id,adjustment.invoice_id,adjustment.payment_id);
        ELSE
          SELECT outstanding_paise INTO available FROM portal.fee_position(me.institution_id,adjustment.invoice_id);
        END IF;
        IF available IS NULL OR adjustment.amount_paise>available THEN RETURN 'conflict'; END IF;
      END IF;
      UPDATE portal.fee_adjustments SET status=next_state,decided_by=me.user_id,decided_at=clock_timestamp(),
        decision_reason=decision_note,posted_by=CASE WHEN next_state='applied' THEN me.user_id END,
        posted_at=CASE WHEN next_state='applied' THEN clock_timestamp() END
        WHERE (institution_id,id)=(me.institution_id,target);
      IF next_state='applied' THEN
        INSERT INTO portal.notifications(institution_id,user_id,event_key,kind,record_id)
          VALUES(me.institution_id,adjustment.user_id,gen_random_uuid(),'fee_adjusted',adjustment.invoice_id);
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'finance','review_adjustment',target,'pending',next_state);
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.record_fee_refund(target uuid, transaction_ref text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; adjustment portal.fee_adjustments%ROWTYPE; available bigint;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='finance';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO adjustment FROM portal.fee_adjustments WHERE (institution_id,id)=(me.institution_id,target)
        AND kind='refund' AND user_id<>me.user_id AND decided_by<>me.user_id;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM 1 FROM portal.fee_invoices WHERE (institution_id,id)=(me.institution_id,adjustment.invoice_id) FOR UPDATE;
      SELECT * INTO adjustment FROM portal.fee_adjustments WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
      IF adjustment.status='applied' AND adjustment.external_reference=transaction_ref THEN RETURN 'ok'; END IF;
      IF adjustment.status<>'approved' THEN RETURN 'conflict'; END IF;
      IF EXISTS (SELECT 1 FROM portal.fee_payments p WHERE (p.institution_id,p.invoice_id)=(me.institution_id,adjustment.invoice_id)
         AND p.status='pending') THEN RETURN 'conflict'; END IF;
      available:=portal.refundable_fee_payment(me.institution_id,adjustment.invoice_id,adjustment.payment_id);
      IF available IS NULL OR adjustment.amount_paise>available THEN RETURN 'conflict'; END IF;
      BEGIN
        UPDATE portal.fee_adjustments SET status='applied',posted_by=me.user_id,posted_at=clock_timestamp(),
          external_reference=transaction_ref WHERE (institution_id,id)=(me.institution_id,target);
      EXCEPTION WHEN unique_violation THEN RETURN 'conflict';
      END;
      INSERT INTO portal.notifications(institution_id,user_id,event_key,kind,record_id)
        VALUES(me.institution_id,adjustment.user_id,gen_random_uuid(),'fee_refund_recorded',adjustment.invoice_id);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'finance','record_refund',target,'approved','applied');
      RETURN 'ok';
    END $$""")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM portal.fee_adjustments)
      OR EXISTS(SELECT 1 FROM portal.notifications WHERE kind IN ('fee_invoice_issued','fee_due','fee_adjusted','fee_refund_recorded'))
      THEN RAISE EXCEPTION 'Preserve the existing finance history before downgrading'; END IF; END $$""")
    replace_payment_commands(False)
    replace_logistics_positions(False)
    for signature in reversed(PUBLIC_FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP FUNCTION portal.refundable_fee_payment(uuid,uuid,uuid)")
    op.execute("DROP TABLE portal.fee_adjustments")
    op.execute("ALTER TABLE portal.fee_payments DROP CONSTRAINT fee_refund_payment_key")
    op.execute("ALTER TABLE portal.notifications DROP CONSTRAINT notifications_check, ADD CONSTRAINT notifications_check "
               + NOTICES.format(extra=""))



def replace_payment_commands(use_adjustments):
    if use_adjustments:
        outstanding = """SELECT outstanding_paise INTO outstanding FROM portal.fee_position(invoice.institution_id,target);"""
        settlement = """SELECT outstanding_paise INTO delta FROM portal.fee_position(invoice.institution_id,invoice.id);
        IF success AND delta <> payment.amount_paise THEN RETURN 'conflict'; END IF;"""
    else:
        outstanding = """SELECT invoice.amount_paise - coalesce(sum(p.amount_paise),0) INTO outstanding
        FROM portal.fee_payments p WHERE p.institution_id = invoice.institution_id AND p.invoice_id = target AND p.status = 'settled';"""
        settlement = """SELECT coalesce(sum(p.amount_paise),0) INTO delta FROM portal.fee_payments p
        WHERE p.institution_id = invoice.institution_id AND p.invoice_id = invoice.id AND p.status = 'settled';
        IF success AND invoice.amount_paise - delta <> payment.amount_paise THEN RETURN 'conflict'; END IF;"""
    op.execute(f"""CREATE OR REPLACE FUNCTION portal.begin_fee_payment(target uuid, operation uuid, channel text, document bytea)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE
        invoice portal.fee_invoices%ROWTYPE;
        existing portal.fee_payments%ROWTYPE;
        outstanding bigint;
    BEGIN
        SELECT i.* INTO invoice FROM portal.fee_invoices i WHERE i.institution_id = {TENANT}
            AND i.id = target AND i.user_id = {ACTOR} FOR UPDATE;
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
        {outstanding}
        IF outstanding <= 0 THEN RETURN 'closed'; END IF;
        INSERT INTO portal.fee_payments (institution_id,id,invoice_id,user_id,amount_paise,method,mode,proof)
        VALUES (invoice.institution_id,operation,invoice.id,invoice.user_id,outstanding,channel,
          CASE WHEN document IS NULL THEN 'sandbox' ELSE 'offline' END,document)
        ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN RETURN 'conflict'; END IF;
        RETURN 'ok';
    END $$""")
    op.execute(f"""CREATE OR REPLACE FUNCTION portal.settle_fee_payment(target uuid, success boolean, is_sandbox boolean, note text)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE
        payment portal.fee_payments%ROWTYPE;
        invoice portal.fee_invoices%ROWTYPE;
        outcome text := CASE WHEN success THEN 'settled' ELSE 'failed' END;
        delta bigint;
    BEGIN
        SELECT p.* INTO payment FROM portal.fee_payments p JOIN portal.institutions i ON i.id = p.institution_id
        WHERE p.institution_id = {TENANT} AND p.id = target AND (
            (is_sandbox AND i.demo_only AND p.mode = 'sandbox' AND p.user_id = {ACTOR})
            OR (NOT is_sandbox AND p.mode = 'offline' AND p.user_id <> {ACTOR}
                AND portal.service_access(p.institution_id,'finance'))
        );
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        SELECT * INTO invoice FROM portal.fee_invoices WHERE institution_id = payment.institution_id AND id = payment.invoice_id FOR UPDATE;
        SELECT * INTO payment FROM portal.fee_payments WHERE institution_id = invoice.institution_id AND id = target FOR UPDATE;
        IF payment.status = outcome THEN RETURN 'ok'; END IF;
        IF payment.status <> 'pending' THEN RETURN 'conflict'; END IF;
        {settlement}
        UPDATE portal.fee_payments SET status = outcome, verified_by = {ACTOR}, verified_at = clock_timestamp(), verification_note = note
        WHERE institution_id = invoice.institution_id AND id = target;
        RETURN 'ok';
    END $$""")



def replace_logistics_positions(use_adjustments):
    if use_adjustments:
        paid = """coalesce((SELECT net_paid_paise FROM portal.fee_position(a.institution_id,a.invoice_id)),0)"""
    else:
        paid = """coalesce((SELECT sum(p.amount_paise) FROM portal.fee_payments p
                  WHERE (p.institution_id,p.invoice_id)=(a.institution_id,a.invoice_id) AND p.status='settled'),0)::bigint"""
    op.execute(f"""CREATE OR REPLACE FUNCTION portal.logistics_allocations(resource uuid)
      RETURNS TABLE(id uuid,student_id uuid,student text,roll_number text,resource_id uuid,kind text,title text,
                    start_on date,end_on date,release_on date,pickup_stop text,invoice_id uuid,fee_paise bigint,
                    paid_paise bigint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT a.id,s.id,s.full_name,s.roll_number,r.id,r.kind,r.title,a.start_on,a.end_on,a.release_on,
        a.pickup_stop,a.invoice_id,a.fee_paise,
        {paid}
      FROM portal.staff_actor() me JOIN portal.logistics_allocations a USING(institution_id)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(a.institution_id,a.student_user_id)
      JOIN portal.logistics_resources r ON (r.institution_id,r.id)=(a.institution_id,a.resource_id)
      WHERE me.role IN ('hostel_transport','management') AND (resource IS NULL OR r.id=resource)
      ORDER BY a.created_at DESC,a.id DESC LIMIT 200
      $$""")
    op.execute(f"""CREATE OR REPLACE FUNCTION portal.student_logistics()
      RETURNS TABLE(id uuid,kind text,title text,start_on date,end_on date,release_on date,pickup_stop text,
                    invoice_id uuid,fee_paise bigint,paid_paise bigint)
      LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
      SELECT a.id,a.kind,r.title,a.start_on,a.end_on,a.release_on,a.pickup_stop,a.invoice_id,a.fee_paise,
        {paid}
      FROM portal.logistics_allocations a JOIN portal.logistics_resources r
        ON (r.institution_id,r.id)=(a.institution_id,a.resource_id)
      WHERE a.institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid
        AND a.student_user_id=nullif(current_setting('portal.user_id',true),'')::uuid
      ORDER BY a.start_on DESC,a.id DESC LIMIT 100
      $$""")
