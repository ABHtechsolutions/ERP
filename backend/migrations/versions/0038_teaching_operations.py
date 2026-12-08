"""Add curriculum review, scoped attendance corrections and course discussion moderation."""

from alembic import op

revision = "0038_teaching_operations"
down_revision = "0037_marks_workflow"
branch_labels = None
depends_on = None

FUNCTIONS = (
    "teaching_scope()", "curriculum_courses()", "curriculum_queue()",
    "submit_curriculum(uuid,uuid,text,jsonb)", "decide_curriculum(uuid,boolean,text)",
    "staff_correction_queue()", "staff_correct_mark(uuid,uuid,uuid,text,numeric,text,numeric,text)",
    "staff_discussions(uuid)", "moderate_discussion(uuid,uuid,text,text)",
)


def upgrade():
    op.execute("""CREATE FUNCTION portal.teaching_scope()
      RETURNS TABLE(institution_id uuid,offering_id uuid,course_id uuid)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT me.institution_id,o.id,o.course_id FROM portal.staff_actor() me
      JOIN portal.course_offerings o USING(institution_id)
      JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
      WHERE (me.role IN ('professor','assistant_professor') AND EXISTS (
        SELECT 1 FROM portal.staff_offering_scope x WHERE
        (x.institution_id,x.user_id,x.binding_id,x.offering_id)=(me.institution_id,me.user_id,me.binding_id,o.id)))
      OR (me.role IN ('hod','academic_coordinator') AND EXISTS (
        SELECT 1 FROM portal.staff_department_scope x WHERE
        (x.institution_id,x.user_id,x.binding_id,x.department_id)=(me.institution_id,me.user_id,me.binding_id,c.department_id)))
      $$""")
    op.execute("""CREATE TABLE portal.curriculum_changes (
      institution_id uuid NOT NULL, id uuid NOT NULL, course_id uuid NOT NULL, offering_id uuid NOT NULL,
      author_id uuid NOT NULL, kind text NOT NULL CHECK(kind IN ('syllabus','unit','lesson','material')),
      payload jsonb NOT NULL, status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
      reviewer_id uuid, review_reason text, created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
      PRIMARY KEY(institution_id,id),
      FOREIGN KEY(institution_id,offering_id,course_id) REFERENCES portal.course_offerings(institution_id,id,course_id),
      FOREIGN KEY(institution_id,author_id) REFERENCES portal.memberships,
      FOREIGN KEY(institution_id,reviewer_id) REFERENCES portal.memberships,
      CHECK(reviewer_id IS NULL OR reviewer_id<>author_id)
      )""")
    op.execute("ALTER TABLE portal.curriculum_changes ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE UNIQUE INDEX one_pending_curriculum_change ON portal.curriculum_changes(institution_id,course_id)
                  WHERE status='pending'""")
    add_curriculum()
    add_corrections()
    add_discussions()
    for fn in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{fn} TO portal_app")


def add_curriculum():
    op.execute("""CREATE FUNCTION portal.curriculum_courses()
      RETURNS TABLE(offering_id uuid,title text,syllabus text,units jsonb)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT sc.offering_id,c.title,c.syllabus,coalesce((
        SELECT jsonb_agg(jsonb_build_object('id',u.id,'title',u.title,'position',u.position,'lessons',coalesce((
          SELECT jsonb_agg(jsonb_build_object('id',l.id,'title',l.title,'position',l.position,'body',l.body,
            'published',l.published,'media_type',l.media_type,'media_url',l.media_url,
            'materials',coalesce((SELECT jsonb_agg(jsonb_build_object('id',m.id,'filename',m.filename)
              ORDER BY m.filename) FROM portal.materials m
              WHERE (m.institution_id,m.lesson_id)=(l.institution_id,l.id)),'[]'::jsonb))
              ORDER BY l.position) FROM portal.lessons l WHERE (l.institution_id,l.unit_id)=(u.institution_id,u.id)
        ),'[]'::jsonb)) ORDER BY u.position) FROM portal.units u
        WHERE (u.institution_id,u.course_id)=(c.institution_id,c.id)
      ),'[]'::jsonb)
      FROM portal.teaching_scope() sc JOIN portal.courses c ON (c.institution_id,c.id)=(sc.institution_id,sc.course_id)
      ORDER BY c.title,sc.offering_id LIMIT 100
      $$""")
    op.execute("""CREATE FUNCTION portal.curriculum_queue()
      RETURNS TABLE(id uuid,offering_id uuid,course text,kind text,status text,payload jsonb,review_reason text,may_review boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT k.id,k.offering_id,c.title,k.kind,k.status,k.payload,k.review_reason,
        me.role IN ('hod','academic_coordinator') AND k.author_id<>me.user_id AND k.status='pending'
      FROM portal.staff_actor() me JOIN portal.curriculum_changes k USING(institution_id)
      JOIN portal.courses c ON (c.institution_id,c.id)=(k.institution_id,k.course_id)
      JOIN portal.teaching_scope() sc ON (sc.institution_id,sc.offering_id)=(k.institution_id,k.offering_id)
      WHERE k.author_id=me.user_id OR me.role IN ('hod','academic_coordinator')
      ORDER BY k.created_at DESC,k.id LIMIT 100
      $$""")
    op.execute("""CREATE FUNCTION portal.submit_curriculum(target uuid, offering uuid, change_kind text, content jsonb)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; course uuid; old portal.curriculum_changes%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role IN ('professor','assistant_professor','hod','academic_coordinator');
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT sc.course_id INTO course FROM portal.teaching_scope() sc WHERE sc.offering_id=offering;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF me.role='assistant_professor' AND change_kind IN ('syllabus','unit') THEN RETURN 'missing'; END IF;
      IF EXISTS(SELECT 1 FROM portal.course_offerings o
         WHERE (o.institution_id,o.course_id)=(me.institution_id,course) AND o.published
         AND NOT EXISTS(SELECT 1 FROM portal.teaching_scope() sc WHERE sc.offering_id=o.id))
      THEN RETURN 'missing'; END IF;
      INSERT INTO portal.curriculum_changes(institution_id,id,course_id,offering_id,author_id,kind,payload)
        VALUES(me.institution_id,target,course,offering,me.user_id,change_kind,content) ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN
        SELECT * INTO old FROM portal.curriculum_changes WHERE (institution_id,id)=(me.institution_id,target);
        IF FOUND AND (old.offering_id,old.author_id,old.kind,old.payload)=(offering,me.user_id,change_kind,content)
        THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'curriculum','submit',target,'pending');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.decide_curriculum(target uuid, approve boolean, reason text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; item portal.curriculum_changes%ROWTYPE; content jsonb; identifier uuid; parent uuid; outcome text;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role IN ('hod','academic_coordinator');
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT k.* INTO item FROM portal.curriculum_changes k
        JOIN portal.teaching_scope() sc ON (sc.institution_id,sc.offering_id)=(k.institution_id,k.offering_id)
        WHERE k.id=target AND k.author_id<>me.user_id FOR UPDATE OF k;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      outcome:=CASE WHEN approve THEN 'approved' ELSE 'rejected' END;
      IF item.status=outcome AND item.reviewer_id=me.user_id AND item.review_reason=reason THEN RETURN 'ok'; END IF;
      IF item.status<>'pending' THEN RETURN 'conflict'; END IF;
      IF approve THEN
        PERFORM 1 FROM portal.courses WHERE (institution_id,id)=(me.institution_id,item.course_id) FOR UPDATE;
        content:=item.payload;
        identifier:=(content->>'id')::uuid;
        parent:=(content->>'parent_id')::uuid;
        BEGIN
          CASE item.kind
          WHEN 'syllabus' THEN UPDATE portal.courses SET syllabus=content->>'body'
            WHERE (institution_id,id)=(me.institution_id,item.course_id);
          WHEN 'unit' THEN
            INSERT INTO portal.units AS u(institution_id,id,course_id,position,title)
            VALUES(me.institution_id,identifier,item.course_id,(content->>'position')::int,content->>'title')
            ON CONFLICT(institution_id,id) DO UPDATE SET position=EXCLUDED.position,title=EXCLUDED.title
              WHERE u.course_id=EXCLUDED.course_id;
          WHEN 'lesson' THEN
            IF NOT EXISTS (SELECT 1 FROM portal.units u WHERE (u.institution_id,u.id,u.course_id)
               =(me.institution_id,parent,item.course_id)) THEN RETURN 'invalid'; END IF;
            INSERT INTO portal.lessons AS l(institution_id,id,unit_id,course_id,position,title,body,published,media_type,media_url)
            VALUES(me.institution_id,identifier,parent,item.course_id,(content->>'position')::int,
                   content->>'title',content->>'body',true,content->>'media_type',content->>'media_url')
            ON CONFLICT(institution_id,id) DO UPDATE SET position=EXCLUDED.position,title=EXCLUDED.title,
              body=EXCLUDED.body,published=true,media_type=EXCLUDED.media_type,media_url=EXCLUDED.media_url
              WHERE (l.course_id,l.unit_id)=(EXCLUDED.course_id,EXCLUDED.unit_id);
          WHEN 'material' THEN
            IF NOT EXISTS (SELECT 1 FROM portal.lessons l WHERE (l.institution_id,l.id,l.course_id)
               =(me.institution_id,parent,item.course_id)) THEN RETURN 'invalid'; END IF;
            INSERT INTO portal.materials AS m(institution_id,id,lesson_id,filename,content)
              VALUES(me.institution_id,identifier,parent,content->>'filename',content->>'body')
            ON CONFLICT(institution_id,id) DO UPDATE SET filename=EXCLUDED.filename,content=EXCLUDED.content
              WHERE m.lesson_id=EXCLUDED.lesson_id;
          END CASE;
          IF NOT FOUND THEN RETURN 'conflict'; END IF;
        EXCEPTION WHEN unique_violation THEN RETURN 'conflict';
        END;
      END IF;
      UPDATE portal.curriculum_changes SET status=outcome,reviewer_id=me.user_id,review_reason=reason
        WHERE (institution_id,id)=(me.institution_id,target);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'curriculum','review',target,'pending',outcome);
      RETURN 'ok';
    END $$""")


def add_corrections():
    op.execute("""CREATE FUNCTION portal.staff_correction_queue()
      RETURNS TABLE(session_id uuid,student_id uuid,student text,course text,starts_at timestamptz,status text,credit numeric)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT m.session_id,m.user_id,s.full_name,c.title,e.starts_at,m.status,m.credit
      FROM portal.staff_actor() me JOIN portal.attendance_marks m USING(institution_id)
      JOIN portal.teaching_scope() sc ON (sc.institution_id,sc.offering_id)=(m.institution_id,m.offering_id)
      JOIN portal.class_sessions e ON (e.institution_id,e.offering_id,e.id)=(m.institution_id,m.offering_id,m.session_id)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(m.institution_id,m.user_id)
      JOIN portal.courses c ON (c.institution_id,c.id)=(sc.institution_id,sc.course_id)
      WHERE me.role IN ('hod','academic_coordinator') AND e.published AND e.attendance_published_at IS NOT NULL
        AND m.user_id<>me.user_id ORDER BY e.starts_at DESC,m.session_id,m.user_id LIMIT 200
      $$""")
    op.execute("""CREATE FUNCTION portal.staff_correct_mark(operation uuid, session uuid, learner uuid,
      prior_status text, prior_credit numeric, next_status text, next_credit numeric, reason text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; mark portal.attendance_marks%ROWTYPE; old portal.attendance_corrections%ROWTYPE; new_data jsonb;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role IN ('hod','academic_coordinator');
      IF NOT FOUND OR learner=me.user_id THEN RETURN 'missing'; END IF;
      SELECT m.* INTO mark FROM portal.attendance_marks m
      JOIN portal.teaching_scope() sc ON (sc.institution_id,sc.offering_id)=(m.institution_id,m.offering_id)
      JOIN portal.class_sessions s ON (s.institution_id,s.offering_id,s.id)=(m.institution_id,m.offering_id,m.session_id)
      WHERE (m.institution_id,m.session_id,m.user_id)=(me.institution_id,session,learner)
        AND s.published AND s.attendance_published_at IS NOT NULL FOR UPDATE OF m;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      new_data:=jsonb_build_object('status',next_status,'credit',next_credit,'remarks',reason);
      SELECT * INTO old FROM portal.attendance_corrections WHERE (institution_id,id)=(me.institution_id,operation);
      IF FOUND THEN
        IF (old.session_id,old.student_id,old.corrected_by,old.after_data)=(session,learner,me.user_id,new_data)
           AND (old.before_data->>'status')=prior_status
           AND (old.before_data->>'credit')::numeric IS NOT DISTINCT FROM prior_credit THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      IF mark.status<>prior_status OR mark.credit IS DISTINCT FROM prior_credit THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.attendance_corrections(institution_id,id,offering_id,session_id,student_id,corrected_by,
                                               reason,before_data,after_data)
      VALUES(me.institution_id,operation,mark.offering_id,session,learner,me.user_id,reason,
        jsonb_build_object('status',mark.status,'credit',mark.credit,'remarks',mark.remarks),new_data)
      ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN RETURN 'conflict'; END IF;
      UPDATE portal.attendance_marks SET status=next_status,credit=next_credit,remarks=reason
        WHERE (institution_id,offering_id,session_id,user_id)=(me.institution_id,mark.offering_id,session,learner);
      INSERT INTO portal.notifications(institution_id,user_id,event_key,kind,record_id)
        VALUES(me.institution_id,learner,md5('attendance-correction:'||operation)::uuid,'attendance_published',session)
        ON CONFLICT DO NOTHING;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'attendance','correct',session,mark.status,next_status);
      RETURN 'ok';
    END $$""")


def add_discussions():
    op.execute("""ALTER TABLE portal.support_events DROP CONSTRAINT support_events_action_check,
      ADD CONSTRAINT support_events_action_check CHECK(action IN ('reply','resolved','closed','feedback','assigned','reopened'))""")
    op.execute("""CREATE FUNCTION portal.staff_discussions(target uuid)
      RETURNS TABLE(id uuid,subject text,course text,student text,status text,body text,messages jsonb)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT t.id,t.subject,c.title,s.full_name,t.status,CASE WHEN target IS NOT NULL THEN t.body END,
        CASE WHEN target IS NOT NULL THEN coalesce((
          SELECT jsonb_agg(jsonb_build_object('action',e.action,'detail',e.detail,'created_at',e.created_at,
            'from_student',e.actor_id=t.user_id) ORDER BY e.created_at,e.id)
          FROM portal.support_events e WHERE (e.institution_id,e.ticket_id)=(t.institution_id,t.id)
            AND e.action<>'assigned'), '[]'::jsonb) END
      FROM portal.staff_actor() me JOIN portal.support_tickets t USING(institution_id)
      JOIN portal.teaching_scope() sc ON (sc.institution_id,sc.offering_id)=(t.institution_id,t.offering_id)
      JOIN portal.courses c ON (c.institution_id,c.id)=(sc.institution_id,sc.course_id)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(t.institution_id,t.user_id)
      WHERE me.role IN ('professor','assistant_professor','hod') AND t.category='doubt' AND t.user_id<>me.user_id
        AND (target IS NULL OR t.id=target)
      ORDER BY t.created_at DESC,t.id LIMIT 100
      $$""")
    op.execute("""CREATE FUNCTION portal.moderate_discussion(target uuid, operation uuid, command text, message text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; ticket portal.support_tickets%ROWTYPE; prev portal.support_events%ROWTYPE; next_status text;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role IN ('professor','assistant_professor','hod');
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT t.* INTO ticket FROM portal.support_tickets t
        JOIN portal.teaching_scope() sc ON (sc.institution_id,sc.offering_id)=(t.institution_id,t.offering_id)
        WHERE (t.institution_id,t.id)=(me.institution_id,target) AND t.category='doubt' AND t.user_id<>me.user_id
        FOR UPDATE OF t;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO prev FROM portal.support_events
        WHERE (institution_id,ticket_id,id)=(me.institution_id,target,operation);
      IF FOUND THEN
        IF (prev.actor_id,prev.action,prev.detail)=(me.user_id,command,message) THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      next_status:=ticket.status;
      IF command='reply' AND ticket.status='in_progress' THEN NULL;
      ELSIF command='resolved' AND ticket.status='in_progress' THEN next_status:='resolved';
      ELSIF command='reopened' AND ticket.status='resolved' THEN next_status:='in_progress';
      ELSE RETURN 'conflict'; END IF;
      IF next_status<>ticket.status THEN
        UPDATE portal.support_tickets SET status=next_status WHERE (institution_id,id)=(me.institution_id,target);
      END IF;
      INSERT INTO portal.support_events(institution_id,ticket_id,id,actor_id,action,detail)
        VALUES(me.institution_id,target,operation,me.user_id,command,message);
      IF command='reopened' THEN
        INSERT INTO portal.notifications(institution_id,user_id,event_key,kind,record_id)
          VALUES(me.institution_id,ticket.user_id,md5('discussion-reopened:'||target||':'||operation)::uuid,
                 'support_response',target) ON CONFLICT DO NOTHING;
      END IF;
      RETURN 'ok';
    END $$""")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.curriculum_changes)
      OR EXISTS(SELECT 1 FROM portal.support_events WHERE action='reopened')
      THEN RAISE EXCEPTION 'Preserve curriculum and moderation history before downgrading'; END IF; END $$""")
    for fn in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{fn}")
    op.execute("DROP TABLE portal.curriculum_changes")
    op.execute("""ALTER TABLE portal.support_events DROP CONSTRAINT support_events_action_check,
      ADD CONSTRAINT support_events_action_check CHECK(action IN ('reply','resolved','closed','feedback','assigned'))""")
