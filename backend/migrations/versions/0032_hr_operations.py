"""Add Staff leave and reviewable payroll inputs without executing payroll."""

from alembic import op

revision = "0032_hr_operations"
down_revision = "0031_staff_onboarding"
branch_labels = None
depends_on = None

FUNCTIONS = (
    "hr_staff_directory()", "staff_leave_list(boolean)", "submit_staff_leave(uuid,date,date,text,text)",
    "decide_staff_leave(uuid,text,text)", "payroll_input_list(date)",
    "create_payroll_input(uuid,uuid,date,text,bigint,text,uuid)", "review_payroll_input(uuid,text,text)",
)
NOTICE_KINDS = "'approval_requested','approval_decided','hr_leave_decided','payroll_input_reviewed'"


def upgrade():
    op.execute("""CREATE TABLE portal.staff_leave (
      institution_id uuid NOT NULL, id uuid NOT NULL, user_id uuid NOT NULL,
      start_on date NOT NULL, end_on date NOT NULL,
      kind text NOT NULL CHECK(kind IN ('annual','sick','personal','unpaid')),
      reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 4000),
      status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected','withdrawn')),
      decision_reason text, decided_by uuid, decided_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
      PRIMARY KEY(institution_id,id), UNIQUE(institution_id,id,user_id),
      FOREIGN KEY(institution_id,user_id) REFERENCES portal.staff_profiles,
      FOREIGN KEY(institution_id,decided_by) REFERENCES portal.staff_profiles,
      CHECK(end_on-start_on BETWEEN 0 AND 365),
      CHECK((status='pending')=(decided_at IS NULL)),
      CHECK(decided_by IS NULL OR (decided_by=user_id)=(status='withdrawn'))
    )""")
    op.execute("""CREATE INDEX staff_leave_by_employee ON portal.staff_leave(institution_id,user_id,start_on,end_on)
                  WHERE status IN ('pending','approved')""")
    op.execute("""CREATE TABLE portal.staff_payroll_inputs (
      institution_id uuid NOT NULL, id uuid NOT NULL, employee_id uuid NOT NULL, period date NOT NULL,
      kind text NOT NULL CHECK(kind IN ('allowance','deduction','overtime','unpaid_leave')),
      amount_paise bigint NOT NULL CHECK(amount_paise BETWEEN 1 AND 10000000000),
      note text NOT NULL CHECK(length(btrim(note)) BETWEEN 1 AND 4000),
      leave_id uuid, author_id uuid NOT NULL,
      status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
      reviewer_id uuid, review_note text, reviewed_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
      PRIMARY KEY(institution_id,id),
      FOREIGN KEY(institution_id,employee_id) REFERENCES portal.staff_profiles,
      FOREIGN KEY(institution_id,author_id) REFERENCES portal.staff_profiles,
      FOREIGN KEY(institution_id,reviewer_id) REFERENCES portal.staff_profiles,
      FOREIGN KEY(institution_id,leave_id,employee_id) REFERENCES portal.staff_leave(institution_id,id,user_id),
      CHECK(extract(day FROM period)=1), CHECK(author_id<>employee_id),
      CHECK((kind='unpaid_leave')=(leave_id IS NOT NULL)),
      CHECK((status='pending')=(reviewed_at IS NULL)),
      CHECK(reviewer_id IS NULL OR (reviewer_id<>author_id AND reviewer_id<>employee_id))
    )""")
    op.execute("""CREATE UNIQUE INDEX payroll_one_leave_per_period
      ON portal.staff_payroll_inputs(institution_id,leave_id,period)
      WHERE leave_id IS NOT NULL AND status<>'rejected'""")
    for table in ("staff_leave", "staff_payroll_inputs"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"""ALTER TABLE portal.staff_notifications DROP CONSTRAINT staff_notifications_kind_check,
      ALTER COLUMN approval_id DROP NOT NULL,
      ADD COLUMN hr_leave_id uuid,
      ADD COLUMN payroll_input_id uuid,
      ADD FOREIGN KEY(institution_id,hr_leave_id) REFERENCES portal.staff_leave,
      ADD FOREIGN KEY(institution_id,payroll_input_id) REFERENCES portal.staff_payroll_inputs,
      ADD CONSTRAINT staff_notifications_kind_check CHECK(kind IN ({NOTICE_KINDS})),
      ADD CONSTRAINT staff_notification_target CHECK (
        num_nonnulls(approval_id,hr_leave_id,payroll_input_id)=1 AND
        CASE kind WHEN 'hr_leave_decided' THEN hr_leave_id IS NOT NULL
                  WHEN 'payroll_input_reviewed' THEN payroll_input_id IS NOT NULL
                  ELSE approval_id IS NOT NULL END)""")
    leave_functions()
    payroll_functions()
    notifications(True)
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def leave_functions():
    op.execute("""CREATE FUNCTION portal.hr_staff_directory()
      RETURNS TABLE(id uuid,full_name text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT p.user_id,p.full_name FROM portal.staff_actor() me JOIN portal.staff_profiles p USING(institution_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(p.institution_id,p.user_id)
      JOIN portal.users u ON u.id=p.user_id
      WHERE me.role='hr' AND p.active AND m.active AND u.active AND p.user_id<>me.user_id
      ORDER BY p.full_name,p.user_id LIMIT 200
      $$""")
    op.execute("""CREATE FUNCTION portal.staff_leave_list(for_review boolean)
      RETURNS TABLE(id uuid,employee_id uuid,employee text,start_on date,end_on date,kind text,reason text,
                    status text,decision_reason text,created_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT l.id,l.user_id,p.full_name,l.start_on,l.end_on,l.kind,l.reason,l.status,l.decision_reason,l.created_at
      FROM portal.staff_actor() me JOIN portal.staff_leave l USING(institution_id)
      JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(l.institution_id,l.user_id)
      WHERE (NOT for_review AND l.user_id=me.user_id)
        OR (for_review AND me.role='hr' AND l.user_id<>me.user_id)
      ORDER BY l.created_at DESC,l.id DESC LIMIT 100
      $$""")
    op.execute("""CREATE FUNCTION portal.submit_staff_leave(target uuid, starts date, ends date, category text, details text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; previous portal.staff_leave%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor();
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended(me.institution_id::text||me.user_id::text||'staff-leave',0));
      SELECT * INTO previous FROM portal.staff_leave WHERE (institution_id,id)=(me.institution_id,target);
      IF FOUND THEN
        IF (previous.user_id,previous.start_on,previous.end_on,previous.kind,previous.reason)
          =(me.user_id,starts,ends,category,details) THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      IF starts<current_date OR ends-starts NOT BETWEEN 0 AND 365 THEN RETURN 'invalid'; END IF;
      IF EXISTS (SELECT 1 FROM portal.staff_leave l WHERE (l.institution_id,l.user_id)=(me.institution_id,me.user_id)
                 AND l.status IN ('pending','approved') AND l.start_on<=ends AND l.end_on>=starts)
      THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.staff_leave(institution_id,id,user_id,start_on,end_on,kind,reason)
      VALUES(me.institution_id,target,me.user_id,starts,ends,category,details) ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'hr_leave','submit',target,'pending');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.decide_staff_leave(target uuid, outcome text, note text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; item portal.staff_leave%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor();
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO item FROM portal.staff_leave WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
      IF NOT FOUND OR NOT ((outcome='withdrawn' AND item.user_id=me.user_id)
          OR (outcome IN ('approved','rejected') AND me.role='hr' AND item.user_id<>me.user_id))
      THEN RETURN 'missing'; END IF;
      IF item.status=outcome AND item.decided_by=me.user_id AND item.decision_reason=note THEN RETURN 'ok'; END IF;
      IF item.status<>'pending' THEN RETURN 'conflict'; END IF;
      UPDATE portal.staff_leave SET status=outcome,decision_reason=note,decided_by=me.user_id,decided_at=clock_timestamp()
        WHERE (institution_id,id)=(me.institution_id,target);
      IF outcome<>'withdrawn' THEN
        INSERT INTO portal.staff_notifications(institution_id,user_id,kind,hr_leave_id)
          VALUES(me.institution_id,item.user_id,'hr_leave_decided',target);
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'hr_leave','decision',target,'pending',outcome);
      RETURN 'ok';
    END $$""")


