"""Student scholarship applications connected to the existing two-person fee ledger."""
from alembic import op
revision="0093_scholarship_applications"
down_revision="0092_mentor_appointments"
branch_labels=None
depends_on=None

def upgrade():
    op.execute("""CREATE TABLE portal.scholarship_schemes(
      institution_id uuid NOT NULL,id uuid NOT NULL,title text NOT NULL CHECK(length(btrim(title)) BETWEEN 1 AND 180),
      requirements text NOT NULL CHECK(length(btrim(requirements)) BETWEEN 1 AND 4000),
      amount_paise bigint NOT NULL CHECK(amount_paise BETWEEN 1 AND 10000000000),
      closes_at timestamptz NOT NULL,created_by uuid NOT NULL,PRIMARY KEY(institution_id,id),
      FOREIGN KEY(institution_id,created_by) REFERENCES portal.memberships);
      CREATE TABLE portal.scholarship_applications(
      institution_id uuid NOT NULL,id uuid NOT NULL,scheme_id uuid NOT NULL,user_id uuid NOT NULL,
      invoice_id uuid NOT NULL,document_id uuid NOT NULL,statement text NOT NULL CHECK(length(btrim(statement)) BETWEEN 5 AND 2000),
      status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','proposed','rejected')),
      submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),reviewer uuid,note text,
      PRIMARY KEY(institution_id,id),UNIQUE(institution_id,scheme_id,user_id),
      FOREIGN KEY(institution_id,scheme_id) REFERENCES portal.scholarship_schemes,
      FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id),
      FOREIGN KEY(institution_id,invoice_id,user_id) REFERENCES portal.fee_invoices(institution_id,id,user_id),
      FOREIGN KEY(institution_id,document_id) REFERENCES portal.student_documents,
      CHECK(reviewer IS NULL OR reviewer<>user_id));
      ALTER TABLE portal.scholarship_schemes ENABLE ROW LEVEL SECURITY;
      ALTER TABLE portal.scholarship_applications ENABLE ROW LEVEL SECURITY;
      GRANT SELECT ON portal.scholarship_schemes,portal.scholarship_applications TO portal_app;
      CREATE POLICY scheme_institution ON portal.scholarship_schemes FOR SELECT TO portal_app USING(
        institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid);
      CREATE POLICY own_scholarship ON portal.scholarship_applications FOR SELECT TO portal_app USING(
        institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid AND user_id=nullif(current_setting('portal.user_id',true),'')::uuid);
      CREATE FUNCTION portal.publish_scholarship(target uuid,title text,requirements text,amount bigint,deadline timestamptz) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record;prior portal.scholarship_schemes%ROWTYPE;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='finance';
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF deadline<=clock_timestamp() THEN RETURN 'invalid'; END IF;
        INSERT INTO portal.scholarship_schemes VALUES(me.institution_id,target,title,requirements,amount,deadline,me.user_id) ON CONFLICT DO NOTHING;
        IF FOUND THEN RETURN 'ok'; END IF;
        SELECT * INTO prior FROM portal.scholarship_schemes WHERE (institution_id,id)=(me.institution_id,target);
        IF (prior.title,prior.requirements,prior.amount_paise,prior.closes_at,prior.created_by)=(title,requirements,amount,deadline,me.user_id) THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END $$;
      CREATE FUNCTION portal.apply_scholarship(operation uuid,scheme uuid,bill uuid,proof uuid,statement text) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE campus uuid:=nullif(current_setting('portal.institution_id',true),'')::uuid;
      actor uuid:=nullif(current_setting('portal.user_id',true),'')::uuid;
      prior portal.scholarship_applications%ROWTYPE;
      BEGIN
        IF NOT EXISTS(SELECT 1 FROM portal.scholarship_schemes WHERE (institution_id,id)=(campus,scheme) AND closes_at>clock_timestamp())
          OR NOT EXISTS(SELECT 1 FROM portal.fee_invoices WHERE (institution_id,id,user_id)=(campus,bill,actor))
          OR NOT EXISTS(SELECT 1 FROM portal.student_documents WHERE (institution_id,id,user_id)=(campus,proof,actor) AND status='verified' AND attachment IS NOT NULL)
          THEN RETURN 'missing'; END IF;
        INSERT INTO portal.scholarship_applications(institution_id,id,scheme_id,user_id,invoice_id,document_id,statement)
          VALUES(campus,operation,scheme,actor,bill,proof,statement) ON CONFLICT DO NOTHING;
        IF FOUND THEN RETURN 'ok'; END IF;
        SELECT * INTO prior FROM portal.scholarship_applications WHERE (institution_id,id)=(campus,operation);
        IF (prior.scheme_id,prior.user_id,prior.invoice_id,prior.document_id,prior.statement)=(scheme,actor,bill,proof,statement) THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END $$;
      CREATE FUNCTION portal.scholarship_queue() RETURNS SETOF portal.scholarship_applications
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT a.* FROM portal.staff_actor() me JOIN portal.scholarship_applications a USING(institution_id)
        WHERE me.role='finance' AND me.user_id<>a.user_id ORDER BY a.submitted_at,a.id LIMIT 200
      $$;
      CREATE FUNCTION portal.review_scholarship(target uuid,propose boolean,reason text) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record;a portal.scholarship_applications%ROWTYPE;amount bigint;result text;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='finance';
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        SELECT * INTO a FROM portal.scholarship_applications WHERE (institution_id,id)=(me.institution_id,target) AND user_id<>me.user_id FOR UPDATE;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF a.status<>'pending' THEN
          IF a.reviewer=me.user_id AND a.note=reason AND a.status=(CASE WHEN propose THEN 'proposed' ELSE 'rejected' END) THEN RETURN 'ok'; END IF;
          RETURN 'conflict';
        END IF;
        IF propose THEN
          SELECT amount_paise INTO amount FROM portal.scholarship_schemes WHERE (institution_id,id)=(a.institution_id,a.scheme_id);
          result:=portal.request_fee_adjustment(a.id,a.invoice_id,NULL,'scholarship',amount,reason);
          IF result<>'ok' THEN RETURN result; END IF;
        END IF;
        UPDATE portal.scholarship_applications SET status=CASE WHEN propose THEN 'proposed' ELSE 'rejected' END,
          reviewer=me.user_id,note=reason WHERE (institution_id,id)=(a.institution_id,a.id);
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
          VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'finance','scholarship_review',a.id,'pending',CASE WHEN propose THEN 'proposed' ELSE 'rejected' END);
        RETURN 'ok';
      END $$;
    """)
    op.execute("""CREATE FUNCTION portal.own_scholarship_outcomes() RETURNS TABLE(id uuid,status text,reason text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT a.id,f.status,f.decision_reason FROM portal.scholarship_applications a
          LEFT JOIN portal.fee_adjustments f ON (f.institution_id,f.id)=(a.institution_id,a.id)
        WHERE a.institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid
          AND a.user_id=nullif(current_setting('portal.user_id',true),'')::uuid
      $$;
      REVOKE ALL ON FUNCTION portal.own_scholarship_outcomes() FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION portal.own_scholarship_outcomes() TO portal_app;
    """)
    for fn in ('publish_scholarship(uuid,text,text,bigint,timestamptz)','apply_scholarship(uuid,uuid,uuid,uuid,text)',
      'scholarship_queue()','review_scholarship(uuid,boolean,text)'):
        op.execute(f'REVOKE ALL ON FUNCTION portal.{fn} FROM PUBLIC')
        op.execute(f'GRANT EXECUTE ON FUNCTION portal.{fn} TO portal_app')

def downgrade():
    raise RuntimeError('Preserve scholarship and financial history; use a forward migration')
