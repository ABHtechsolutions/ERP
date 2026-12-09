"""Deliver background quiz and marks signals through the existing mentor inbox."""

from alembic import op

revision = "0078_mentor_academic_notices"
down_revision = "0077_staff_policy_coverage"
branch_labels = None
depends_on = None

ACTIVE_MENTORS = """
  JOIN portal.staff_role_bindings b ON (b.institution_id,b.user_id,b.id)=(x.institution_id,x.user_id,x.binding_id)
  JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(b.institution_id,b.user_id)
  JOIN portal.memberships m ON (m.institution_id,m.user_id)=(b.institution_id,b.user_id)
  JOIN portal.institutions i ON i.id=b.institution_id
  JOIN portal.users u ON u.id=b.user_id
"""
ACTIVE = "b.role='mentor' AND b.active AND p.active AND m.active AND i.active AND u.active"

ACADEMIC_JOIN = """        LEFT JOIN portal.academic_alert_policy academic ON academic.institution_id=x.institution_id
        CROSS JOIN LATERAL (
          SELECT coalesce(bool_or(metrics.low_quizzes>0),false) AS quizzes,
            coalesce(bool_or(metrics.marks_percent<coalesce(academic.marks_percent,40)),false) AS marks
          FROM portal.enrollments e
          CROSS JOIN LATERAL portal.student_offering_metrics(e.institution_id,e.user_id,e.offering_id) metrics
          WHERE (e.institution_id,e.user_id)=(x.institution_id,x.student_user_id)
        ) academic_risk
"""

ACADEMIC_SIGNALS = """          UNION ALL
          SELECT 'quizzes' WHERE academic_risk.quizzes
          UNION ALL
          SELECT 'marks' WHERE academic_risk.marks
"""


def replace_worker(academic_join, academic_signals):
    op.execute(f"""CREATE OR REPLACE FUNCTION portal.refresh_mentor_risk_notices() RETURNS void
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    BEGIN
      PERFORM pg_advisory_xact_lock(410042);
      WITH signals AS MATERIALIZED (
        SELECT x.institution_id,x.user_id,x.binding_id,x.student_user_id,signal.kind
        FROM portal.staff_mentee_scope x {ACTIVE_MENTORS}
        LEFT JOIN portal.academic_settings cfg ON cfg.institution_id=x.institution_id
        LEFT JOIN portal.mentor_risk_settings risk ON risk.institution_id=x.institution_id
{academic_join}        CROSS JOIN LATERAL (
          SELECT 'attendance' AS kind WHERE cfg.minimum_attendance > (
            SELECT round(100*avg(a.credit),2) FROM portal.attendance_marks a
            JOIN portal.class_sessions c ON (c.institution_id,c.offering_id,c.id)=(a.institution_id,a.offering_id,a.session_id)
            WHERE (a.institution_id,a.user_id)=(x.institution_id,x.student_user_id)
              AND c.attendance_published_at<=statement_timestamp()
          )
          UNION ALL
          SELECT 'assignments' WHERE risk.overdue_assignment_threshold <= (
            SELECT count(*) FROM portal.enrollments e
            JOIN portal.course_offerings o ON (o.institution_id,o.id)=(e.institution_id,e.offering_id)
            JOIN portal.assignments a ON (a.institution_id,a.offering_id)=(o.institution_id,o.id)
            WHERE (e.institution_id,e.user_id)=(x.institution_id,x.student_user_id)
              AND o.published AND a.published AND a.due_at<statement_timestamp()
              AND NOT EXISTS (SELECT 1 FROM portal.assignment_submissions s
                WHERE (s.institution_id,s.assignment_id,s.user_id)=(a.institution_id,a.id,e.user_id))
          )
{academic_signals}        ) signal WHERE {ACTIVE}
      ), cleared AS (
        UPDATE portal.mentor_risk_notices n SET cleared_at=statement_timestamp()
        WHERE n.cleared_at IS NULL AND NOT EXISTS (SELECT 1 FROM signals s
          WHERE (s.institution_id,s.user_id,s.binding_id,s.student_user_id,s.kind)=
                (n.institution_id,n.user_id,n.binding_id,n.student_user_id,n.kind))
      )
      INSERT INTO portal.mentor_risk_notices(institution_id,user_id,binding_id,student_user_id,kind)
      SELECT * FROM signals ON CONFLICT DO NOTHING;
    END $$""")


def upgrade():
    op.execute("""ALTER TABLE portal.mentor_risk_notices DROP CONSTRAINT mentor_risk_notices_kind_check,
      ADD CONSTRAINT mentor_risk_notices_kind_check CHECK(kind IN ('attendance','assignments','quizzes','marks'))""")
    replace_worker(ACADEMIC_JOIN, ACADEMIC_SIGNALS)


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS(SELECT 1 FROM portal.mentor_risk_notices WHERE kind IN ('quizzes','marks'))
      THEN RAISE EXCEPTION 'Preserve academic risk notice history before downgrading'; END IF;
    END $$""")
    replace_worker("", "")
    op.execute("""ALTER TABLE portal.mentor_risk_notices DROP CONSTRAINT mentor_risk_notices_kind_check,
      ADD CONSTRAINT mentor_risk_notices_kind_check CHECK(kind IN ('attendance','assignments'))""")
