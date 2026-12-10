"""Queue fee email only with Student consent, institution policy and current debt."""

from alembic import op

revision = "0085_external_fee_reminders"
down_revision = "0084_department_notices"
branch_labels = None
depends_on = None

APP = ("external_fee_policy()", "set_external_fee_policy(boolean,integer)", "student_fee_email_consent()",
       "set_student_fee_email_consent(boolean)", "external_fee_delivery_report()")
WORKER = ("queue_external_fee_reminders()", "next_external_fee_reminder(boolean)", "finish_external_fee_reminder(uuid,uuid,boolean)")


def upgrade():
    op.execute("""ALTER TABLE portal.fee_reminder_settings
        ADD COLUMN email_enabled boolean NOT NULL DEFAULT false,
        ADD COLUMN email_interval_days integer NOT NULL DEFAULT 7 CHECK(email_interval_days BETWEEN 1 AND 365);
      CREATE TABLE portal.fee_email_consents (
        institution_id uuid NOT NULL,user_id uuid NOT NULL,enabled boolean NOT NULL,updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(institution_id,user_id),FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id)
      );
      CREATE TABLE portal.fee_email_deliveries (
        institution_id uuid NOT NULL,id uuid NOT NULL DEFAULT gen_random_uuid(),invoice_id uuid NOT NULL,user_id uuid NOT NULL,
        queued_on date NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),delivered_at timestamptz,
        attempts integer NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 5),
        retry_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(institution_id,id),UNIQUE(institution_id,invoice_id,queued_on),
        FOREIGN KEY(institution_id,invoice_id,user_id) REFERENCES portal.fee_invoices(institution_id,id,user_id)
      );
      CREATE UNIQUE INDEX one_pending_fee_email ON portal.fee_email_deliveries(institution_id,invoice_id)
        WHERE delivered_at IS NULL AND attempts<5;
      ALTER TABLE portal.fee_email_consents ENABLE ROW LEVEL SECURITY;
      ALTER TABLE portal.fee_email_deliveries ENABLE ROW LEVEL SECURITY;
    """)
    op.execute("""CREATE FUNCTION portal.external_fee_policy() RETURNS TABLE(enabled boolean,interval_days integer)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT coalesce(p.email_enabled,false),coalesce(p.email_interval_days,7)
      FROM portal.staff_actor() me LEFT JOIN portal.fee_reminder_settings p USING(institution_id)
      WHERE me.role IN ('management','finance')
    $$""")
    op.execute("""CREATE FUNCTION portal.set_external_fee_policy(enabled boolean,interval_days integer) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record; previous record;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        PERFORM 1 FROM portal.institutions WHERE id=me.institution_id FOR UPDATE;
        SELECT * INTO previous FROM portal.external_fee_policy();
        IF (enabled,interval_days)=(previous.enabled,previous.interval_days) THEN RETURN 'ok'; END IF;
        INSERT INTO portal.fee_reminder_settings(institution_id,enabled,email_enabled,email_interval_days)
        VALUES(me.institution_id,false,enabled,interval_days)
        ON CONFLICT(institution_id) DO UPDATE SET email_enabled=excluded.email_enabled,email_interval_days=excluded.email_interval_days;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'finance','email_reminder_policy',me.institution_id,
          to_jsonb(previous)::text,jsonb_build_object('enabled',enabled,'interval_days',interval_days)::text);
        RETURN 'ok';
      END $$""")
    op.execute("""CREATE FUNCTION portal.student_fee_email_consent() RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT coalesce(c.enabled,false) FROM portal.students s LEFT JOIN portal.fee_email_consents c USING(institution_id,user_id)
      WHERE (s.institution_id,s.user_id)=(nullif(current_setting('portal.institution_id',true),'')::uuid,
        nullif(current_setting('portal.user_id',true),'')::uuid)
    $$""")
    op.execute("""CREATE FUNCTION portal.set_student_fee_email_consent(enabled boolean) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE campus uuid:=nullif(current_setting('portal.institution_id',true),'')::uuid;
              learner uuid:=nullif(current_setting('portal.user_id',true),'')::uuid;
      BEGIN
        PERFORM 1 FROM portal.students WHERE (institution_id,user_id)=(campus,learner) FOR UPDATE;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        INSERT INTO portal.fee_email_consents(institution_id,user_id,enabled) VALUES(campus,learner,enabled)
        ON CONFLICT(institution_id,user_id) DO UPDATE SET enabled=excluded.enabled,updated_at=clock_timestamp();
        RETURN 'ok';
      END $$""")
    op.execute("""CREATE FUNCTION portal.queue_external_fee_reminders() RETURNS bigint
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE total bigint;
      BEGIN
        PERFORM pg_advisory_xact_lock(410085);
        INSERT INTO portal.fee_email_deliveries(institution_id,invoice_id,user_id,queued_on)
        SELECT i.institution_id,i.id,i.user_id,today.local_day
        FROM portal.fee_invoices i
        JOIN portal.institutions campus ON campus.id=i.institution_id AND campus.active
        JOIN portal.fee_reminder_settings p ON p.institution_id=i.institution_id AND p.email_enabled
        JOIN portal.fee_email_consents c ON (c.institution_id,c.user_id)=(i.institution_id,i.user_id) AND c.enabled
        JOIN portal.students s ON (s.institution_id,s.user_id)=(i.institution_id,i.user_id)
        JOIN portal.memberships m ON (m.institution_id,m.user_id)=(i.institution_id,i.user_id) AND m.active
        JOIN portal.users u ON u.id=i.user_id AND u.active
        LEFT JOIN portal.academic_settings a ON a.institution_id=i.institution_id
        CROSS JOIN LATERAL (SELECT (statement_timestamp() AT TIME ZONE coalesce(a.timezone,'UTC'))::date AS local_day) today
        CROSS JOIN LATERAL portal.fee_position(i.institution_id,i.id) f
        WHERE i.due_on<today.local_day AND f.outstanding_paise>0 AND s.email IS NOT NULL
          AND NOT EXISTS(SELECT 1 FROM portal.fee_email_deliveries old
            WHERE (old.institution_id,old.invoice_id)=(i.institution_id,i.id)
              AND old.queued_on>today.local_day-p.email_interval_days)
        ON CONFLICT DO NOTHING;
        GET DIAGNOSTICS total=ROW_COUNT;
        RETURN total;
      END $$""")
    op.execute("""CREATE FUNCTION portal.next_external_fee_reminder(synthetic boolean)
      RETURNS TABLE(campus uuid,event_id uuid,destination text)
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT d.institution_id,d.id,s.email
      FROM portal.fee_email_deliveries d JOIN portal.institutions i ON i.id=d.institution_id AND i.active
      JOIN portal.fee_reminder_settings p ON p.institution_id=d.institution_id AND p.email_enabled
      JOIN portal.fee_email_consents c ON (c.institution_id,c.user_id)=(d.institution_id,d.user_id) AND c.enabled
      JOIN portal.students s ON (s.institution_id,s.user_id)=(d.institution_id,d.user_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(d.institution_id,d.user_id) AND m.active
      JOIN portal.users u ON u.id=d.user_id AND u.active
      CROSS JOIN LATERAL portal.fee_position(d.institution_id,d.invoice_id) balance
      WHERE d.delivered_at IS NULL AND d.attempts<5 AND d.retry_at<=statement_timestamp()
        AND balance.outstanding_paise>0 AND s.email IS NOT NULL
        AND (synthetic AND s.email~* '[.](test|example|invalid)$' OR NOT synthetic AND NOT i.demo_only)
      ORDER BY d.retry_at,d.id LIMIT 1 FOR UPDATE OF d SKIP LOCKED
    $$""")
    op.execute("""CREATE FUNCTION portal.finish_external_fee_reminder(campus uuid,event_id uuid,success boolean)
      RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      UPDATE portal.fee_email_deliveries d SET attempts=d.attempts+1,
        delivered_at=CASE WHEN success THEN clock_timestamp() END,retry_at=clock_timestamp()+interval '15 minutes'
      WHERE (d.institution_id,d.id)=(campus,event_id) AND d.delivered_at IS NULL AND d.attempts<5
    $$""")
    op.execute("""CREATE FUNCTION portal.external_fee_delivery_report()
      RETURNS TABLE(id uuid,invoice_id uuid,reference text,queued_on date,delivered_at timestamptz,attempts integer)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT d.id,d.invoice_id,i.reference,d.queued_on,d.delivered_at,d.attempts
      FROM portal.staff_actor() me JOIN portal.fee_email_deliveries d USING(institution_id)
      JOIN portal.fee_invoices i ON (i.institution_id,i.id)=(d.institution_id,d.invoice_id)
      WHERE me.role IN ('finance','management') ORDER BY d.created_at DESC,d.id LIMIT 100
    $$""")
    for signature in (*APP, *WORKER):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
    for signature in APP:
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS(SELECT 1 FROM portal.fee_email_consents) OR EXISTS(SELECT 1 FROM portal.fee_email_deliveries)
      THEN RAISE EXCEPTION 'Preserve consent and delivery history before downgrading'; END IF;
    END $$""")
    for signature in reversed((*APP, *WORKER)):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP TABLE portal.fee_email_deliveries,portal.fee_email_consents")
    op.execute("ALTER TABLE portal.fee_reminder_settings DROP COLUMN email_enabled,DROP COLUMN email_interval_days")
