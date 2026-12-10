"""Scoped academic dates with independent publication/cancellation review."""
from alembic import op
from sqlalchemy import text

revision = "0088_academic_calendar_events"
down_revision = "0087_legacy_decision_audit"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.academic_calendar_events (
      institution_id uuid NOT NULL REFERENCES portal.institutions,id uuid NOT NULL,
      program_id uuid,semester integer CHECK(semester BETWEEN 1 AND 32767),
      kind text NOT NULL CHECK(kind IN ('academic','holiday')),
      title text NOT NULL CHECK(length(btrim(title)) BETWEEN 1 AND 180),
      details text NOT NULL CHECK(length(details)<=4000),starts_on date NOT NULL,ends_on date NOT NULL,
      status text NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','pending','published','rejected','cancel_pending','cancelled')),
      created_by uuid NOT NULL,created_binding uuid NOT NULL,last_editor uuid NOT NULL,
      published_by uuid,published_at timestamptz,cancel_requester uuid,cancelled_by uuid,cancelled_at timestamptz,
      last_operation text NOT NULL DEFAULT 'save',last_actor uuid NOT NULL,last_reason text NOT NULL DEFAULT '',
      updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      PRIMARY KEY(institution_id,id),FOREIGN KEY(institution_id,program_id) REFERENCES portal.programs,
      FOREIGN KEY(institution_id,created_by,created_binding) REFERENCES portal.staff_role_bindings(institution_id,user_id,id),
      FOREIGN KEY(institution_id,last_editor) REFERENCES portal.memberships,
      FOREIGN KEY(institution_id,published_by) REFERENCES portal.memberships,
      FOREIGN KEY(institution_id,cancel_requester) REFERENCES portal.memberships,
      FOREIGN KEY(institution_id,cancelled_by) REFERENCES portal.memberships,
      FOREIGN KEY(institution_id,last_actor) REFERENCES portal.memberships,
      CHECK(semester IS NULL OR program_id IS NOT NULL),
      CHECK(starts_on BETWEEN DATE '1901-01-01' AND DATE '9997-12-31' AND ends_on BETWEEN DATE '1901-01-01' AND DATE '9997-12-31' AND ends_on>=starts_on AND ends_on-starts_on<366),
      CHECK((published_at IS NULL)=(published_by IS NULL)),CHECK((cancelled_at IS NULL)=(cancelled_by IS NULL))
    ); ALTER TABLE portal.academic_calendar_events ENABLE ROW LEVEL SECURITY;
    CREATE INDEX academic_calendar_dates ON portal.academic_calendar_events(institution_id,starts_on,ends_on);
    """)
    op.execute("""CREATE FUNCTION portal.calendar_staff_scope(campus uuid,program uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT EXISTS(SELECT 1 FROM portal.staff_actor() me WHERE me.institution_id=campus AND
        (me.role='management' OR (me.role='academic_coordinator' AND program IS NOT NULL AND EXISTS(
          SELECT 1 FROM portal.program_departments d JOIN portal.staff_department_scope x
            ON (x.institution_id,x.department_id)=(d.institution_id,d.department_id)
          WHERE (d.institution_id,d.program_id)=(campus,program)
            AND (x.user_id,x.binding_id)=(me.user_id,me.binding_id)))))
    $$""")
    op.execute("""CREATE FUNCTION portal.calendar_staff_events(first_day date,last_day date)
      RETURNS SETOF portal.academic_calendar_events LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT e.* FROM portal.staff_actor() me JOIN portal.academic_calendar_events e USING(institution_id)
      WHERE portal.calendar_staff_scope(e.institution_id,e.program_id)
        AND e.starts_on<=last_day AND e.ends_on>=first_day ORDER BY e.starts_on,e.id
    $$""")
    op.execute("""CREATE FUNCTION portal.calendar_student_events(first_day date,last_day date,target uuid DEFAULT NULL)
      RETURNS TABLE(id uuid,kind text,title text,details text,starts_on date,ends_on date,status text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT e.id,e.kind,e.title,e.details,e.starts_on,e.ends_on,
        CASE WHEN e.status='cancelled' THEN 'cancelled' ELSE 'published' END
      FROM portal.students s JOIN portal.academic_calendar_events e USING(institution_id)
      WHERE (s.institution_id,s.user_id)=(nullif(current_setting('portal.institution_id',true),'')::uuid,
        nullif(current_setting('portal.user_id',true),'')::uuid) AND e.published_at IS NOT NULL
        AND e.status IN ('published','cancel_pending','cancelled')
        AND (e.program_id IS NULL OR e.program_id=s.program_id) AND (e.semester IS NULL OR e.semester=s.semester)
        AND e.starts_on<=last_day AND e.ends_on>=first_day AND (target IS NULL OR e.id=target) ORDER BY e.starts_on,e.id
    $$""")
    op.execute("""CREATE FUNCTION portal.save_calendar_event(target uuid,program uuid,term integer,event_kind text,
      heading text,description text,first_day date,last_day date) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record; previous portal.academic_calendar_events%ROWTYPE; present boolean;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role IN ('management','academic_coordinator');
        IF NOT FOUND OR NOT portal.calendar_staff_scope(me.institution_id,program) THEN RETURN 'missing'; END IF;
        IF program IS NOT NULL AND NOT EXISTS(SELECT 1 FROM portal.programs WHERE (institution_id,id)=(me.institution_id,program)) THEN RETURN 'missing'; END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended(me.institution_id::text||'-academic-calendar-'||target::text,0));
        SELECT * INTO previous FROM portal.academic_calendar_events WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
        present:=FOUND;
        IF present AND NOT portal.calendar_staff_scope(previous.institution_id,previous.program_id) THEN RETURN 'missing'; END IF;
        IF present AND (previous.kind,previous.title,previous.details,previous.starts_on,previous.ends_on)
          =(event_kind,heading,description,first_day,last_day) AND previous.program_id IS NOT DISTINCT FROM program
          AND previous.semester IS NOT DISTINCT FROM term THEN RETURN 'ok'; END IF;
        IF present AND previous.status NOT IN ('draft','rejected') THEN RETURN 'conflict'; END IF;
        IF present THEN
          UPDATE portal.academic_calendar_events SET program_id=program,semester=term,kind=event_kind,title=heading,
            details=description,starts_on=first_day,ends_on=last_day,status='draft',last_editor=me.user_id,
            last_operation='save',last_actor=me.user_id,last_reason='',updated_at=clock_timestamp()
          WHERE (institution_id,id)=(me.institution_id,target);
        ELSE
          INSERT INTO portal.academic_calendar_events(institution_id,id,program_id,semester,kind,title,details,starts_on,ends_on,
            created_by,created_binding,last_editor,last_actor)
          VALUES(me.institution_id,target,program,term,event_kind,heading,description,first_day,last_day,
            me.user_id,me.binding_id,me.user_id,me.user_id) ON CONFLICT DO NOTHING;
          IF NOT FOUND THEN RETURN 'conflict'; END IF;
        END IF;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
        SELECT me.institution_id,me.user_id,me.binding_id,me.role,'academic_calendar','save',target,
          CASE WHEN present THEN to_jsonb(previous)::text END,to_jsonb(e)::text
        FROM portal.academic_calendar_events e WHERE (institution_id,id)=(me.institution_id,target);
        RETURN 'ok';
      END $$""")
    op.execute("""CREATE FUNCTION portal.act_calendar_event(target uuid,operation text,note text) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record; previous portal.academic_calendar_events%ROWTYPE; next_state text; event_kind text;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role IN ('management','academic_coordinator');
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        SELECT * INTO previous FROM portal.academic_calendar_events WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
        IF NOT FOUND OR NOT portal.calendar_staff_scope(previous.institution_id,previous.program_id) THEN RETURN 'missing'; END IF;
        IF (previous.last_operation,previous.last_actor,previous.last_reason)=(operation,me.user_id,note) THEN RETURN 'ok'; END IF;
        IF note IS NULL OR length(btrim(note)) NOT BETWEEN 1 AND 4000 THEN RETURN 'invalid'; END IF;
        IF operation='submit' THEN
          IF previous.status<>'draft' OR previous.last_editor<>me.user_id THEN RETURN 'conflict'; END IF;
          next_state:='pending';
        ELSIF operation IN ('publish','reject') THEN
          IF me.role<>'management' OR previous.last_editor=me.user_id THEN RETURN 'missing'; END IF;
          IF previous.status<>'pending' THEN RETURN 'conflict'; END IF;
          next_state:=CASE WHEN operation='publish' THEN 'published' ELSE 'rejected' END;
        ELSIF operation='request_cancellation' THEN
          IF previous.status<>'published' THEN RETURN 'conflict'; END IF;
          next_state:='cancel_pending';
        ELSIF operation IN ('cancel','reject_cancellation') THEN
          IF me.role<>'management' OR previous.cancel_requester=me.user_id THEN RETURN 'missing'; END IF;
          IF previous.status<>'cancel_pending' THEN RETURN 'conflict'; END IF;
          next_state:=CASE WHEN operation='cancel' THEN 'cancelled' ELSE 'published' END;
        ELSE RETURN 'invalid'; END IF;
        UPDATE portal.academic_calendar_events SET status=next_state,last_operation=operation,last_actor=me.user_id,last_reason=note,
          published_by=CASE WHEN operation='publish' THEN me.user_id ELSE published_by END,
          published_at=CASE WHEN operation='publish' THEN clock_timestamp() ELSE published_at END,
          cancel_requester=CASE WHEN operation='request_cancellation' THEN me.user_id ELSE cancel_requester END,
          cancelled_by=CASE WHEN operation='cancel' THEN me.user_id ELSE cancelled_by END,
          cancelled_at=CASE WHEN operation='cancel' THEN clock_timestamp() ELSE cancelled_at END,
          updated_at=clock_timestamp() WHERE (institution_id,id)=(me.institution_id,target);
        IF operation IN ('publish','cancel') THEN
          event_kind:=CASE WHEN operation='publish' THEN 'calendar_published' ELSE 'calendar_cancelled' END;
          INSERT INTO portal.notifications(institution_id,user_id,event_key,record_id,kind)
          SELECT s.institution_id,s.user_id,gen_random_uuid(),target,event_kind
          FROM portal.students s JOIN portal.memberships m USING(institution_id,user_id) JOIN portal.users u ON u.id=s.user_id
          WHERE s.institution_id=me.institution_id AND m.active AND u.active
            AND (previous.program_id IS NULL OR previous.program_id=s.program_id)
            AND (previous.semester IS NULL OR previous.semester=s.semester);
        END IF;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
        SELECT me.institution_id,me.user_id,me.binding_id,me.role,'academic_calendar',operation,target,to_jsonb(previous)::text,to_jsonb(e)::text
        FROM portal.academic_calendar_events e WHERE (institution_id,id)=(me.institution_id,target);
        RETURN 'ok';
      END $$""")
    signatures=("calendar_staff_scope(uuid,uuid)","calendar_staff_events(date,date)","calendar_student_events(date,date,uuid)",
                "save_calendar_event(uuid,uuid,integer,text,text,text,date,date)","act_calendar_event(uuid,text,text)")
    for signature in signatures:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        if not signature.startswith('calendar_staff_scope'):
            op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")
    definition=op.get_bind().execute(text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='portal.notifications'::regclass AND conname='notifications_check'")).scalar_one()
    assert definition.startswith('CHECK (') and definition.endswith(')')
    expression=definition[7:-1]
    op.execute("ALTER TABLE portal.notifications DROP CONSTRAINT notifications_check")
    op.execute("ALTER TABLE portal.notifications ADD CONSTRAINT notifications_check CHECK (("+expression+") OR (kind IN ('calendar_published','calendar_cancelled') AND record_id IS NOT NULL AND num_nonnulls(assignment_id,leave_request_id)=0))")


def downgrade():
    raise RuntimeError("Forward-only calendar migration: preserve calendar decisions, notifications and audit history")
