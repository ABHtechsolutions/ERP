"""Add scoped Staff reports over published course and mentor records."""

from alembic import op

revision = "0063_staff_reporting"
down_revision = "0062_carryover_monthly_billing"
branch_labels = None
depends_on = None

FUNCTIONS = ("staff_course_performance(uuid)", "staff_mentor_report()", "staff_faculty_report()",
             "audit_staff_reporting(text,uuid)", "search_staff_audit(text,integer)")


def upgrade():
    op.execute("""CREATE FUNCTION portal.staff_course_performance(target uuid)
      RETURNS TABLE(offering_id uuid, course text, term text, enrolled bigint,
        attendance_percent numeric, assignments_due bigint, assignments_submitted bigint,
        quizzes_scored bigint, quiz_percent numeric)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT o.id,c.code || ' · ' || c.title,t.label,roster.total,attendance.percent,
        assignments.due,assignments.submitted,quizzes.total,quizzes.percent
      FROM portal.staff_actor() me
      JOIN portal.course_offerings o ON o.institution_id=me.institution_id
      JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
      JOIN portal.semesters t ON (t.institution_id,t.id)=(o.institution_id,o.semester_id)
      CROSS JOIN LATERAL (
        SELECT count(*) AS total FROM portal.enrollments e
        WHERE (e.institution_id,e.offering_id)=(o.institution_id,o.id)
      ) roster
      CROSS JOIN LATERAL (
        SELECT round(100*avg(m.credit),2) AS percent FROM portal.class_sessions s
        JOIN portal.attendance_marks m ON (m.institution_id,m.session_id)=(s.institution_id,s.id)
        WHERE (s.institution_id,s.offering_id)=(o.institution_id,o.id)
          AND s.published AND s.status<>'cancelled' AND s.attendance_published_at<=statement_timestamp()
      ) attendance
      CROSS JOIN LATERAL (
        SELECT count(*)*roster.total AS due,
          coalesce(sum((SELECT count(*) FROM portal.assignment_submissions sub
            WHERE (sub.institution_id,sub.offering_id,sub.assignment_id)=(a.institution_id,a.offering_id,a.id))),0)::bigint AS submitted
        FROM portal.assignments a WHERE (a.institution_id,a.offering_id)=(o.institution_id,o.id)
          AND a.published AND a.due_at<=statement_timestamp()
      ) assignments
      CROSS JOIN LATERAL (
        SELECT count(*) AS total,round(100*avg(best.fraction),2) AS percent
        FROM (
          SELECT max(a.score::numeric/a.maximum_marks) AS fraction
          FROM portal.quiz_attempts a JOIN portal.quizzes q
            ON (q.institution_id,q.offering_id,q.id)=(a.institution_id,a.offering_id,a.quiz_id)
          WHERE (a.institution_id,a.offering_id)=(o.institution_id,o.id)
            AND q.published AND a.submitted_at<=statement_timestamp()
          GROUP BY a.quiz_id,a.user_id
        ) best
      ) quizzes
      WHERE o.published AND (target IS NULL OR o.id=target)
        AND (me.role='management' OR EXISTS (
          SELECT 1 FROM portal.teaching_scope() x
          WHERE (x.institution_id,x.offering_id)=(o.institution_id,o.id)))
    $$""")
    op.execute("""CREATE FUNCTION portal.staff_mentor_report()
      RETURNS TABLE(student_id uuid, student text, roll_number text, program text, semester integer,
        attendance_percent numeric, overdue_assignments integer, attendance_risk boolean, assignment_risk boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT s.id,s.full_name,s.roll_number,p.name,s.semester,
        (profile.item->>'attendance_percent')::numeric,(profile.item->>'overdue_assignments')::integer,
        (profile.item->>'attendance_risk')::boolean,(profile.item->>'assignment_risk')::boolean
      FROM portal.staff_actor() me JOIN portal.staff_mentee_scope x
        ON (x.institution_id,x.user_id,x.binding_id)=(me.institution_id,me.user_id,me.binding_id)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(x.institution_id,x.student_user_id)
      JOIN portal.programs p ON (p.institution_id,p.id)=(s.institution_id,s.program_id)
      CROSS JOIN LATERAL (SELECT portal.mentee_academic_profile(s.id) AS item OFFSET 0) profile
      WHERE me.role='mentor'
    $$""")
    op.execute("""CREATE FUNCTION portal.staff_faculty_report()
      RETURNS TABLE(offering_id uuid, course text, term text, faculty text, role text, user_id uuid)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT o.id,c.code || ' · ' || c.title,t.label,p.full_name,b.role,b.user_id
      FROM portal.staff_actor() me JOIN portal.staff_offering_scope x ON x.institution_id=me.institution_id
      JOIN portal.course_offerings o ON (o.institution_id,o.id)=(x.institution_id,x.offering_id)
      JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
      JOIN portal.semesters t ON (t.institution_id,t.id)=(o.institution_id,o.semester_id)
      JOIN portal.staff_role_bindings b
        ON (b.institution_id,b.user_id,b.id)=(x.institution_id,x.user_id,x.binding_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(b.institution_id,b.user_id)
      JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(b.institution_id,b.user_id)
      JOIN portal.users u ON u.id=b.user_id
      WHERE me.role='management' AND o.published AND b.role IN ('professor','assistant_professor')
        AND b.active AND m.active AND p.active AND u.active
    $$""")
    op.execute("""CREATE FUNCTION portal.audit_staff_reporting(report text,target uuid) RETURNS void
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      SELECT institution_id,user_id,binding_id,role,'reporting','export',coalesce(target,institution_id),report FROM portal.staff_actor()
      WHERE (report='mentee-progress' AND role='mentor') OR (report='faculty-allocations' AND role='management')
        OR (report='course-performance' AND role IN ('management','hod','academic_coordinator','professor','assistant_professor'))
    $$""")
    op.execute("""CREATE FUNCTION portal.search_staff_audit(term text,skip integer)
      RETURNS TABLE(id uuid,actor_id uuid,role text,module text,action text,record_id uuid,
                    before_state text,after_state text,occurred_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT e.id,e.actor_id,e.role,e.module,e.action,e.record_id,e.before_state,e.after_state,e.occurred_at
      FROM portal.staff_actor() me JOIN portal.staff_audit_events e USING(institution_id)
      WHERE me.role='management' AND (term IS NULL OR
        strpos(lower(concat_ws(' ',e.role,e.module,e.action,e.actor_id,e.record_id)),lower(term))>0)
      ORDER BY e.occurred_at DESC,e.id DESC LIMIT 100 OFFSET greatest(skip,0)
    $$""")
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