def payroll_functions():
    op.execute("""CREATE FUNCTION portal.payroll_input_list(month_start date)
      RETURNS TABLE(id uuid,employee_id uuid,employee text,period date,kind text,amount_paise bigint,
                    note text,leave_id uuid,status text,review_note text,may_review boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT r.id,r.employee_id,p.full_name,r.period,r.kind,r.amount_paise,r.note,r.leave_id,r.status,r.review_note,
             me.role='management' AND me.user_id<>r.author_id AND r.status='pending'
      FROM portal.staff_actor() me JOIN portal.staff_payroll_inputs r USING(institution_id)
      JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(r.institution_id,r.employee_id)
      WHERE me.role IN ('hr','management') AND me.user_id<>r.employee_id AND r.period=month_start
      ORDER BY r.created_at DESC,r.id DESC LIMIT 200
      $$""")
    op.execute("""CREATE FUNCTION portal.create_payroll_input(
      target uuid, employee uuid, month_start date, category text, amount bigint, details text, leave_record uuid)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; previous portal.staff_payroll_inputs%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='hr';
      IF NOT FOUND OR employee=me.user_id THEN RETURN 'missing'; END IF;
      IF NOT EXISTS (SELECT 1 FROM portal.staff_profiles p JOIN portal.memberships m USING(institution_id,user_id)
        JOIN portal.users u ON u.id=p.user_id WHERE (p.institution_id,p.user_id)=(me.institution_id,employee)
        AND p.active AND m.active AND u.active) THEN RETURN 'missing'; END IF;
      IF category='unpaid_leave' AND NOT EXISTS (
        SELECT 1 FROM portal.staff_leave l WHERE (l.institution_id,l.user_id,l.id)=(me.institution_id,employee,leave_record)
        AND l.status='approved' AND l.kind='unpaid' AND l.end_on>=month_start
        AND l.start_on<(month_start+interval '1 month')::date
      ) THEN RETURN 'invalid'; END IF;
      INSERT INTO portal.staff_payroll_inputs(institution_id,id,employee_id,period,kind,amount_paise,note,leave_id,author_id)
      VALUES(me.institution_id,target,employee,month_start,category,amount,details,leave_record,me.user_id)
      ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN
        SELECT * INTO previous FROM portal.staff_payroll_inputs WHERE (institution_id,id)=(me.institution_id,target);
        IF FOUND AND (previous.employee_id,previous.period,previous.kind,previous.amount_paise,previous.note,previous.author_id)
          =(employee,month_start,category,amount,details,me.user_id) AND previous.leave_id IS NOT DISTINCT FROM leave_record
        THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'payroll_inputs','submit',target,'pending');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.review_payroll_input(target uuid, outcome text, decision_note text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; item portal.staff_payroll_inputs%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF outcome NOT IN ('approved','rejected') THEN RETURN 'invalid'; END IF;
      SELECT * INTO item FROM portal.staff_payroll_inputs
      WHERE (institution_id,id)=(me.institution_id,target) AND author_id<>me.user_id AND employee_id<>me.user_id FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF item.status=outcome AND item.reviewer_id=me.user_id AND item.review_note=decision_note THEN RETURN 'ok'; END IF;
      IF item.status<>'pending' THEN RETURN 'conflict'; END IF;
      UPDATE portal.staff_payroll_inputs SET status=outcome,reviewer_id=me.user_id,review_note=decision_note,reviewed_at=clock_timestamp()
        WHERE (institution_id,id)=(me.institution_id,target);
      INSERT INTO portal.staff_notifications(institution_id,user_id,kind,payroll_input_id)
      VALUES(me.institution_id,item.author_id,'payroll_input_reviewed',target);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'payroll_inputs','decision',target,'pending',outcome);
      RETURN 'ok';
    END $$""")


