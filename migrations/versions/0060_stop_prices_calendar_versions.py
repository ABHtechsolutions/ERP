"""Add stop-specific transport rates and stable calendar revisions."""

from alembic import op

revision = "0060_stop_prices_calendar"
down_revision = "0059_staff_policy_rules"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.transport_stop_prices (
      institution_id uuid NOT NULL, resource_id uuid NOT NULL, stop text NOT NULL,
      fee_paise bigint NOT NULL CHECK(fee_paise BETWEEN 0 AND 10000000000),
      PRIMARY KEY(institution_id,resource_id,stop),
      FOREIGN KEY(institution_id,resource_id) REFERENCES portal.logistics_resources
    )""")
    op.execute("ALTER TABLE portal.transport_stop_prices ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE FUNCTION portal.transport_stop_prices_for(resource uuid)
      RETURNS TABLE(stop text,fee_paise bigint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT p.stop,p.fee_paise FROM portal.staff_actor() a JOIN portal.logistics_resources r USING(institution_id)
      JOIN portal.transport_stop_prices p ON (p.institution_id,p.resource_id)=(r.institution_id,r.id)
      WHERE r.id=resource AND r.kind='transport' AND p.stop=ANY(r.stops) AND a.role IN ('management','hostel_transport')
      ORDER BY p.stop
    $$""")
    op.execute("""CREATE FUNCTION portal.set_transport_stop_price(resource uuid,pickup text,price bigint)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE actor record; previous bigint;
    BEGIN
      SELECT * INTO actor FROM portal.staff_actor() WHERE role='management';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM 1 FROM portal.logistics_resources r WHERE (r.institution_id,r.id)=(actor.institution_id,resource)
        AND r.kind='transport' AND pickup=ANY(r.stops) FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT p.fee_paise INTO previous FROM portal.transport_stop_prices p
        WHERE (p.institution_id,p.resource_id,p.stop)=(actor.institution_id,resource,pickup);
      IF previous IS NOT DISTINCT FROM price THEN RETURN 'ok'; END IF;
      IF price IS NULL THEN
        DELETE FROM portal.transport_stop_prices p
        WHERE (p.institution_id,p.resource_id,p.stop)=(actor.institution_id,resource,pickup);
      ELSE
        INSERT INTO portal.transport_stop_prices VALUES(actor.institution_id,resource,pickup,price)
          ON CONFLICT(institution_id,resource_id,stop) DO UPDATE SET fee_paise=EXCLUDED.fee_paise;
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
      VALUES(actor.institution_id,actor.user_id,actor.binding_id,actor.role,'hostel_transport','set_stop_price',
        resource,previous::text,price::text);
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.remove_retired_stop_prices() RETURNS trigger
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    BEGIN
      DELETE FROM portal.transport_stop_prices p WHERE (p.institution_id,p.resource_id)=(NEW.institution_id,NEW.id)
        AND NOT(p.stop=ANY(NEW.stops));
      RETURN NEW;
    END $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.remove_retired_stop_prices() FROM PUBLIC")
    op.execute("""CREATE TRIGGER remove_retired_stop_prices AFTER UPDATE OF stops ON portal.logistics_resources
      FOR EACH ROW EXECUTE FUNCTION portal.remove_retired_stop_prices()""")
    op.execute("""ALTER TABLE portal.admission_interviews
      ADD COLUMN calendar_sequence integer NOT NULL DEFAULT 0,
      ADD COLUMN calendar_updated_at timestamptz NOT NULL DEFAULT statement_timestamp()""")
    op.execute("""CREATE FUNCTION portal.bump_interview_calendar() RETURNS trigger
      LANGUAGE plpgsql SET search_path=pg_catalog AS $$
    BEGIN
      IF ROW(NEW.starts_at,NEW.ends_at,NEW.location) IS DISTINCT FROM ROW(OLD.starts_at,OLD.ends_at,OLD.location) THEN
        NEW.calendar_sequence:=OLD.calendar_sequence+1;
        NEW.calendar_updated_at:=clock_timestamp();
      END IF;
      RETURN NEW;
    END $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.bump_interview_calendar() FROM PUBLIC")
    op.execute("""CREATE TRIGGER bump_interview_calendar BEFORE UPDATE ON portal.admission_interviews
      FOR EACH ROW EXECUTE FUNCTION portal.bump_interview_calendar()""")
    op.execute("""CREATE FUNCTION portal.admission_interview_calendar(target uuid)
      RETURNS TABLE(starts_at timestamptz,ends_at timestamptz,location text,sequence integer,updated_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT i.starts_at,i.ends_at,i.location,i.calendar_sequence,i.calendar_updated_at
      FROM portal.staff_actor() me JOIN portal.admissions a USING(institution_id)
      JOIN portal.admission_interviews i ON (i.institution_id,i.admission_id)=(a.institution_id,a.id)
      WHERE a.id=target AND (me.role='management' OR (me.role='admissions' AND a.counselor_id=me.user_id))
    $$""")
    for signature in ("admission_interview_calendar(uuid)", "transport_stop_prices_for(uuid)",
                      "set_transport_stop_price(uuid,text,bigint)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")
    op.execute("""CREATE OR REPLACE FUNCTION portal.allocate_logistics(target uuid, resource uuid, student uuid,
                                                         starts date, ends date, stop text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; item portal.logistics_resources%ROWTYPE; previous portal.logistics_allocations%ROWTYPE;
            learner uuid; bill uuid; price bigint; due_days int;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='hostel_transport';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT s.user_id INTO learner FROM portal.students s JOIN portal.memberships m USING(institution_id,user_id)
         JOIN portal.users u ON u.id=s.user_id
      WHERE (s.institution_id,s.id)=(me.institution_id,student) AND m.active AND u.active;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended(me.institution_id::text||learner::text||'logistics-student',0));
      SELECT * INTO item FROM portal.logistics_resources WHERE (institution_id,id)=(me.institution_id,resource) FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO previous FROM portal.logistics_allocations WHERE (institution_id,id)=(me.institution_id,target);
      IF FOUND THEN
        IF (previous.resource_id,previous.student_user_id,previous.start_on,previous.end_on)=(resource,learner,starts,ends)
           AND previous.pickup_stop IS NOT DISTINCT FROM stop THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      IF NOT item.active THEN RETURN 'conflict'; END IF;
      IF starts<current_date OR ends-starts NOT BETWEEN 1 AND 366 OR
         (item.kind='hostel' AND stop IS NOT NULL) OR
         (item.kind='transport' AND (stop IS NULL OR NOT(stop=ANY(item.stops)))) THEN RETURN 'invalid'; END IF;
      IF EXISTS (SELECT 1 FROM portal.logistics_allocations a WHERE
        (a.institution_id,a.student_user_id,a.kind)=(me.institution_id,learner,item.kind)
        AND a.start_on<ends AND coalesce(a.release_on,a.end_on)>starts
        AND a.start_on<coalesce(a.release_on,a.end_on)) THEN RETURN 'conflict'; END IF;
      IF EXISTS (
        WITH dates AS (SELECT starts AS day UNION
          SELECT a.start_on FROM portal.logistics_allocations a
          WHERE (a.institution_id,a.resource_id)=(me.institution_id,resource)
            AND a.start_on>=starts AND a.start_on<ends)
        SELECT 1 FROM dates WHERE (SELECT count(*) FROM portal.logistics_allocations a
          WHERE (a.institution_id,a.resource_id)=(me.institution_id,resource)
            AND a.start_on<=dates.day AND coalesce(a.release_on,a.end_on)>dates.day)>=item.capacity
      ) THEN RETURN 'conflict'; END IF;
      SELECT coalesce(p.fee_paise,r.fee_paise,item.fee_paise)
        * CASE WHEN r.mode='daily' THEN ends-starts ELSE 1 END,coalesce(r.due_offset,0)
      INTO price,due_days FROM (VALUES(1)) basis(id)
      LEFT JOIN portal.logistics_fee_rules r ON (r.institution_id,r.resource_id)=(me.institution_id,resource)
      LEFT JOIN portal.transport_stop_prices p ON (p.institution_id,p.resource_id,p.stop)=(me.institution_id,resource,allocate_logistics.stop);
      IF price>10000000000 THEN RETURN 'invalid'; END IF;
      BEGIN
        IF price>0 THEN
          INSERT INTO portal.fee_invoices(institution_id,user_id,reference,description,due_on,amount_paise)
          VALUES(me.institution_id,learner,'ALLOCATION-'||target,item.title,starts+due_days,price)
          RETURNING id INTO bill;
        END IF;
        INSERT INTO portal.logistics_allocations(institution_id,id,resource_id,kind,student_user_id,start_on,end_on,
                                                 pickup_stop,invoice_id,fee_paise)
        VALUES(me.institution_id,target,resource,item.kind,learner,starts,ends,stop,bill,price);
      EXCEPTION WHEN unique_violation THEN RETURN 'conflict';
      END;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'hostel_transport','allocate',target,'allocated');
      RETURN 'ok';
    END $$""")



def downgrade():
    raise RuntimeError("Preserve billed transport prices and interview revisions.")
