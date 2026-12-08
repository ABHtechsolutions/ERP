"""Report student performance, program-semester groups and mentor indicators."""

from alembic import op

revision = "0064_student_reporting"
down_revision = "0063_staff_reporting"
branch_labels = None
depends_on = None

PUBLIC_REPORTS = (
    "staff_student_courses(uuid,uuid)", "management_student_batches()",
    "management_batch_students(uuid,integer)", "staff_mentor_indicators(uuid)",
    "audit_student_reporting(text,uuid)",
)


def upgrade():
    op.execute("""CREATE FUNCTION portal.student_offering_metrics(campus uuid, learner uuid, target uuid)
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
    $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.student_offering_metrics(uuid,uuid,uuid) FROM PUBLIC")
    op.execute("""CREATE FUNCTION portal.staff_student_courses(target uuid,pupil uuid)
      RETURNS TABLE(offering_id uuid, student_id uuid, student text, roll_number text, course text, term text,
        attendance_percent numeric, assignments_due bigint, assignments_submitted bigint,
        quizzes_scored bigint, quiz_percent numeric, low_quizzes bigint, marks_percent numeric)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      WITH actor AS MATERIALIZED (SELECT * FROM portal.staff_actor()),
      teaching AS MATERIALIZED (SELECT * FROM portal.teaching_scope())
      SELECT o.id,s.id,s.full_name,s.roll_number,c.code || ' · ' || c.title,t.label,metrics.*
      FROM actor me JOIN portal.students s ON s.institution_id=me.institution_id
      JOIN portal.enrollments e ON (e.institution_id,e.user_id)=(s.institution_id,s.user_id)
      JOIN portal.course_offerings o ON (o.institution_id,o.id)=(e.institution_id,e.offering_id)
      JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
      JOIN portal.semesters t ON (t.institution_id,t.id)=(o.institution_id,o.semester_id)
      CROSS JOIN LATERAL portal.student_offering_metrics(s.institution_id,s.user_id,o.id) metrics
      WHERE o.published AND (target IS NOT NULL OR pupil IS NOT NULL)
        AND (target IS NULL OR target=o.id) AND (pupil IS NULL OR pupil=s.id)
        AND (me.role='management'
          OR (me.role='mentor' AND target IS NULL AND pupil IS NOT NULL AND EXISTS (
            SELECT 1 FROM portal.staff_mentee_scope x
            WHERE (x.institution_id,x.user_id,x.binding_id,x.student_user_id)=
                  (me.institution_id,me.user_id,me.binding_id,s.user_id)))
          OR (target IS NOT NULL AND EXISTS (
          SELECT 1 FROM teaching x WHERE (x.institution_id,x.offering_id)=(o.institution_id,o.id))))
    $$""")
    op.execute("""CREATE FUNCTION portal.management_student_batches()
      RETURNS TABLE(program_id uuid, program text, semester smallint, students bigint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT p.id,p.name,s.semester,count(*) FROM portal.staff_actor() me
      JOIN portal.students s ON s.institution_id=me.institution_id
      JOIN portal.programs p ON (p.institution_id,p.id)=(s.institution_id,s.program_id)
      WHERE me.role='management' GROUP BY p.id,p.name,s.semester
    $$""")
    op.execute("""CREATE FUNCTION portal.management_batch_students(program uuid, cohort integer)
      RETURNS TABLE(student_id uuid, student text, roll_number text, program_name text, semester smallint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT s.id,s.full_name,s.roll_number,p.name,s.semester FROM portal.staff_actor() me
      JOIN portal.students s ON s.institution_id=me.institution_id
      JOIN portal.programs p ON (p.institution_id,p.id)=(s.institution_id,s.program_id)
      WHERE me.role='management' AND s.program_id=program AND s.semester=cohort
    $$""")
    op.execute("""CREATE FUNCTION portal.staff_mentor_indicators(pupil uuid)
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
    $$""")
    op.execute("""CREATE FUNCTION portal.audit_student_reporting(report text,target uuid) RETURNS void
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      SELECT institution_id,user_id,binding_id,role,'reporting','export',coalesce(target,institution_id),report
      FROM portal.staff_actor()
      WHERE (report IN ('student-batches','batch-students','student-academics') AND role='management')
        OR (report IN ('mentor-alerts','mentee-course-history') AND role='mentor')
        OR (report='course-students' AND role IN ('management','hod','academic_coordinator','professor','assistant_professor'))
    $$""")
    for signature in PUBLIC_REPORTS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    for signature in reversed(PUBLIC_REPORTS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP FUNCTION portal.student_offering_metrics(uuid,uuid,uuid)")
