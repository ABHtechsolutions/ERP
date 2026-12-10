"""Expose scoped enrollment setup and actionable applicant readiness."""

from alembic import op

revision = "0081_admissions_readiness"
down_revision = "0080_hod_department_workflows"
branch_labels = None
depends_on = None

FUNCTIONS = ("admission_counselors()", "admission_course_plan(uuid)", "admission_readiness(uuid)")


def upgrade():
    op.execute("""CREATE FUNCTION portal.admission_counselors()
      RETURNS TABLE(id uuid,name text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT DISTINCT p.user_id,p.full_name
      FROM portal.staff_actor() me JOIN portal.staff_profiles p USING(institution_id)
      JOIN portal.staff_role_bindings b ON (b.institution_id,b.user_id)=(p.institution_id,p.user_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(p.institution_id,p.user_id)
      JOIN portal.users u ON u.id=p.user_id
      WHERE me.role='management' AND b.role='admissions' AND b.active AND p.active AND m.active AND u.active
      ORDER BY p.full_name,p.user_id
    $$""")
    op.execute("""CREATE FUNCTION portal.admission_course_plan(program uuid)
      RETURNS TABLE(offering_id uuid,code text,title text,published boolean,enabled boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT o.id,o.code,o.title,o.published,x.offering_id IS NOT NULL
      FROM portal.staff_actor() me CROSS JOIN LATERAL portal.coordinator_offerings() o
      LEFT JOIN portal.admission_program_offerings x ON (x.institution_id,x.program_id,x.offering_id)=
        (me.institution_id,program,o.id)
      WHERE me.role='academic_coordinator' AND EXISTS (
        SELECT 1 FROM portal.programs p WHERE (p.institution_id,p.id)=(me.institution_id,program))
      ORDER BY o.code,o.id
    $$""")
    op.execute("""CREATE FUNCTION portal.admission_readiness(target uuid)
      RETURNS TABLE(stage text,claimed boolean,payment_settled boolean,published_courses bigint,can_enroll boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT a.stage,a.claimed_at IS NOT NULL,
        a.invoice_id IS NOT NULL AND position.outstanding_paise=0,
        courses.total,
        a.claimed_at IS NULL AND (a.stage='enrolled' OR
          (a.stage='accepted' AND position.outstanding_paise=0 AND courses.total>0))
      FROM portal.staff_actor() me JOIN portal.admissions a USING(institution_id)
      LEFT JOIN LATERAL portal.fee_position(a.institution_id,a.invoice_id) position ON a.invoice_id IS NOT NULL
      CROSS JOIN LATERAL (
        SELECT count(*) total FROM portal.admission_program_offerings x
        JOIN portal.course_offerings o ON (o.institution_id,o.id)=(x.institution_id,x.offering_id)
        WHERE (x.institution_id,x.program_id)=(a.institution_id,a.program_id) AND o.published
      ) courses
      WHERE a.id=target AND (me.role='management' OR me.role='admissions' AND a.counselor_id=me.user_id)
    $$""")
    op.execute("""CREATE OR REPLACE FUNCTION portal.admission_list()
      RETURNS TABLE(id uuid,program_id uuid,counselor_id uuid,full_name text,email text,source text,stage text,
                    stage_note text,created_at timestamptz,student_id uuid,invoice_id uuid,fees_due_paise bigint,claimed boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT a.id,a.program_id,a.counselor_id,a.full_name,
               CASE WHEN me.role<>'finance' THEN a.email END,
               a.source,a.stage,a.stage_note,a.created_at,s.id,a.invoice_id,
               CASE WHEN a.invoice_id IS NULL THEN a.fee_paise ELSE
                 (SELECT f.outstanding_paise FROM portal.fee_position(a.institution_id,a.invoice_id) f) END,
               a.claimed_at IS NOT NULL
        FROM portal.staff_actor() me JOIN portal.admissions a USING(institution_id)
        LEFT JOIN portal.students s ON (s.institution_id,s.user_id)=(a.institution_id,a.student_user_id)
        WHERE me.role='management' OR (me.role='admissions' AND a.counselor_id=me.user_id)
          OR (me.role='finance' AND a.stage IN ('accepted','enrolled'))
        ORDER BY a.updated_at DESC,a.id DESC LIMIT 100
      $$""")
    op.execute("""CREATE OR REPLACE FUNCTION portal.record_admission_transfer(target uuid, payment uuid, proof_data bytea)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; entry portal.admissions%ROWTYPE; outstanding bigint;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='finance';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO entry FROM portal.admissions WHERE (institution_id,id)=(me.institution_id,target)
        AND student_user_id<>me.user_id FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF entry.stage<>'accepted' THEN RETURN 'conflict'; END IF;
      IF EXISTS (SELECT 1 FROM portal.fee_payments p WHERE (p.institution_id,p.invoice_id,p.id,p.proof,p.mode)
                 =(me.institution_id,entry.invoice_id,payment,proof_data,'offline')) THEN RETURN 'ok'; END IF;
      IF EXISTS (SELECT 1 FROM portal.fee_payments p WHERE (p.institution_id,p.invoice_id)=(me.institution_id,entry.invoice_id)
                   AND p.status IN ('pending','settled')) THEN RETURN 'conflict'; END IF;
      PERFORM 1 FROM portal.fee_invoices WHERE (institution_id,id)=(me.institution_id,entry.invoice_id) FOR UPDATE;
      SELECT f.outstanding_paise INTO outstanding FROM portal.fee_position(me.institution_id,entry.invoice_id) f;
      IF outstanding IS NULL OR outstanding<=0 THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.fee_payments(institution_id,id,invoice_id,user_id,amount_paise,method,mode,proof)
      VALUES(me.institution_id,payment,entry.invoice_id,entry.student_user_id,outstanding,'bank_transfer','offline',proof_data)
      ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions','transfer_recorded',payment,'pending');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE OR REPLACE FUNCTION portal.complete_admission(target uuid, digest bytea)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; entry portal.admissions%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='admissions';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO entry FROM portal.admissions WHERE (institution_id,id,counselor_id)=(me.institution_id,target,me.user_id)
        FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF entry.stage NOT IN ('accepted','enrolled') OR entry.claimed_at IS NOT NULL THEN RETURN 'conflict'; END IF;
      IF entry.stage='accepted' THEN
        PERFORM 1 FROM portal.fee_invoices WHERE (institution_id,id)=(me.institution_id,entry.invoice_id) FOR UPDATE;
        IF NOT EXISTS (SELECT 1 FROM portal.fee_position(entry.institution_id,entry.invoice_id) f
                       WHERE f.outstanding_paise=0) THEN RETURN 'conflict'; END IF;
        INSERT INTO portal.enrollments(institution_id,user_id,offering_id,course_id)
          SELECT o.institution_id,entry.student_user_id,o.id,o.course_id FROM portal.admission_program_offerings x
          JOIN portal.course_offerings o ON (o.institution_id,o.id)=(x.institution_id,x.offering_id)
          WHERE (x.institution_id,x.program_id)=(entry.institution_id,entry.program_id) AND o.published
          ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN RETURN 'conflict'; END IF;
      END IF;
      UPDATE portal.admissions SET stage='enrolled',activation_digest=digest,
        activation_expires_at=clock_timestamp()+interval '48 hours',updated_at=clock_timestamp()
        WHERE (institution_id,id)=(me.institution_id,target);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions',
        CASE WHEN entry.stage='enrolled' THEN 'reissue_activation' ELSE 'enroll' END,target,entry.stage,'enrolled');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE OR REPLACE FUNCTION portal.request_fee_adjustment(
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
        AND a.stage='accepted' AND adjustment_kind='refund') THEN RETURN 'conflict'; END IF;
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
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    op.execute("""CREATE OR REPLACE FUNCTION portal.request_fee_adjustment(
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
    op.execute("""CREATE OR REPLACE FUNCTION portal.admission_list()
      RETURNS TABLE(id uuid,program_id uuid,counselor_id uuid,full_name text,email text,source text,stage text,
                    stage_note text,created_at timestamptz,student_id uuid,invoice_id uuid,fees_due_paise bigint,claimed boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT a.id,a.program_id,a.counselor_id,a.full_name,
               CASE WHEN me.role<>'finance' THEN a.email END,
               a.source,a.stage,a.stage_note,a.created_at,s.id,a.invoice_id,
               a.fee_paise-coalesce((SELECT sum(p.amount_paise) FROM portal.fee_payments p
                   WHERE (p.institution_id,p.invoice_id)=(a.institution_id,a.invoice_id) AND p.status='settled'),0)::bigint,
               a.claimed_at IS NOT NULL
        FROM portal.staff_actor() me JOIN portal.admissions a USING(institution_id)
        LEFT JOIN portal.students s ON (s.institution_id,s.user_id)=(a.institution_id,a.student_user_id)
        WHERE me.role='management' OR (me.role='admissions' AND a.counselor_id=me.user_id)
          OR (me.role='finance' AND a.stage IN ('accepted','enrolled'))
        ORDER BY a.updated_at DESC,a.id DESC LIMIT 100
      $$""")
    op.execute("""CREATE OR REPLACE FUNCTION portal.record_admission_transfer(target uuid, payment uuid, proof_data bytea)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; entry portal.admissions%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='finance';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO entry FROM portal.admissions WHERE (institution_id,id)=(me.institution_id,target)
        AND student_user_id<>me.user_id FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF entry.stage<>'accepted' THEN RETURN 'conflict'; END IF;
      IF EXISTS (SELECT 1 FROM portal.fee_payments p WHERE (p.institution_id,p.invoice_id,p.id,p.proof,p.mode)
                 =(me.institution_id,entry.invoice_id,payment,proof_data,'offline')) THEN RETURN 'ok'; END IF;
      IF EXISTS (SELECT 1 FROM portal.fee_payments p WHERE (p.institution_id,p.invoice_id)=(me.institution_id,entry.invoice_id)
                   AND p.status IN ('pending','settled')) THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.fee_payments(institution_id,id,invoice_id,user_id,amount_paise,method,mode,proof)
      VALUES(me.institution_id,payment,entry.invoice_id,entry.student_user_id,entry.fee_paise,'bank_transfer','offline',proof_data)
      ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions','transfer_recorded',payment,'pending');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE OR REPLACE FUNCTION portal.complete_admission(target uuid, digest bytea)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; entry portal.admissions%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='admissions';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO entry FROM portal.admissions WHERE (institution_id,id,counselor_id)=(me.institution_id,target,me.user_id)
        FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF entry.stage NOT IN ('accepted','enrolled') OR entry.claimed_at IS NOT NULL THEN RETURN 'conflict'; END IF;
      IF entry.stage='accepted' THEN
        IF coalesce((SELECT sum(p.amount_paise) FROM portal.fee_payments p
           WHERE (p.institution_id,p.invoice_id)=(entry.institution_id,entry.invoice_id) AND p.status='settled'),0)
           <>entry.fee_paise THEN RETURN 'conflict'; END IF;
        INSERT INTO portal.enrollments(institution_id,user_id,offering_id,course_id)
          SELECT o.institution_id,entry.student_user_id,o.id,o.course_id FROM portal.admission_program_offerings x
          JOIN portal.course_offerings o ON (o.institution_id,o.id)=(x.institution_id,x.offering_id)
          WHERE (x.institution_id,x.program_id)=(entry.institution_id,entry.program_id) AND o.published
          ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN RETURN 'conflict'; END IF;
      END IF;
      UPDATE portal.admissions SET stage='enrolled',activation_digest=digest,
        activation_expires_at=clock_timestamp()+interval '48 hours',updated_at=clock_timestamp()
        WHERE (institution_id,id)=(me.institution_id,target);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions',
        CASE WHEN entry.stage='enrolled' THEN 'reissue_activation' ELSE 'enroll' END,target,entry.stage,'enrolled');
      RETURN 'ok';
    END $$""")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
