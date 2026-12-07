"""Institution-scoped Management analytics over shared operational records."""

from alembic import op

revision = "0044_management_analytics"
down_revision = "0043_faculty_dashboard"
branch_labels = None
depends_on = None

SIGNATURE = "management_analytics(text,text)"


def upgrade():
    op.execute("""CREATE FUNCTION portal.management_analytics(topic text, dimension text)
      RETURNS TABLE(group_key text,label text,metrics jsonb)
      LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE campus uuid;
    BEGIN
      SELECT me.institution_id INTO campus FROM portal.staff_actor() me WHERE me.role='management';
      IF NOT FOUND THEN RETURN; END IF;

      IF topic='students' AND dimension IS NULL THEN
        RETURN QUERY SELECT p.id::text,p.code||' · '||p.name,jsonb_build_object('students',count(s.user_id))
        FROM portal.programs p LEFT JOIN portal.students s ON (s.institution_id,s.program_id)=(p.institution_id,p.id)
        WHERE p.institution_id=campus GROUP BY p.id,p.code,p.name;
      ELSIF topic='students' THEN
        RETURN QUERY SELECT s.semester::text,'Semester '||s.semester,jsonb_build_object('students',count(*))
        FROM portal.students s WHERE s.institution_id=campus AND s.program_id::text=dimension GROUP BY s.semester;

      ELSIF topic='teaching' THEN
        RETURN QUERY WITH activity AS (
          SELECT o.id,o.published,c.title,c.code,c.department_id,c.id AS course_id,
                 coalesce(e.total,0) AS enrollments,coalesce(a.total,0) AS attendance_due
          FROM portal.course_offerings o JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
          LEFT JOIN LATERAL (
            SELECT count(*) total FROM portal.enrollments e WHERE (e.institution_id,e.offering_id)=(campus,o.id)
          ) e ON o.published
          LEFT JOIN LATERAL (
            SELECT count(*) total FROM portal.class_sessions s WHERE (s.institution_id,s.offering_id)=(campus,o.id)
              AND s.published AND s.status<>'cancelled' AND s.starts_at<=statement_timestamp()
              AND s.attendance_published_at IS NULL
          ) a ON o.published
          WHERE o.institution_id=campus AND (dimension IS NULL OR c.department_id::text=dimension)
        ), groups AS (
          SELECT d.id::text AS key,d.code||' · '||d.name AS name,a.published,a.enrollments,a.attendance_due
          FROM portal.departments d LEFT JOIN activity a ON a.department_id=d.id
          WHERE d.institution_id=campus AND dimension IS NULL
          UNION ALL
          SELECT a.course_id::text,a.code||' · '||a.title,a.published,a.enrollments,a.attendance_due
          FROM activity a WHERE dimension IS NOT NULL
        )
        SELECT g.key,g.name,jsonb_build_object('published_offerings',count(*) FILTER(WHERE g.published),
          'unpublished_offerings',count(*) FILTER(WHERE NOT g.published),
          'enrollments',coalesce(sum(g.enrollments),0),'attendance_due',coalesce(sum(g.attendance_due),0))
        FROM groups g GROUP BY g.key,g.name;

      ELSIF topic='staffing' THEN
        RETURN QUERY SELECT b.role,b.role,jsonb_build_object('active_staff',count(DISTINCT b.user_id),
          'course_allocations',sum((SELECT count(*) FROM portal.staff_offering_scope x
            WHERE (x.institution_id,x.user_id,x.binding_id)=(campus,b.user_id,b.id))),
          'mentee_allocations',sum((SELECT count(*) FROM portal.staff_mentee_scope x
            WHERE (x.institution_id,x.user_id,x.binding_id)=(campus,b.user_id,b.id))))
        FROM portal.staff_role_bindings b JOIN portal.staff_profiles p USING(institution_id,user_id)
        JOIN portal.memberships m USING(institution_id,user_id) JOIN portal.users u ON u.id=b.user_id
        WHERE b.institution_id=campus AND b.active AND p.active AND m.active AND u.active
        GROUP BY b.role;

      ELSIF topic='admissions' AND dimension IS NULL THEN
        RETURN QUERY SELECT a.stage,a.stage,jsonb_build_object('applications',count(*))
        FROM portal.admissions a WHERE a.institution_id=campus GROUP BY a.stage;
      ELSIF topic='admissions' THEN
        RETURN QUERY SELECT p.id::text,p.code||' · '||p.name,jsonb_build_object('applications',count(*))
        FROM portal.admissions a JOIN portal.programs p ON (p.institution_id,p.id)=(a.institution_id,a.program_id)
        WHERE a.institution_id=campus AND a.stage=dimension GROUP BY p.id,p.code,p.name;

      ELSIF topic='fees' THEN
        RETURN QUERY WITH ledger AS (
          SELECT p.id AS program_id,p.code||' · '||p.name AS program,
                 CASE WHEN f.outstanding_paise<=0 THEN 'settled'
                      WHEN i.due_on>=current_date THEN 'current'
                      WHEN current_date-i.due_on<=30 THEN 'overdue_1_30'
                      WHEN current_date-i.due_on<=60 THEN 'overdue_31_60'
                      ELSE 'overdue_61_plus' END AS bucket, f.*
          FROM portal.fee_invoices i JOIN portal.students s USING(institution_id,user_id)
          JOIN portal.programs p ON (p.institution_id,p.id)=(s.institution_id,s.program_id)
          CROSS JOIN LATERAL portal.fee_position(campus,i.id) f WHERE i.institution_id=campus
        ), groups AS (
          SELECT CASE WHEN dimension IS NULL THEN l.bucket ELSE l.program_id::text END AS key,
                 CASE WHEN dimension IS NULL THEN l.bucket ELSE l.program END AS name,l.*
          FROM ledger l WHERE dimension IS NULL OR l.bucket=dimension
        )
        SELECT g.key,g.name,jsonb_build_object('invoices',count(*),'face_paise',sum(g.face_paise)::text,
          'credits_paise',sum(g.credits_paise)::text,'refunds_paise',sum(g.refunds_paise)::text,
          'net_paid_paise',sum(g.net_paid_paise)::text,
          'outstanding_paise',sum(greatest(g.outstanding_paise,0))::text)
        FROM groups g GROUP BY g.key,g.name;

      ELSIF topic='results' THEN
        RETURN QUERY WITH current_results AS (
          SELECT DISTINCT ON (r.user_id,r.semester_id) r.user_id,r.semester_id,r.sgpa,r.gpa_scale
          FROM portal.term_results r WHERE r.institution_id=campus AND r.published_at<=statement_timestamp()
            AND (dimension IS NULL OR r.semester_id::text=dimension)
          ORDER BY r.user_id,r.semester_id,r.version DESC,r.id
        ), groups AS (
          SELECT CASE WHEN dimension IS NULL THEN t.id ELSE p.id END AS key,
            CASE WHEN dimension IS NULL THEN y.label||' · '||t.label ELSE p.code||' · '||p.name END AS name,
            r.sgpa,r.gpa_scale
          FROM current_results r JOIN portal.students s ON (s.institution_id,s.user_id)=(campus,r.user_id)
          JOIN portal.programs p ON (p.institution_id,p.id)=(s.institution_id,s.program_id)
          JOIN portal.semesters t ON (t.institution_id,t.id)=(campus,r.semester_id)
          JOIN portal.academic_years y ON (y.institution_id,y.id)=(t.institution_id,t.academic_year_id)
        )
        SELECT g.key::text,g.name,jsonb_build_object('published_results',count(*),'results_with_sgpa',count(g.sgpa),
          'mean_percent_of_gpa_scale',round(avg(100*g.sgpa/g.gpa_scale),2))
        FROM groups g GROUP BY g.key,g.name;

      ELSIF topic='risk' THEN
        RETURN QUERY SELECT p.id::text,p.code||' · '||p.name,jsonb_build_object(
          'students_at_risk',count(DISTINCT n.student_user_id),
          'attendance_risk',count(DISTINCT n.student_user_id) FILTER(WHERE n.kind='attendance'),
          'assignments_risk',count(DISTINCT n.student_user_id) FILTER(WHERE n.kind='assignments'))
        FROM portal.mentor_risk_notices n
        JOIN portal.staff_mentee_scope x USING(institution_id,user_id,binding_id,student_user_id)
        JOIN portal.staff_role_bindings b ON (b.institution_id,b.user_id,b.id)=(x.institution_id,x.user_id,x.binding_id)
        JOIN portal.staff_profiles sp ON (sp.institution_id,sp.user_id)=(b.institution_id,b.user_id)
        JOIN portal.memberships m ON (m.institution_id,m.user_id)=(b.institution_id,b.user_id)
        JOIN portal.users u ON u.id=b.user_id
        JOIN portal.students s ON (s.institution_id,s.user_id)=(x.institution_id,x.student_user_id)
        JOIN portal.programs p ON (p.institution_id,p.id)=(s.institution_id,s.program_id)
        WHERE n.institution_id=campus AND n.cleared_at IS NULL
          AND b.role='mentor' AND b.active AND sp.active AND m.active AND u.active
        GROUP BY p.id,p.code,p.name;

      ELSIF topic='activity' THEN
        RETURN QUERY WITH month_bounds AS (
          SELECT date_trunc('month',statement_timestamp() AT TIME ZONE 'UTC') AS newest
        )
        SELECT to_char(month.start_at,'YYYY-MM'),to_char(month.start_at,'YYYY-MM'),
          jsonb_build_object('applications_created',(SELECT count(*) FROM portal.admissions a
            WHERE a.institution_id=campus AND a.created_at>=period.start_utc AND a.created_at<period.end_utc),
          'student_records_created',(SELECT count(*) FROM portal.students s
            WHERE s.institution_id=campus AND s.created_at>=period.start_utc AND s.created_at<period.end_utc),
          'gross_settlements_paise',(SELECT coalesce(sum(p.amount_paise),0)::text FROM portal.fee_payments p
            WHERE p.institution_id=campus AND p.status='settled'
              AND p.verified_at>=period.start_utc AND p.verified_at<period.end_utc))
        FROM month_bounds b
        CROSS JOIN LATERAL generate_series(b.newest-interval '11 months',b.newest,interval '1 month') month(start_at)
        CROSS JOIN LATERAL (SELECT month.start_at AT TIME ZONE 'UTC' AS start_utc,
          (month.start_at+interval '1 month') AT TIME ZONE 'UTC' AS end_utc) period;
      END IF;
    END $$""")
    op.execute("""CREATE FUNCTION portal.management_analytics_summary() RETURNS jsonb
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT jsonb_build_object(
        'active_applications',(SELECT count(*) FROM portal.admissions a
          WHERE a.institution_id=me.institution_id AND a.stage NOT IN ('rejected','enrolled')),
        'students_at_risk',(SELECT coalesce(sum((r.metrics->>'students_at_risk')::bigint),0)
          FROM portal.management_analytics('risk',NULL) r),
        'overdue_paise',(SELECT coalesce(sum((r.metrics->>'outstanding_paise')::numeric),0)::text
          FROM portal.management_analytics('fees',NULL) r WHERE r.group_key LIKE 'overdue_%'),
        'open_operations',(SELECT coalesce(sum(w.total),0) FROM portal.management_work_counts() w))
      FROM portal.staff_actor() me WHERE me.role='management'
    $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.management_analytics_summary() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.management_analytics_summary() TO portal_app")
    op.execute(f"REVOKE ALL ON FUNCTION portal.{SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION portal.{SIGNATURE} TO portal_app")


def downgrade():
    op.execute("DROP FUNCTION portal.management_analytics_summary()")
    op.execute(f"DROP FUNCTION portal.{SIGNATURE}")
