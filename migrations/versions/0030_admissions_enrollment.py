"""Add the admissions pipeline and provision the canonical Student account on enrollment."""

from alembic import op

revision = "0030_admissions_enrollment"
down_revision = "0029_staff_finance"
branch_labels = None
depends_on = None

FUNCTIONS = (
    "admission_list()", "create_admission(uuid,uuid,text,text,text,uuid)",
    "advance_admission(uuid,text,text)", "assign_admission(uuid,uuid)",
    "add_admission_document(uuid,uuid,text,bytea)", "review_admission_document(uuid,uuid,text)",
    "admission_documents(uuid)", "admission_document_file(uuid,uuid)",
    "prepare_admission_offer(uuid,text,bigint,bytea)", "accept_admission_offer(uuid,bytea,text)",
    "record_admission_transfer(uuid,uuid,bytea)", "complete_admission(uuid,bytea)",
    "claim_admission_account(uuid,bytea,text)", "set_admission_offering(uuid,uuid,boolean)",
)


def upgrade():
    op.execute("""CREATE TABLE portal.admissions (
        institution_id uuid NOT NULL, id uuid NOT NULL, counselor_id uuid NOT NULL,
        program_id uuid NOT NULL, full_name text NOT NULL CHECK(length(btrim(full_name)) BETWEEN 1 AND 180),
        email text NOT NULL CHECK(email=lower(btrim(email)) AND length(email) BETWEEN 3 AND 254),
        source text NOT NULL CHECK(length(btrim(source)) BETWEEN 1 AND 120),
        stage text NOT NULL DEFAULT 'inquiry' CHECK(stage IN (
          'inquiry','contacted','counseled','applied','documents_verified','interviewed','selected',
          'waitlisted','rejected','offered','accepted','enrolled')),
        stage_note text, created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        roll_number text, fee_paise bigint CHECK(fee_paise BETWEEN 1 AND 10000000000),
        offer_digest bytea CHECK(octet_length(offer_digest)=32), offer_expires_at timestamptz,
        activation_digest bytea CHECK(octet_length(activation_digest)=32), activation_expires_at timestamptz,
        claimed_at timestamptz, student_user_id uuid, invoice_id uuid,
        PRIMARY KEY(institution_id,id), UNIQUE(institution_id,student_user_id),
        FOREIGN KEY(institution_id,counselor_id) REFERENCES portal.memberships,
        FOREIGN KEY(institution_id,program_id) REFERENCES portal.programs,
        FOREIGN KEY(institution_id,student_user_id) REFERENCES portal.students(institution_id,user_id),
        FOREIGN KEY(institution_id,invoice_id,student_user_id) REFERENCES portal.fee_invoices(institution_id,id,user_id),
        CHECK ((student_user_id IS NULL)=(invoice_id IS NULL)),
        CHECK ((stage IN ('accepted','enrolled'))=(student_user_id IS NOT NULL))
    )""")
    op.execute("""CREATE UNIQUE INDEX admissions_open_email ON portal.admissions(institution_id,email)
                  WHERE stage NOT IN ('rejected','enrolled')""")
    op.execute("""CREATE TABLE portal.admission_documents (
        institution_id uuid NOT NULL, admission_id uuid NOT NULL, id uuid NOT NULL,
        kind text NOT NULL CHECK(kind IN ('identity','prior_marksheet')),
        data bytea NOT NULL CHECK(octet_length(data) BETWEEN 8 AND 5242880),
        state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','verified','rejected')),
        created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        PRIMARY KEY(institution_id,admission_id,id),
        FOREIGN KEY(institution_id,admission_id) REFERENCES portal.admissions
    )""")
    op.execute("""CREATE UNIQUE INDEX admission_active_document ON portal.admission_documents(institution_id,admission_id,kind)
                  WHERE state<>'rejected'""")
    op.execute("""CREATE TABLE portal.admission_program_offerings (
        institution_id uuid NOT NULL, program_id uuid NOT NULL, offering_id uuid NOT NULL,
        PRIMARY KEY(institution_id,program_id,offering_id),
        FOREIGN KEY(institution_id,program_id) REFERENCES portal.programs,
        FOREIGN KEY(institution_id,offering_id) REFERENCES portal.course_offerings
    )""")
    for table in ("admissions", "admission_documents", "admission_program_offerings"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
    management_functions()
    documents_functions()
    enrollment_functions()
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def management_functions():
    op.execute("""CREATE FUNCTION portal.admission_list()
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
    op.execute("""CREATE FUNCTION portal.create_admission(
      target uuid, program uuid, applicant text, contact text, channel text, counselor uuid)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; assigned uuid; entry portal.admissions%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role IN ('admissions','management');
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      assigned := coalesce(counselor,me.user_id);
      IF me.role='admissions' AND assigned<>me.user_id THEN RETURN 'missing'; END IF;
      IF NOT EXISTS (SELECT 1 FROM portal.programs p WHERE (p.institution_id,p.id)=(me.institution_id,program))
        OR NOT EXISTS (SELECT 1 FROM portal.staff_role_bindings b JOIN portal.staff_profiles p USING(institution_id,user_id)
          JOIN portal.memberships m USING(institution_id,user_id) JOIN portal.users u ON u.id=b.user_id
          WHERE (b.institution_id,b.user_id)=(me.institution_id,assigned) AND b.role='admissions'
            AND b.active AND p.active AND m.active AND u.active)
      THEN RETURN 'missing'; END IF;
      INSERT INTO portal.admissions(institution_id,id,counselor_id,program_id,full_name,email,source)
        VALUES(me.institution_id,target,assigned,program,applicant,contact,channel) ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN
        SELECT * INTO entry FROM portal.admissions WHERE (institution_id,id)=(me.institution_id,target);
        IF FOUND AND (entry.counselor_id,entry.program_id,entry.full_name,entry.email,entry.source)
            =(assigned,program,applicant,contact,channel) THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions','create',target,'inquiry');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.assign_admission(target uuid, counselor uuid)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; entry portal.admissions%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF NOT EXISTS (SELECT 1 FROM portal.staff_role_bindings b JOIN portal.staff_profiles p USING(institution_id,user_id)
          JOIN portal.memberships m USING(institution_id,user_id) JOIN portal.users u ON u.id=b.user_id
          WHERE (b.institution_id,b.user_id)=(me.institution_id,counselor) AND b.role='admissions'
            AND b.active AND p.active AND m.active AND u.active) THEN RETURN 'missing'; END IF;
      SELECT * INTO entry FROM portal.admissions WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF entry.stage IN ('rejected','enrolled') THEN RETURN 'conflict'; END IF;
      IF entry.counselor_id=counselor THEN RETURN 'ok'; END IF;
      UPDATE portal.admissions SET counselor_id=counselor,updated_at=statement_timestamp()
        WHERE (institution_id,id)=(me.institution_id,target);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions','assign',target,entry.counselor_id::text,counselor::text);
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.advance_admission(target uuid, next_stage text, note text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; entry portal.admissions%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role IN ('admissions','management');
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO entry FROM portal.admissions
        WHERE (institution_id,id)=(me.institution_id,target) AND (me.role='management' OR counselor_id=me.user_id)
        FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF entry.stage=next_stage AND entry.stage_note IS NOT DISTINCT FROM note THEN RETURN 'ok'; END IF;
      IF NOT (
        (me.role='admissions' AND (entry.stage,next_stage) IN (
           ('inquiry','contacted'),('contacted','counseled'),('counseled','applied'),
           ('applied','documents_verified'),('documents_verified','interviewed')))
        OR (me.role='management' AND entry.counselor_id<>me.user_id
            AND entry.stage IN ('interviewed','waitlisted') AND next_stage IN ('selected','waitlisted','rejected'))
      ) THEN RETURN 'conflict'; END IF;
      IF next_stage='documents_verified' AND (SELECT count(DISTINCT d.kind) FROM portal.admission_documents d
        WHERE (d.institution_id,d.admission_id)=(me.institution_id,target) AND d.state='verified')<>2
      THEN RETURN 'conflict'; END IF;
      UPDATE portal.admissions SET stage=next_stage,stage_note=note,updated_at=statement_timestamp()
        WHERE (institution_id,id)=(me.institution_id,target);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions','transition',target,entry.stage,next_stage);
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.set_admission_offering(program uuid, offering uuid, enabled boolean)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; changed boolean;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='academic_coordinator';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF NOT EXISTS (SELECT 1 FROM portal.programs p WHERE (p.institution_id,p.id)=(me.institution_id,program))
        OR NOT EXISTS (
          SELECT 1 FROM portal.course_offerings o JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
          JOIN portal.staff_department_scope x ON (x.institution_id,x.department_id)=(c.institution_id,c.department_id)
          WHERE (o.institution_id,o.id,x.user_id,x.binding_id)=(me.institution_id,offering,me.user_id,me.binding_id)
            AND (o.published OR NOT enabled)
        ) THEN RETURN 'missing'; END IF;
      IF enabled THEN
        INSERT INTO portal.admission_program_offerings VALUES(me.institution_id,program,offering) ON CONFLICT DO NOTHING;
      ELSE
        DELETE FROM portal.admission_program_offerings
          WHERE (institution_id,program_id,offering_id)=(me.institution_id,program,offering);
      END IF;
      changed := FOUND;
      IF changed THEN
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions','program_offering',offering,
               CASE WHEN enabled THEN 'enabled' ELSE 'disabled' END);
      END IF;
      RETURN 'ok';
    END $$""")


def documents_functions():
    op.execute("""CREATE FUNCTION portal.admission_documents(target uuid)
      RETURNS TABLE(id uuid,kind text,state text,created_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT d.id,d.kind,d.state,d.created_at
      FROM portal.staff_actor() me JOIN portal.admissions a USING(institution_id)
      JOIN portal.admission_documents d ON (d.institution_id,d.admission_id)=(a.institution_id,a.id)
      WHERE a.id=target AND (me.role='management' OR (me.role='admissions' AND me.user_id=a.counselor_id))
      ORDER BY d.created_at DESC,d.id
      $$""")
    op.execute("""CREATE FUNCTION portal.admission_document_file(target uuid, document uuid)
      RETURNS TABLE(data bytea) LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      WITH document_access AS (
        SELECT me.institution_id,me.user_id,me.binding_id,me.role,d.id,d.data
        FROM portal.staff_actor() me JOIN portal.admissions a USING(institution_id)
        JOIN portal.admission_documents d ON (d.institution_id,d.admission_id)=(a.institution_id,a.id)
        WHERE a.id=target AND d.id=document
          AND (me.role='management' OR (me.role='admissions' AND me.user_id=a.counselor_id))
      ), audit AS (
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id)
        SELECT institution_id,user_id,binding_id,role,'admissions','document_download',id FROM document_access
        RETURNING record_id
      ) SELECT d.data FROM document_access d JOIN audit a ON a.record_id=d.id
      $$""")
    op.execute("""CREATE FUNCTION portal.add_admission_document(target uuid, document uuid, category text, payload bytea)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; current_stage text;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='admissions';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT stage INTO current_stage FROM portal.admissions
        WHERE (institution_id,id,counselor_id)=(me.institution_id,target,me.user_id) FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF current_stage<>'applied' THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.admission_documents(institution_id,admission_id,id,kind,data)
        VALUES(me.institution_id,target,document,category,payload) ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN
        IF EXISTS(SELECT 1 FROM portal.admission_documents d WHERE
          (d.institution_id,d.admission_id,d.id,d.kind,d.data)=(me.institution_id,target,document,category,payload))
        THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions','document_upload',document,'pending');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.review_admission_document(target uuid, document uuid, verdict text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; current_stage text; previous text;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='admissions';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT stage INTO current_stage FROM portal.admissions
        WHERE (institution_id,id,counselor_id)=(me.institution_id,target,me.user_id) FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF current_stage<>'applied' OR verdict NOT IN ('verified','rejected') THEN RETURN 'conflict'; END IF;
      SELECT state INTO previous FROM portal.admission_documents
        WHERE (institution_id,admission_id,id)=(me.institution_id,target,document) FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF previous=verdict THEN RETURN 'ok'; END IF;
      IF previous<>'pending' THEN RETURN 'conflict'; END IF;
      UPDATE portal.admission_documents SET state=verdict
        WHERE (institution_id,admission_id,id)=(me.institution_id,target,document);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions','document_review',document,previous,verdict);
      RETURN 'ok';
    END $$""")


def enrollment_functions():
    op.execute("""CREATE FUNCTION portal.prepare_admission_offer(target uuid, roll text, amount bigint, digest bytea)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; prior text;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='admissions';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT stage INTO prior FROM portal.admissions
        WHERE (institution_id,id,counselor_id)=(me.institution_id,target,me.user_id) FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF prior NOT IN ('selected','offered') THEN RETURN 'conflict'; END IF;
      UPDATE portal.admissions SET stage='offered',roll_number=roll,fee_paise=amount,offer_digest=digest,
        offer_expires_at=statement_timestamp()+interval '48 hours',updated_at=statement_timestamp()
        WHERE (institution_id,id)=(me.institution_id,target);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions','offer',target,prior,'offered');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.accept_admission_offer(target uuid, digest bytea, placeholder_hash text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE entry portal.admissions%ROWTYPE; account uuid; invoice uuid;
    BEGIN
      SELECT a.* INTO entry FROM portal.admissions a JOIN portal.institutions i ON i.id=a.institution_id
        WHERE a.id=target AND a.offer_digest=digest AND a.offer_expires_at>clock_timestamp()
          AND a.stage='offered' AND i.active FOR UPDATE OF a;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF entry.email=lower(entry.roll_number) OR EXISTS (SELECT 1 FROM portal.student_logins l
          WHERE l.institution_id=entry.institution_id AND l.identifier IN (entry.email,lower(entry.roll_number)))
       THEN RETURN 'conflict'; END IF;
      BEGIN
        INSERT INTO portal.users(password_hash) VALUES(placeholder_hash) RETURNING id INTO account;
        INSERT INTO portal.memberships(institution_id,user_id,active) VALUES(entry.institution_id,account,false);
        INSERT INTO portal.students(institution_id,user_id,program_id,roll_number,full_name,semester,email)
          VALUES(entry.institution_id,account,entry.program_id,entry.roll_number,entry.full_name,1,entry.email);
        INSERT INTO portal.student_logins(institution_id,user_id,identifier)
          VALUES(entry.institution_id,account,entry.email),(entry.institution_id,account,lower(entry.roll_number));
        INSERT INTO portal.fee_invoices(institution_id,user_id,reference,description,due_on,amount_paise)
          VALUES(entry.institution_id,account,'ADM-'||entry.id,'Admission fee',current_date+14,entry.fee_paise)
          RETURNING id INTO invoice;
        UPDATE portal.admissions SET stage='accepted',student_user_id=account,invoice_id=invoice,
            offer_digest=NULL,offer_expires_at=NULL,updated_at=clock_timestamp()
          WHERE (institution_id,id)=(entry.institution_id,entry.id);
      EXCEPTION WHEN unique_violation THEN RETURN 'conflict';
      END;
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.record_admission_transfer(target uuid, payment uuid, proof_data bytea)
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
    op.execute("""CREATE FUNCTION portal.complete_admission(target uuid, digest bytea)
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
    op.execute("""CREATE FUNCTION portal.claim_admission_account(target uuid, digest bytea, new_hash text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE entry portal.admissions%ROWTYPE;
    BEGIN
      SELECT a.* INTO entry FROM portal.admissions a JOIN portal.institutions i ON i.id=a.institution_id
        WHERE a.id=target AND a.activation_digest=digest AND a.activation_expires_at>clock_timestamp()
          AND a.stage='enrolled' AND a.claimed_at IS NULL AND i.active FOR UPDATE OF a;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF new_hash IS NULL THEN RETURN 'ok'; END IF;
      UPDATE portal.users SET password_hash=new_hash WHERE id=entry.student_user_id;
      UPDATE portal.memberships SET active=true WHERE (institution_id,user_id)=(entry.institution_id,entry.student_user_id);
      UPDATE portal.admissions SET activation_digest=NULL,activation_expires_at=NULL,claimed_at=clock_timestamp(),
        updated_at=clock_timestamp() WHERE (institution_id,id)=(entry.institution_id,entry.id);
      RETURN 'ok';
    END $$""")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM portal.admissions)
      THEN RAISE EXCEPTION 'Preserve the admissions and enrollment history before downgrading'; END IF; END $$""")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    for table in ("admission_program_offerings", "admission_documents", "admissions"):
        op.execute(f"DROP TABLE portal.{table}")
