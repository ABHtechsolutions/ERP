"""Track HR leave allocations and enforce configured calendar-day balances."""

from alembic import op

revision = "0053_staff_leave_balances"
down_revision = "0052_report_access_audit"
branch_labels = None
depends_on = None

DECISION = "(uuid,text,text)"
FUNCTIONS = ("staff_leave_balances(uuid,int)", "adjust_staff_leave_balance(uuid,uuid,int,text,int,text)",
             "decide_staff_leave"+DECISION)
USAGE = "staff_leave_used(uuid,uuid,int,text)"


def upgrade():
    op.execute("""CREATE TABLE portal.staff_leave_adjustments (
      institution_id uuid NOT NULL,id uuid NOT NULL,user_id uuid NOT NULL,leave_year integer NOT NULL
        CHECK(leave_year BETWEEN 2000 AND 2100),
      kind text NOT NULL CHECK(kind IN ('annual','sick','personal')),
      days integer NOT NULL CHECK(days BETWEEN -366 AND 366 AND days<>0),
      reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 4000),
      author_id uuid NOT NULL,created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
      PRIMARY KEY(institution_id,id),
      FOREIGN KEY(institution_id,user_id) REFERENCES portal.staff_profiles,
      FOREIGN KEY(institution_id,author_id) REFERENCES portal.staff_profiles,
      CHECK(user_id<>author_id)
    )""")
    op.execute("ALTER TABLE portal.staff_leave_adjustments ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE INDEX leave_balance_lookup
      ON portal.staff_leave_adjustments(institution_id,user_id,leave_year,kind)""")
    op.execute("""CREATE FUNCTION portal.staff_leave_used(campus uuid,employee uuid,year_no int,category text)
      RETURNS bigint LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
      SELECT coalesce(sum(least(l.end_on,make_date(year_no,12,31))-greatest(l.start_on,make_date(year_no,1,1))+1),0)
      FROM portal.staff_leave l WHERE (l.institution_id,l.user_id,l.kind)=(campus,employee,category)
        AND l.status='approved' AND l.start_on<=make_date(year_no,12,31) AND l.end_on>=make_date(year_no,1,1)
    $$""")
    op.execute("""CREATE FUNCTION portal.staff_leave_balances(employee uuid,year_no int)
      RETURNS TABLE(kind text,allocated_days bigint,used_days bigint,remaining_days bigint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT a.kind,sum(a.days),used.days,sum(a.days)-used.days
      FROM portal.staff_actor() me JOIN portal.staff_leave_adjustments a USING(institution_id)
      CROSS JOIN LATERAL (SELECT portal.staff_leave_used(a.institution_id,a.user_id,year_no,a.kind) days) used
      WHERE (employee IS NULL AND a.user_id=me.user_id OR me.role='hr' AND a.user_id=employee)
        AND a.leave_year=year_no GROUP BY a.kind,used.days ORDER BY a.kind
    $$""")
    op.execute("""CREATE FUNCTION portal.adjust_staff_leave_balance(
      target uuid,employee uuid,year_no int,category text,change_days int,explanation text
    ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; previous portal.staff_leave_adjustments%ROWTYPE; allocated bigint; used bigint;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='hr';
      IF NOT FOUND OR employee=me.user_id OR NOT EXISTS (SELECT 1 FROM portal.staff_profiles p
        WHERE (p.institution_id,p.user_id)=(me.institution_id,employee) AND p.active)
      THEN RETURN 'missing'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended('leave-balance:'||me.institution_id||':'||employee,0));
      SELECT * INTO previous FROM portal.staff_leave_adjustments WHERE (institution_id,id)=(me.institution_id,target);
      IF FOUND THEN
        IF (previous.user_id,previous.leave_year,previous.kind,previous.days,previous.reason,previous.author_id)=
          (employee,year_no,category,change_days,explanation,me.user_id) THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      SELECT coalesce(sum(a.days),0) INTO allocated FROM portal.staff_leave_adjustments a
        WHERE (a.institution_id,a.user_id,a.leave_year,a.kind)=(me.institution_id,employee,year_no,category);
      used := portal.staff_leave_used(me.institution_id,employee,year_no,category);
      IF allocated+change_days NOT BETWEEN used AND 366 THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.staff_leave_adjustments(institution_id,id,user_id,leave_year,kind,days,reason,author_id)
      VALUES(me.institution_id,target,employee,year_no,category,change_days,explanation,me.user_id)
      ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'hr_leave','adjust_balance',target,
        allocated::text,(allocated+change_days)::text);
      RETURN 'ok';
    END $$""")
    op.execute(f"ALTER FUNCTION portal.decide_staff_leave{DECISION} RENAME TO record_staff_leave_decision")
    op.execute(f"REVOKE EXECUTE ON FUNCTION portal.record_staff_leave_decision{DECISION} FROM portal_app")
    op.execute("""CREATE FUNCTION portal.decide_staff_leave(target uuid,outcome text,note text) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; entry portal.staff_leave%ROWTYPE;
    BEGIN
      IF outcome='approved' THEN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='hr';
        IF NOT FOUND THEN RETURN 'missing'; END IF;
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
            + (least(entry.end_on,make_date(a.leave_year,12,31))-greatest(entry.start_on,make_date(a.leave_year,1,1))+1)
        ) THEN RETURN 'conflict'; END IF;
      END IF;
      RETURN portal.record_staff_leave_decision(target,outcome,note);
    END $$""")
    for function in (*FUNCTIONS, USAGE):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
    for function in FUNCTIONS:
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.staff_leave_adjustments)
      THEN RAISE EXCEPTION 'Preserve Staff leave balance adjustments before downgrading'; END IF; END $$""")
    for function in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{function}")
    op.execute(f"DROP FUNCTION portal.{USAGE}")
    op.execute(f"ALTER FUNCTION portal.record_staff_leave_decision{DECISION} RENAME TO decide_staff_leave")
    op.execute(f"GRANT EXECUTE ON FUNCTION portal.decide_staff_leave{DECISION} TO portal_app")
    op.execute("DROP TABLE portal.staff_leave_adjustments")