def notifications(include_hr):
    op.execute("DROP FUNCTION portal.staff_inbox()")
    scope = """((n.kind='approval_requested' AND me.role='management')
              OR (n.kind='approval_decided' AND a.requester_binding=me.binding_id))"""
    if include_hr:
        scope = f"({scope} OR n.kind='hr_leave_decided' OR (n.kind='payroll_input_reviewed' AND me.role='hr'))"
    columns = ",hr_leave_id uuid,payroll_input_id uuid" if include_hr else ""
    extras = ",n.hr_leave_id,n.payroll_input_id" if include_hr else ""
    join = "LEFT JOIN" if include_hr else "JOIN"
    op.execute(f"""CREATE FUNCTION portal.staff_inbox()
      RETURNS TABLE(id uuid,approval_id uuid,kind text,created_at timestamptz,read_at timestamptz{columns})
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT n.id,n.approval_id,n.kind,n.created_at,n.read_at{extras}
      FROM portal.staff_actor() me JOIN portal.staff_notifications n USING(institution_id,user_id)
      {join} portal.staff_approvals a ON (a.institution_id,a.id)=(n.institution_id,n.approval_id)
      WHERE {scope} ORDER BY n.created_at DESC,n.id DESC LIMIT 100
      $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.staff_inbox() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.staff_inbox() TO portal_app")
    read_scope = """EXISTS (SELECT 1 FROM portal.staff_approvals a
      WHERE (a.institution_id,a.id)=(n.institution_id,n.approval_id)
       AND ((n.kind='approval_requested' AND me.role='management') OR
            (n.kind='approval_decided' AND a.requester_binding=me.binding_id)))"""
    if include_hr:
        read_scope = f"({read_scope} OR n.kind='hr_leave_decided' OR (n.kind='payroll_input_reviewed' AND me.role='hr'))"
    op.execute(f"""CREATE OR REPLACE FUNCTION portal.read_staff_notice(target uuid) RETURNS boolean
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      WITH updated AS (
        UPDATE portal.staff_notifications n SET read_at=coalesce(n.read_at,statement_timestamp())
        FROM portal.staff_actor() me
        WHERE (n.institution_id,n.user_id,n.id)=(me.institution_id,me.user_id,target) AND {read_scope}
        RETURNING 1
      ) SELECT EXISTS(SELECT 1 FROM updated)
      $$""")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM portal.staff_leave) OR EXISTS (SELECT 1 FROM portal.staff_payroll_inputs)
      THEN RAISE EXCEPTION 'Preserve Staff leave and payroll input history before downgrading'; END IF; END $$""")
    notifications(False)
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("""ALTER TABLE portal.staff_notifications DROP CONSTRAINT staff_notification_target,
      DROP CONSTRAINT staff_notifications_kind_check, DROP COLUMN hr_leave_id, DROP COLUMN payroll_input_id,
      ALTER COLUMN approval_id SET NOT NULL,
      ADD CONSTRAINT staff_notifications_kind_check CHECK(kind IN ('approval_requested','approval_decided'))""")
    op.execute("DROP TABLE portal.staff_payroll_inputs")
    op.execute("DROP TABLE portal.staff_leave")
