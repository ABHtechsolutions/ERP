"""Set institution thresholds for published quiz and marks reports."""

from alembic import op

revision = "0069_academic_alert_policy"
down_revision = "0068_faculty_workload"
branch_labels = None
depends_on = None

QUIZ_DEFAULT = "best.fraction<0.40"
MARKS_DEFAULT = "metrics.marks_percent<40"
QUIZ_POLICY = "100*best.fraction<coalesce((SELECT policy.quiz_percent FROM portal.academic_alert_policy policy WHERE policy.institution_id=campus),40)"
MARKS_POLICY = "metrics.marks_percent<coalesce(policy.marks_percent,40)"
POLICY_JOIN = "LEFT JOIN portal.academic_alert_policy policy ON policy.institution_id=me.institution_id"


def upgrade():
    op.execute("""CREATE TABLE portal.academic_alert_policy (
        institution_id uuid PRIMARY KEY REFERENCES portal.institutions,
        quiz_percent integer NOT NULL CHECK (quiz_percent BETWEEN 0 AND 100),
        marks_percent integer NOT NULL CHECK (marks_percent BETWEEN 0 AND 100)
    )""")
    op.execute("ALTER TABLE portal.academic_alert_policy ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE FUNCTION portal.staff_academic_alert_policy()
        RETURNS TABLE(quiz_percent integer,marks_percent integer)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT coalesce(p.quiz_percent,40),coalesce(p.marks_percent,40)
        FROM portal.staff_actor() me LEFT JOIN portal.academic_alert_policy p USING(institution_id)
        WHERE me.role='management'
    $$""")
    op.execute("""CREATE FUNCTION portal.set_staff_academic_alert_policy(quiz integer,marks integer)
        RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        DECLARE me record; previous record;
        BEGIN
          SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
          IF NOT FOUND THEN RETURN false; END IF;
          PERFORM pg_advisory_xact_lock(hashtextextended('academic-alert:'||me.institution_id,0));
          SELECT * INTO previous FROM portal.staff_academic_alert_policy();
          IF (quiz,marks)=(previous.quiz_percent,previous.marks_percent) THEN RETURN true; END IF;
          INSERT INTO portal.academic_alert_policy VALUES(me.institution_id,quiz,marks)
          ON CONFLICT(institution_id) DO UPDATE SET quiz_percent=excluded.quiz_percent,
            marks_percent=excluded.marks_percent;
          INSERT INTO portal.staff_audit_events(
            institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
          VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'mentor','academic_alert_policy',me.institution_id,
            jsonb_build_object('quiz_percent',previous.quiz_percent,'marks_percent',previous.marks_percent)::text,
            jsonb_build_object('quiz_percent',quiz,'marks_percent',marks)::text);
          RETURN true;
        END $$""")
    for signature in ("staff_academic_alert_policy()", "set_staff_academic_alert_policy(integer,integer)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")
    op.execute(OFFERING_METRICS.replace(QUIZ_DEFAULT, QUIZ_POLICY))
    op.execute(MENTOR_INDICATORS.replace(MARKS_DEFAULT, MARKS_POLICY).replace(
        "LEFT JOIN portal.academic_settings", POLICY_JOIN + "\n      LEFT JOIN portal.academic_settings"))


def downgrade():
    op.execute(OFFERING_METRICS)
    op.execute(MENTOR_INDICATORS)
    op.execute("DROP FUNCTION portal.set_staff_academic_alert_policy(integer,integer)")
    op.execute("DROP FUNCTION portal.staff_academic_alert_policy()")
    op.execute("DROP TABLE portal.academic_alert_policy")


OFFERING_METRICS = """CREATE OR REPLACE FUNCTION portal.student_offering_metrics(campus uuid, learner uuid, target uuid)
      RETURNS TABLE(attendance_percent numeric, assignments_due bigint, assignments_submitted bigint,
        quizzes_scored bigint, quiz_percent numeric, low_quizzes bigint, marks_percent numeric)
      LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
      SELECT attendance.percent,work.due,work.submitted,quiz.scored,quiz.percent,quiz.low,marks.percent
      FROM portal.course_offerings o
      CROSS JOIN LATERAL (
        SELECT round(100*avg(a.credit),2) AS percent FROM portal.attendance_marks a
        JOIN portal.class_sessions c ON (c.institution_id,c.offering_id,c.id)=(a.institution_id,a.offering_id,a.session_id)
        WHERE (a.institution_id,a.offering_id,a.user_id)=(campus,target,learner)
          AND c.published AND c.status<>'cancelled' AND c.attendance_published_at<=statement_timestamp()
      ) attendance
      CROSS JOIN LATERAL (
        SELECT count(*) AS due,count(sub.user_id) AS submitted FROM portal.assignments a
        LEFT JOIN portal.assignment_submissions sub
          ON (sub.institution_id,sub.offering_id,sub.assignment_id,sub.user_id)=(a.institution_id,a.offering_id,a.id,learner)
        WHERE (a.institution_id,a.offering_id)=(campus,target) AND a.published AND a.due_at<=statement_timestamp()
      ) work
      CROSS JOIN LATERAL (
        SELECT count(*) AS scored,round(100*avg(best.fraction),2) AS percent,
          count(*) FILTER (WHERE best.fraction<0.40) AS low
        FROM (
          SELECT max(a.score::numeric/a.maximum_marks) AS fraction FROM portal.quiz_attempts a
          JOIN portal.quizzes q ON (q.institution_id,q.offering_id,q.id)=(a.institution_id,a.offering_id,a.quiz_id)
          WHERE (a.institution_id,a.offering_id,a.user_id)=(campus,target,learner)
            AND q.published AND a.submitted_at<=statement_timestamp()
          GROUP BY a.quiz_id
        ) best
      ) quiz
      LEFT JOIN LATERAL (
        SELECT CASE WHEN l.internal_marks IS NOT NULL AND l.external_marks IS NOT NULL
          AND l.internal_limit IS NOT NULL AND l.external_limit IS NOT NULL
          THEN round(100*(l.internal_marks+l.external_marks)/nullif(l.internal_limit+l.external_limit,0),2)
          END AS percent
        FROM portal.term_results r LEFT JOIN portal.term_result_lines l
          ON (l.institution_id,l.result_id,l.offering_id)=(r.institution_id,r.id,target)
        WHERE (r.institution_id,r.user_id,r.semester_id)=(campus,learner,o.semester_id)
          AND r.published_at<=statement_timestamp()
        ORDER BY r.version DESC LIMIT 1
      ) marks ON true
      WHERE (o.institution_id,o.id)=(campus,target) AND o.published
    $$"""


MENTOR_INDICATORS = """CREATE OR REPLACE FUNCTION portal.staff_mentor_indicators(pupil uuid)
      RETURNS TABLE(student_id uuid, student text, roll_number text, program text, semester integer,
        attendance_percent numeric, overdue_assignments integer, attendance_risk boolean, assignment_risk boolean,
        overdue_fee boolean, low_quizzes bigint, low_marks bigint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT r.*,fees.overdue,academics.low_quizzes,academics.low_marks
      FROM portal.staff_mentor_report() r
      JOIN portal.staff_actor() me ON me.role='mentor'
      JOIN portal.students s ON (s.institution_id,s.id)=(me.institution_id,r.student_id)
      LEFT JOIN portal.academic_settings settings ON settings.institution_id=me.institution_id
      CROSS JOIN LATERAL (
        SELECT EXISTS (
          SELECT 1 FROM portal.fee_invoices i CROSS JOIN LATERAL portal.fee_position(i.institution_id,i.id) position
          WHERE (i.institution_id,i.user_id)=(s.institution_id,s.user_id) AND position.outstanding_paise>0
            AND i.due_on<(statement_timestamp() AT TIME ZONE coalesce(settings.timezone,'UTC'))::date
        ) AS overdue
      ) fees
      CROSS JOIN LATERAL (
        SELECT coalesce(sum(metrics.low_quizzes),0)::bigint AS low_quizzes,
          count(*) FILTER (WHERE metrics.marks_percent<40) AS low_marks
        FROM portal.enrollments e
        CROSS JOIN LATERAL portal.student_offering_metrics(e.institution_id,e.user_id,e.offering_id) metrics
        WHERE (e.institution_id,e.user_id)=(s.institution_id,s.user_id)
      ) academics
      WHERE pupil IS NULL OR s.id=pupil
    $$"""
