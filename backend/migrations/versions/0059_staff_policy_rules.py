"""Configure Staff leave calendars and booking prices without changing legacy defaults."""

from alembic import op

revision = "0059_staff_policy_rules"
down_revision = "0058_notice_attachments"
branch_labels = None
depends_on = None

API = ("staff_leave_calendar(int)", "set_staff_leave_calendar(int,int[],date[])",
       "logistics_fee_rule(uuid)", "set_logistics_fee_rule(uuid,text,bigint,int)")


def upgrade():
    op.execute("""CREATE TABLE portal.staff_leave_calendars (
      institution_id uuid NOT NULL REFERENCES portal.institutions, year_no int NOT NULL CHECK(year_no BETWEEN 2000 AND 2100),
      weekdays int[] NOT NULL CHECK(cardinality(weekdays) BETWEEN 1 AND 7 AND weekdays <@ ARRAY[1,2,3,4,5,6,7]),
      holidays date[] NOT NULL CHECK(cardinality(holidays)<=366),
      PRIMARY KEY(institution_id,year_no)
    )""")
    op.execute("""CREATE TABLE portal.logistics_fee_rules (
      institution_id uuid NOT NULL, resource_id uuid NOT NULL,
      mode text NOT NULL CHECK(mode IN ('flat','daily')),
      fee_paise bigint NOT NULL CHECK(fee_paise BETWEEN 0 AND 10000000000),
      due_offset int NOT NULL CHECK(due_offset BETWEEN 0 AND 90),
      PRIMARY KEY(institution_id,resource_id),
      FOREIGN KEY(institution_id,resource_id) REFERENCES portal.logistics_resources(institution_id,id)
    )""")
    for table in ("staff_leave_calendars", "logistics_fee_rules"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE FUNCTION portal.staff_policy_leave_days(campus uuid, first_day date, last_day date)
      RETURNS bigint LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
      SELECT count(*) FROM generate_series(0,last_day-first_day) AS days(d)
      LEFT JOIN portal.staff_leave_calendars c ON (c.institution_id,c.year_no)=(campus,extract(year FROM first_day+d))
      WHERE c.year_no IS NULL OR (extract(isodow FROM first_day+d)=ANY(c.weekdays) AND NOT (first_day+d)=ANY(c.holidays))
    $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.staff_policy_leave_days(uuid,date,date) FROM PUBLIC")
    op.execute("""CREATE OR REPLACE FUNCTION portal.staff_leave_used(campus uuid,employee uuid,year_no int,category text)
      RETURNS bigint LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
      SELECT coalesce(sum(portal.staff_policy_leave_days(campus,greatest(l.start_on,make_date(year_no,1,1)),
        least(l.end_on,make_date(year_no,12,31)))),0)::bigint
      FROM portal.staff_leave l WHERE (l.institution_id,l.user_id,l.kind)=(campus,employee,category)
        AND l.status='approved' AND l.start_on<=make_date(year_no,12,31) AND l.end_on>=make_date(year_no,1,1)
    $$""")
    op.execute("""CREATE FUNCTION portal.staff_leave_calendar(period int)
      RETURNS TABLE(weekdays int[],holidays date[]) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT coalesce(c.weekdays,ARRAY[1,2,3,4,5,6,7]),coalesce(c.holidays,ARRAY[]::date[])
      FROM portal.staff_actor() a LEFT JOIN portal.staff_leave_calendars c
        ON (c.institution_id,c.year_no)=(a.institution_id,period)
    $$""")
    op.execute("""CREATE FUNCTION portal.set_staff_leave_calendar(period int,workdays int[],excluded date[])
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE actor record;
    BEGIN
      SELECT * INTO actor FROM portal.staff_actor() WHERE role='hr';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF EXISTS(SELECT 1 FROM unnest(excluded) day WHERE extract(year FROM day)<>period) THEN RETURN 'invalid'; END IF;
      PERFORM 1 FROM portal.institutions WHERE id=actor.institution_id FOR UPDATE;
      IF EXISTS(SELECT 1 FROM portal.staff_leave_calendars c
        WHERE (c.institution_id,c.year_no,c.weekdays,c.holidays)=(actor.institution_id,period,workdays,excluded))
        THEN RETURN 'ok'; END IF;
      IF EXISTS(SELECT 1 FROM portal.staff_leave l WHERE l.institution_id=actor.institution_id
        AND l.status='approved' AND l.kind<>'unpaid' AND l.start_on<=make_date(period,12,31)
        AND l.end_on>=make_date(period,1,1)) THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.staff_leave_calendars VALUES(actor.institution_id,period,workdays,excluded)
      ON CONFLICT(institution_id,year_no) DO UPDATE SET weekdays=EXCLUDED.weekdays,holidays=EXCLUDED.holidays;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(actor.institution_id,actor.user_id,actor.binding_id,actor.role,'hr_leave','set_calendar',
             actor.institution_id,period::text);
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.logistics_fee_rule(resource uuid)
      RETURNS TABLE(mode text,fee_paise bigint,due_offset int)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT coalesce(rule.mode,'flat'),coalesce(rule.fee_paise,r.fee_paise),coalesce(rule.due_offset,0)
      FROM portal.staff_actor() me JOIN portal.logistics_resources r USING(institution_id)
      LEFT JOIN portal.logistics_fee_rules rule ON (rule.institution_id,rule.resource_id)=(r.institution_id,r.id)
      WHERE r.id=resource AND me.role IN ('management','hostel_transport')
    $$""")
    op.execute("""CREATE FUNCTION portal.set_logistics_fee_rule(resource uuid,price_mode text,amount bigint,due_days int)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE actor record;
    BEGIN
      SELECT * INTO actor FROM portal.staff_actor() WHERE role='management';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM 1 FROM portal.logistics_resources WHERE (institution_id,id)=(actor.institution_id,resource) FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      INSERT INTO portal.logistics_fee_rules VALUES(actor.institution_id,resource,price_mode,amount,due_days)
      ON CONFLICT(institution_id,resource_id) DO UPDATE SET mode=EXCLUDED.mode,fee_paise=EXCLUDED.fee_paise,
        due_offset=EXCLUDED.due_offset WHERE (logistics_fee_rules.mode,logistics_fee_rules.fee_paise,
        logistics_fee_rules.due_offset) IS DISTINCT FROM (EXCLUDED.mode,EXCLUDED.fee_paise,EXCLUDED.due_offset);
      IF FOUND THEN
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(actor.institution_id,actor.user_id,actor.binding_id,actor.role,'hostel_transport','set_fee_rule',
          resource,price_mode||':'||amount::text||':'||due_days::text);
      END IF;
      RETURN 'ok';
    END $$""")
    for fn in API:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{fn} TO portal_app")
    op.execute("""CREATE OR REPLACE FUNCTION portal.decide_staff_leave(target uuid,outcome text,note text) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; entry portal.staff_leave%ROWTYPE;
    BEGIN
      IF outcome='approved' THEN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='hr';
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        PERFORM 1 FROM portal.institutions WHERE id=me.institution_id FOR SHARE;
        SELECT * INTO entry FROM portal.staff_leave WHERE (institution_id,id)=(me.institution_id,target)
          AND user_id<>me.user_id;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended('leave-balance:'||entry.institution_id||':'||entry.user_id,0));
        SELECT * INTO entry FROM portal.staff_leave WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
        IF entry.status='pending' AND EXISTS (
          SELECT 1 FROM portal.staff_leave_adjustments a
          WHERE (a.institution_id,a.user_id,a.kind)=(entry.institution_id,entry.user_id,entry.kind)
            AND a.leave_year BETWEEN extract(year FROM entry.start_on) AND extract(year FROM entry.end_on)
          GROUP BY a.leave_year
          HAVING sum(a.days) < portal.staff_leave_used(entry.institution_id,entry.user_id,a.leave_year,entry.kind)
            + portal.staff_policy_leave_days(entry.institution_id,greatest(entry.start_on,make_date(a.leave_year,1,1)),
               least(entry.end_on,make_date(a.leave_year,12,31)))
        ) THEN RETURN 'conflict'; END IF;
      END IF;
      RETURN portal.record_staff_leave_decision(target,outcome,note);
    END $$""")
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
      SELECT CASE WHEN r.mode='daily' THEN r.fee_paise*(ends-starts) ELSE r.fee_paise END,r.due_offset
        INTO price,due_days FROM portal.logistics_fee_rules r WHERE (r.institution_id,r.resource_id)=(me.institution_id,resource);
      IF NOT FOUND THEN price:=item.fee_paise; due_days:=0; END IF;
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
    raise RuntimeError("Preserve configured leave calendars and billed logistics allocations.")
