"""Delegate department leave decisions and expose the HOD department roster."""

from alembic import op

revision = "0080_hod_department_workflows"
down_revision = "0079_faculty_followups_grades"
branch_labels = None
depends_on = None

FUNCTIONS = ("hod_leave_departments()", "set_hod_leave_delegation(uuid,boolean)", "hod_department_roster()")
DELEGATION = "hod_leave_delegated(uuid,uuid,uuid,uuid)"


def upgrade():
    op.execute("""CREATE TABLE portal.hod_leave_delegations (
      institution_id uuid NOT NULL, department_id uuid NOT NULL,
      PRIMARY KEY(institution_id,department_id),
      FOREIGN KEY(institution_id,department_id) REFERENCES portal.departments
    );
    ALTER TABLE portal.hod_leave_delegations ENABLE ROW LEVEL SECURITY;
    """)
    op.execute("""CREATE FUNCTION portal.hod_leave_delegated(campus uuid, reviewer uuid, binding uuid, employee uuid)
      RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
      SELECT reviewer<>employee AND EXISTS(
        SELECT 1 FROM portal.staff_department_scope lead
        JOIN portal.hod_leave_delegations d USING(institution_id,department_id)
        JOIN portal.staff_department_scope colleague USING(institution_id,department_id)
        JOIN portal.staff_role_bindings b ON (b.institution_id,b.user_id,b.id)=
          (colleague.institution_id,colleague.user_id,colleague.binding_id)
        WHERE (lead.institution_id,lead.user_id,lead.binding_id)=(campus,reviewer,binding)
          AND colleague.user_id=employee AND b.active
      )
    $$""")
    op.execute("""CREATE FUNCTION portal.hod_leave_departments()
      RETURNS TABLE(id uuid,name text,enabled boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT d.id,d.name,h.department_id IS NOT NULL
      FROM portal.staff_actor() me JOIN portal.departments d USING(institution_id)
      LEFT JOIN portal.hod_leave_delegations h ON (h.institution_id,h.department_id)=(d.institution_id,d.id)
      WHERE me.role='management' ORDER BY d.name,d.id
    $$""")
    op.execute("""CREATE FUNCTION portal.set_hod_leave_delegation(target uuid,enabled boolean)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        PERFORM 1 FROM portal.institutions WHERE id=me.institution_id FOR UPDATE;
        IF NOT EXISTS (SELECT 1 FROM portal.departments WHERE (institution_id,id)=(me.institution_id,target))
          THEN RETURN 'missing'; END IF;
        IF enabled THEN
          INSERT INTO portal.hod_leave_delegations VALUES(me.institution_id,target) ON CONFLICT DO NOTHING;
        ELSE
          DELETE FROM portal.hod_leave_delegations WHERE (institution_id,department_id)=(me.institution_id,target);
        END IF;
        IF FOUND THEN
          INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
          VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'hr_leave','department_delegation',target,
            CASE WHEN enabled THEN 'enabled' ELSE 'disabled' END);
        END IF;
        RETURN 'ok';
      END $$""")
    op.execute("""CREATE FUNCTION portal.hod_department_roster()
      RETURNS TABLE(student_id uuid,student text,roll_number text,department text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT DISTINCT s.id,s.full_name,s.roll_number,d.name
      FROM portal.staff_actor() me JOIN portal.staff_department_scope x
        ON (x.institution_id,x.user_id,x.binding_id)=(me.institution_id,me.user_id,me.binding_id)
      JOIN portal.departments d ON (d.institution_id,d.id)=(x.institution_id,x.department_id)
      JOIN portal.courses c ON (c.institution_id,c.department_id)=(x.institution_id,x.department_id)
      JOIN portal.course_offerings o ON (o.institution_id,o.course_id)=(c.institution_id,c.id)
      JOIN portal.enrollments e ON (e.institution_id,e.offering_id)=(o.institution_id,o.id)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(e.institution_id,e.user_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(s.institution_id,s.user_id)
      JOIN portal.users u ON u.id=s.user_id
      WHERE me.role='hod' AND o.published AND m.active AND u.active
      ORDER BY d.name,s.roll_number,s.id
    $$""")
    op.execute(f"REVOKE ALL ON FUNCTION portal.{DELEGATION} FROM PUBLIC")
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")
    op.execute(QUEUE.replace("me.role='hr' AND l.user_id<>me.user_id", REVIEW_SCOPE))
    op.execute(RECORD.replace("me.role='hr' AND item.user_id<>me.user_id", DECISION_SCOPE).replace(
        "IF NOT FOUND THEN RETURN 'missing'; END IF;",
        "IF NOT FOUND THEN RETURN 'missing'; END IF;\n"
        "      PERFORM 1 FROM portal.institutions WHERE id=me.institution_id FOR SHARE;",1))
    op.execute(DECIDE)


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS(SELECT 1 FROM portal.hod_leave_delegations) THEN RAISE EXCEPTION 'Preserve HOD leave delegations'; END IF;
    END $$""")
    op.execute(QUEUE)
    op.execute(RECORD)
    op.execute(ORIGINAL_DECIDE)
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute(f"DROP FUNCTION portal.{DELEGATION}")
    op.execute("DROP TABLE portal.hod_leave_delegations")


REVIEW_SCOPE = """l.user_id<>me.user_id AND (me.role='hr' OR me.role='hod'
          AND portal.hod_leave_delegated(me.institution_id,me.user_id,me.binding_id,l.user_id))"""
DECISION_SCOPE = """item.user_id<>me.user_id AND (me.role='hr' OR me.role='hod'
          AND portal.hod_leave_delegated(me.institution_id,me.user_id,me.binding_id,item.user_id))"""

QUEUE = """CREATE OR REPLACE FUNCTION portal.staff_leave_list(for_review boolean)
      RETURNS TABLE(id uuid,employee_id uuid,employee text,start_on date,end_on date,kind text,reason text,
                    status text,decision_reason text,created_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT l.id,l.user_id,p.full_name,l.start_on,l.end_on,l.kind,l.reason,l.status,l.decision_reason,l.created_at
      FROM portal.staff_actor() me JOIN portal.staff_leave l USING(institution_id)
      JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(l.institution_id,l.user_id)
      WHERE (NOT for_review AND l.user_id=me.user_id)
        OR (for_review AND me.role='hr' AND l.user_id<>me.user_id)
      ORDER BY l.created_at DESC,l.id DESC LIMIT 100
      $$"""

RECORD = """CREATE OR REPLACE FUNCTION portal.record_staff_leave_decision(target uuid, outcome text, note text)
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
    END $$"""

ORIGINAL_DECIDE = """CREATE OR REPLACE FUNCTION portal.decide_staff_leave(target uuid,outcome text,note text) RETURNS text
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
    END $$"""

DECIDE = """CREATE OR REPLACE FUNCTION portal.decide_staff_leave(target uuid,outcome text,note text) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; entry portal.staff_leave%ROWTYPE;
    BEGIN
      IF outcome='approved' THEN
        SELECT * INTO me FROM portal.staff_actor();
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        PERFORM 1 FROM portal.institutions WHERE id=me.institution_id FOR SHARE;
        SELECT * INTO entry FROM portal.staff_leave WHERE (institution_id,id)=(me.institution_id,target)
          AND user_id<>me.user_id AND (me.role='hr' OR me.role='hod'
            AND portal.hod_leave_delegated(me.institution_id,me.user_id,me.binding_id,user_id));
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
    END $$"""
