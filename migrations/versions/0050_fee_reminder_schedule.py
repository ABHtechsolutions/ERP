"""Schedule opt-in portal fee reminders using settled shared invoice balances."""

from alembic import op

revision = "0050_fee_reminder_schedule"
down_revision = "0049_bulk_finance"
branch_labels = None
depends_on = None

APP = ("fee_reminder_policy()", "set_fee_reminder_policy(boolean)")
WORKER = "deliver_scheduled_fee_reminders()"


def upgrade():
    op.execute("""CREATE TABLE portal.fee_reminder_settings (
      institution_id uuid PRIMARY KEY REFERENCES portal.institutions, enabled boolean NOT NULL
    )""")
    op.execute("ALTER TABLE portal.fee_reminder_settings ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE FUNCTION portal.fee_reminder_policy() RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT coalesce(p.enabled,false) FROM portal.staff_actor() me
      LEFT JOIN portal.fee_reminder_settings p USING(institution_id) WHERE me.role IN ('finance','management')
    $$""")
    op.execute("""CREATE FUNCTION portal.set_fee_reminder_policy(enabled_value boolean) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      INSERT INTO portal.fee_reminder_settings VALUES(me.institution_id,enabled_value)
        ON CONFLICT(institution_id) DO UPDATE SET enabled=EXCLUDED.enabled
        WHERE fee_reminder_settings.enabled IS DISTINCT FROM EXCLUDED.enabled;
      IF FOUND THEN
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'finance','fee_reminder_policy',
          me.institution_id,enabled_value::text);
      END IF;
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.deliver_scheduled_fee_reminders() RETURNS bigint
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE bill record; delivered bigint := 0;
    BEGIN
      FOR bill IN (
        SELECT f.institution_id,f.user_id,f.id,event.key FROM portal.fee_reminder_settings policy
        JOIN portal.institutions i ON i.id=policy.institution_id
        JOIN portal.fee_invoices f ON f.institution_id=i.id
        JOIN portal.memberships m ON (m.institution_id,m.user_id)=(f.institution_id,f.user_id)
        JOIN portal.users u ON u.id=m.user_id
        LEFT JOIN portal.academic_settings cfg ON cfg.institution_id=i.id
        CROSS JOIN LATERAL (
          SELECT (statement_timestamp() AT TIME ZONE coalesce(cfg.timezone,'UTC'))::date AS local_day
        ) clock
        CROSS JOIN LATERAL (SELECT md5('fee-reminder:'||f.id::text||':'||clock.local_day::text)::uuid AS key) event
        CROSS JOIN LATERAL portal.fee_position(f.institution_id,f.id) position
        WHERE policy.enabled AND i.active AND m.active AND u.active AND position.outstanding_paise>0
          AND f.due_on<clock.local_day AND mod(clock.local_day-f.due_on-1,7)=0
          AND NOT EXISTS (SELECT 1 FROM portal.notifications n
            WHERE (n.institution_id,n.user_id,n.event_key)=(f.institution_id,f.user_id,event.key))
        ORDER BY f.institution_id,f.id LIMIT 500 FOR UPDATE OF f SKIP LOCKED
      ) LOOP
        IF (SELECT outstanding_paise FROM portal.fee_position(bill.institution_id,bill.id))>0 THEN
          INSERT INTO portal.notifications(institution_id,user_id,event_key,kind,record_id)
          VALUES(bill.institution_id,bill.user_id,bill.key,'fee_due',bill.id) ON CONFLICT DO NOTHING;
          IF FOUND THEN delivered := delivered+1; END IF;
        END IF;
      END LOOP;
      RETURN delivered;
    END
    $$""")
    for function in (*APP, WORKER):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
    for function in APP:
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.fee_reminder_settings)
      THEN RAISE EXCEPTION 'Preserve configured fee reminder settings before downgrading'; END IF; END $$""")
    for function in (*APP, WORKER):
        op.execute(f"DROP FUNCTION portal.{function}")
    op.execute("DROP TABLE portal.fee_reminder_settings")
