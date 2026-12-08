"""Apply opt-in annual carryover and snapshot monthly booking rates."""

from alembic import op

revision = "0062_carryover_monthly_billing"
down_revision = "0061_legacy_download_audit"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.leave_carryover_policy (
      institution_id uuid NOT NULL REFERENCES portal.institutions, year_no int NOT NULL,
      cap int NOT NULL CHECK(cap BETWEEN 0 AND 366), expires_on date NOT NULL,
      PRIMARY KEY(institution_id,year_no), CHECK(extract(year FROM expires_on)=year_no)
    )""")
    op.execute("""CREATE TABLE portal.monthly_logistics_rates (
      institution_id uuid NOT NULL, allocation_id uuid NOT NULL, monthly_paise bigint NOT NULL,
      billing_start date NOT NULL, next_month date NOT NULL, due_offset int NOT NULL,
      PRIMARY KEY(institution_id,allocation_id),
      FOREIGN KEY(institution_id,allocation_id) REFERENCES portal.logistics_allocations(institution_id,id)
    )""")
    op.execute("ALTER TABLE portal.leave_carryover_policy ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE portal.monthly_logistics_rates ENABLE ROW LEVEL SECURITY")
    op.execute("""ALTER TABLE portal.logistics_fee_rules DROP CONSTRAINT logistics_fee_rules_mode_check,
      ADD CHECK(mode IN ('flat','daily','monthly'))""")
    op.execute("""CREATE FUNCTION portal.set_leave_carryover(period int, maximum int, expiry date) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE actor record;
    BEGIN
      SELECT * INTO actor FROM portal.staff_actor() WHERE role='hr';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF maximum NOT BETWEEN 0 AND 366 OR extract(year FROM expiry)<>period THEN RETURN 'invalid'; END IF;
      PERFORM 1 FROM portal.institutions WHERE id=actor.institution_id FOR UPDATE;
      IF EXISTS(SELECT 1 FROM portal.leave_carryover_policy p
        WHERE (p.institution_id,p.year_no,p.cap,p.expires_on)=(actor.institution_id,period,maximum,expiry))
        THEN RETURN 'ok'; END IF;
      IF EXISTS(SELECT 1 FROM portal.staff_leave l WHERE l.institution_id=actor.institution_id
        AND l.kind='annual' AND l.status='approved' AND l.end_on>=make_date(period,1,1))
        THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.leave_carryover_policy VALUES(actor.institution_id,period,maximum,expiry)
        ON CONFLICT(institution_id,year_no) DO UPDATE SET cap=EXCLUDED.cap,expires_on=EXCLUDED.expires_on;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(actor.institution_id,actor.user_id,actor.binding_id,actor.role,'hr_leave','set_carryover',
             actor.institution_id,period::text||':'||maximum::text||':'||expiry::text);
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.earned_carryover(campus uuid,employee uuid,period int,category text,requested_start date)
      RETURNS bigint LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
      SELECT coalesce((SELECT least(p.cap,greatest(0,
        coalesce((SELECT sum(a.days) FROM portal.staff_leave_adjustments a
          WHERE (a.institution_id,a.user_id,a.leave_year,a.kind)=(campus,employee,period-1,category)),0)
        - portal.staff_leave_used(campus,employee,period-1,category)))
        FROM portal.leave_carryover_policy p WHERE (p.institution_id,p.year_no)=(campus,period)
          AND category='annual' AND requested_start<=p.expires_on),0)
    $$""")
    op.execute("""CREATE FUNCTION portal.bill_monthly_logistics() RETURNS bigint
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE item record; cutoff date; boundary date; amount bigint; total bigint:=0;
    BEGIN
      FOR item IN SELECT m.*,a.student_user_id,a.end_on,a.release_on,r.title
        FROM portal.monthly_logistics_rates m JOIN portal.logistics_allocations a
          ON (a.institution_id,a.id)=(m.institution_id,m.allocation_id)
        JOIN portal.logistics_resources r ON (r.institution_id,r.id)=(a.institution_id,a.resource_id)
        JOIN portal.institutions i ON i.id=a.institution_id
        WHERE i.active AND m.next_month<=current_date AND m.next_month<coalesce(a.release_on,a.end_on)
        ORDER BY m.next_month,m.allocation_id LIMIT 250 FOR UPDATE OF a,m SKIP LOCKED
      LOOP
        boundary:=(item.next_month+interval '1 month')::date;
        cutoff:=least(boundary,coalesce(item.release_on,item.end_on));
        amount:=round(item.monthly_paise::numeric*(cutoff-item.next_month)/(boundary-item.next_month));
        IF amount>0 THEN
          INSERT INTO portal.fee_invoices(institution_id,user_id,reference,description,due_on,amount_paise)
          VALUES(item.institution_id,item.student_user_id,'ALLOCATION-'||item.allocation_id||'-'||item.next_month,
                 item.title,item.next_month+item.due_offset,amount);
          total:=total+1;
        END IF;
        UPDATE portal.monthly_logistics_rates SET next_month=boundary
          WHERE (institution_id,allocation_id)=(item.institution_id,item.allocation_id);
      END LOOP;
      RETURN total;
    END $$""")
    for fn in ("set_leave_carryover(int,int,date)", "earned_carryover(uuid,uuid,int,text,date)", "bill_monthly_logistics()"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{fn} FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.set_leave_carryover(int,int,date) TO portal_app")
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
          HAVING sum(a.days) + least(
              portal.earned_carryover(entry.institution_id,entry.user_id,a.leave_year,entry.kind,make_date(a.leave_year,1,1)),
              coalesce((SELECT sum(portal.staff_policy_leave_days(entry.institution_id,
                greatest(l.start_on,make_date(a.leave_year,1,1)),least(l.end_on,p.expires_on)))
                FROM portal.staff_leave l JOIN portal.leave_carryover_policy p
                ON (p.institution_id,p.year_no)=(entry.institution_id,a.leave_year)
                WHERE (l.institution_id,l.user_id,l.kind)=(entry.institution_id,entry.user_id,entry.kind)
                  AND (l.status='approved' OR l.id=entry.id)
                  AND l.start_on<=p.expires_on AND l.end_on>=make_date(a.leave_year,1,1)),0)
            ) < portal.staff_leave_used(entry.institution_id,entry.user_id,a.leave_year,entry.kind)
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
            learner uuid; bill uuid; price bigint; due_days int; monthly bigint; boundary date;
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
      IF EXISTS(SELECT 1 FROM portal.logistics_fee_rules f WHERE (f.institution_id,f.resource_id,f.mode)
        =(me.institution_id,resource,'monthly')) THEN
        monthly:=price;
        boundary:=(date_trunc('month',starts::timestamp)+interval '1 month')::date;
        price:=round(monthly::numeric*(least(ends,boundary)-starts)/(boundary-(boundary-interval '1 month')::date));
      END IF;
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
        IF monthly IS NOT NULL THEN
          INSERT INTO portal.monthly_logistics_rates VALUES(me.institution_id,target,monthly,starts,boundary,due_days);
        END IF;
      EXCEPTION WHEN unique_violation THEN RETURN 'conflict';
      END;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'hostel_transport','allocate',target,'allocated');
      RETURN 'ok';
    END $$""")




def downgrade():
    raise RuntimeError("Preserve carryover policies and monthly invoice history.")
