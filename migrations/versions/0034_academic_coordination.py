"""Add department-scoped faculty allocation and timetable publication."""

from alembic import op

revision = "0034_academic_coordination"
down_revision = "0033_hostel_transport"
branch_labels = None
depends_on = None

FUNCTIONS = (
    "coordinator_offerings()", "coordinator_faculty(uuid)", "coordinator_classes(uuid)",
    "set_faculty_allocation(uuid,uuid,boolean)",
    "save_coordinator_class(uuid,uuid,text,timestamptz,timestamptz,text,uuid,text,text,boolean)",
)

NOTIFICATION = """CHECK (
    (kind='submission' AND record_id IS NULL AND num_nonnulls(assignment_id,leave_request_id)=1)
 OR (kind='leave_decision' AND record_id IS NULL AND assignment_id IS NULL AND leave_request_id IS NOT NULL)
 OR (kind IN ('assignment_published','assignment_feedback') AND assignment_id IS NOT NULL
     AND leave_request_id IS NULL AND record_id IS NULL)
 OR (kind IN ('attendance_published','support_response','document_decision','payment_outcome',
             'result_published','announcement_published','course_published'{kinds})
     AND record_id IS NOT NULL AND num_nonnulls(assignment_id,leave_request_id)=0))"""


def upgrade():
    op.execute("""ALTER TABLE portal.class_sessions ADD COLUMN instructor_binding_id uuid,
      ADD COLUMN instructor_user_id uuid,
      ADD FOREIGN KEY(institution_id,instructor_user_id,instructor_binding_id)
        REFERENCES portal.staff_role_bindings(institution_id,user_id,id),
      ADD CHECK((instructor_binding_id IS NULL)=(instructor_user_id IS NULL))""")
    op.execute("""CREATE FUNCTION portal.coordinator_offerings()
      RETURNS TABLE(id uuid,title text,code text,department text,published boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT o.id,c.title,c.code,d.name,o.published FROM portal.staff_actor() me
      JOIN portal.staff_department_scope x
         ON (x.institution_id,x.user_id,x.binding_id)=(me.institution_id,me.user_id,me.binding_id)
      JOIN portal.departments d ON (d.institution_id,d.id)=(x.institution_id,x.department_id)
      JOIN portal.courses c ON (c.institution_id,c.department_id)=(d.institution_id,d.id)
      JOIN portal.course_offerings o ON (o.institution_id,o.course_id)=(c.institution_id,c.id)
      WHERE me.role='academic_coordinator' ORDER BY c.code,o.id
      $$""")
    op.execute("""CREATE FUNCTION portal.coordinator_faculty(offering uuid)
      RETURNS TABLE(binding_id uuid,user_id uuid,name text,role text,allocated boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT b.id,b.user_id,p.full_name,b.role,(x.offering_id IS NOT NULL)
      FROM portal.staff_actor() me JOIN portal.staff_role_bindings b USING(institution_id)
      JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(b.institution_id,b.user_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(b.institution_id,b.user_id)
      JOIN portal.users u ON u.id=b.user_id
      LEFT JOIN portal.staff_offering_scope x ON (x.institution_id,x.user_id,x.binding_id,x.offering_id)
        =(b.institution_id,b.user_id,b.id,offering)
      WHERE me.role='academic_coordinator' AND EXISTS (SELECT 1 FROM portal.coordinator_offerings() WHERE id=offering)
        AND b.role IN ('professor','assistant_professor') AND b.active AND p.active AND m.active AND u.active
      ORDER BY p.full_name,b.role,b.id LIMIT 200
      $$""")
    op.execute("""CREATE FUNCTION portal.coordinator_classes(offering uuid)
      RETURNS TABLE(id uuid,offering_id uuid,title text,starts_at timestamptz,ends_at timestamptz,
                    classroom text,instructor_binding_id uuid,instructor_name text,live_url text,status text,published boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT s.id,s.offering_id,s.title,s.starts_at,s.ends_at,s.classroom,s.instructor_binding_id,s.instructor_name,
             s.live_url,s.status,s.published
      FROM portal.staff_actor() me JOIN portal.class_sessions s USING(institution_id)
      JOIN portal.coordinator_offerings() o ON o.id=s.offering_id
      WHERE me.role='academic_coordinator' AND o.id=offering
      ORDER BY s.starts_at DESC,s.id LIMIT 100
      $$""")
    op.execute("""CREATE FUNCTION portal.set_faculty_allocation(offering uuid, binding uuid, enable boolean)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; target_user uuid;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='academic_coordinator';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended(me.institution_id::text||'academic-schedule',0));
      SELECT b.user_id INTO target_user FROM portal.coordinator_faculty(offering) v
      JOIN portal.staff_role_bindings b ON (b.institution_id,b.user_id,b.id)=(me.institution_id,v.user_id,v.binding_id)
      WHERE v.binding_id=binding;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF enable THEN
        INSERT INTO portal.staff_offering_scope VALUES(me.institution_id,target_user,binding,offering) ON CONFLICT DO NOTHING;
      ELSE
        IF EXISTS (SELECT 1 FROM portal.class_sessions s
          WHERE (s.institution_id,s.offering_id,s.instructor_binding_id,s.instructor_user_id)
                 =(me.institution_id,offering,binding,target_user)
            AND s.status<>'cancelled' AND s.ends_at>statement_timestamp()) THEN RETURN 'conflict'; END IF;
        DELETE FROM portal.staff_offering_scope
        WHERE (institution_id,user_id,binding_id,offering_id)=(me.institution_id,target_user,binding,offering);
      END IF;
      IF FOUND THEN
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'academic_coordination','faculty_allocation',
               offering,CASE WHEN enable THEN 'allocated' ELSE 'removed' END);
      END IF;
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.save_coordinator_class(target uuid, offering uuid, class_title text,
      starts timestamptz, ends timestamptz, room_name text, faculty uuid, meeting text, next_state text, visible boolean)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; existing portal.class_sessions%ROWTYPE; faculty_name text; faculty_user uuid;
            actual_state text; original_start timestamptz; previous boolean;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='academic_coordinator';
      IF NOT FOUND OR NOT EXISTS (SELECT 1 FROM portal.coordinator_offerings() o WHERE o.id=offering AND o.published)
      THEN RETURN 'missing'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended(me.institution_id::text||'academic-schedule',0));
      SELECT * INTO existing FROM portal.class_sessions WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
      previous := FOUND;
      IF previous AND existing.offering_id<>offering THEN RETURN 'missing'; END IF;
      IF previous AND next_state='cancelled' AND faculty=existing.instructor_binding_id THEN
        faculty_name := existing.instructor_name;
        faculty_user := existing.instructor_user_id;
      ELSIF faculty IS NOT NULL THEN
        SELECT p.full_name,p.user_id INTO faculty_name,faculty_user
        FROM portal.coordinator_faculty(offering) f
        JOIN portal.staff_role_bindings b ON (b.institution_id,b.user_id,b.id)=(me.institution_id,f.user_id,f.binding_id)
        JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(b.institution_id,b.user_id)
        WHERE f.binding_id=faculty AND f.allocated;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
      END IF;
      IF previous AND (existing.title,existing.starts_at,existing.ends_at,existing.published)
          =(class_title,starts,ends,visible) AND existing.classroom IS NOT DISTINCT FROM room_name
          AND existing.instructor_binding_id IS NOT DISTINCT FROM faculty AND existing.live_url IS NOT DISTINCT FROM meeting
          AND (existing.status=next_state OR (existing.status='rescheduled' AND next_state='scheduled'))
      THEN RETURN 'ok'; END IF;
      IF previous AND (existing.attendance_published_at IS NOT NULL OR (existing.published AND NOT visible))
      THEN RETURN 'conflict'; END IF;
      IF ends<=starts OR next_state NOT IN ('scheduled','cancelled')
         OR (next_state='cancelled' AND NOT previous)
         OR (next_state='scheduled' AND starts<=statement_timestamp()) THEN RETURN 'invalid'; END IF;
      IF visible AND next_state<>'cancelled' AND (
        EXISTS (SELECT 1 FROM portal.class_sessions s WHERE s.institution_id=me.institution_id AND s.id<>target
          AND s.published AND s.status<>'cancelled' AND s.starts_at<ends AND s.ends_at>starts
          AND (s.offering_id=offering OR (room_name IS NOT NULL AND lower(s.classroom)=lower(room_name))
            OR (faculty_user IS NOT NULL AND s.instructor_user_id=faculty_user)))
        OR EXISTS (SELECT 1 FROM portal.exam_sessions e WHERE e.institution_id=me.institution_id
          AND e.published_at IS NOT NULL AND e.status<>'cancelled' AND e.starts_at<ends AND e.ends_at>starts
          AND (e.offering_id=offering OR (room_name IS NOT NULL AND lower(e.room)=lower(room_name)))))
      THEN RETURN 'conflict'; END IF;
      actual_state := next_state;
      original_start := existing.original_starts_at;
      IF previous AND existing.published AND next_state='scheduled' AND
        (existing.starts_at<>starts OR existing.ends_at<>ends OR existing.status='rescheduled') THEN
        actual_state := 'rescheduled';
        original_start := coalesce(existing.original_starts_at,existing.starts_at);
      END IF;
      INSERT INTO portal.class_sessions(institution_id,offering_id,id,reference,title,starts_at,ends_at,
        original_starts_at,instructor_name,instructor_binding_id,instructor_user_id,classroom,live_url,status,published)
      VALUES(me.institution_id,offering,target,target::text,class_title,starts,ends,original_start,faculty_name,faculty,
             faculty_user,room_name,meeting,actual_state,visible)
      ON CONFLICT(institution_id,id) DO UPDATE SET title=EXCLUDED.title,starts_at=EXCLUDED.starts_at,
        ends_at=EXCLUDED.ends_at,original_starts_at=EXCLUDED.original_starts_at,instructor_name=EXCLUDED.instructor_name,
        instructor_binding_id=EXCLUDED.instructor_binding_id,instructor_user_id=EXCLUDED.instructor_user_id,
        classroom=EXCLUDED.classroom,live_url=EXCLUDED.live_url,status=EXCLUDED.status,published=EXCLUDED.published;
      IF visible THEN
        INSERT INTO portal.notifications(institution_id,user_id,event_key,kind,record_id)
        SELECT e.institution_id,e.user_id,gen_random_uuid(),'timetable_changed',target
        FROM portal.enrollments e WHERE (e.institution_id,e.offering_id)=(me.institution_id,offering);
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'academic_coordination','timetable',target,
             CASE WHEN previous THEN CASE WHEN existing.published THEN existing.status ELSE 'draft' END END,
             CASE WHEN visible THEN actual_state ELSE 'draft' END);
      RETURN 'ok';
    END $$""")
    op.execute("ALTER TABLE portal.notifications DROP CONSTRAINT notifications_check, ADD CONSTRAINT notifications_check "
               + NOTIFICATION.format(kinds=",'timetable_changed'"))
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM portal.notifications WHERE kind='timetable_changed')
      THEN RAISE EXCEPTION 'Preserve the published timetable history before downgrading'; END IF; END $$""")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("ALTER TABLE portal.notifications DROP CONSTRAINT notifications_check, ADD CONSTRAINT notifications_check "
               + NOTIFICATION.format(kinds=""))
    op.execute("ALTER TABLE portal.class_sessions DROP COLUMN instructor_binding_id, DROP COLUMN instructor_user_id")
