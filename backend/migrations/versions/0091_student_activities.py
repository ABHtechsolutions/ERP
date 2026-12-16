"""Capacity-safe campus event registrations, club memberships and certificates."""
from alembic import op
revision="0091_student_activities"
down_revision="0090_attendance_requests"
branch_labels=None
depends_on=None

def upgrade():
    op.execute("""CREATE TABLE portal.campus_activities(
      institution_id uuid NOT NULL REFERENCES portal.institutions,id uuid NOT NULL,
      kind text NOT NULL CHECK(kind IN ('event','club')),title text NOT NULL CHECK(length(btrim(title)) BETWEEN 1 AND 180),
      description text NOT NULL CHECK(length(description)<=4000),capacity integer NOT NULL CHECK(capacity BETWEEN 1 AND 100000),
      opens_at timestamptz NOT NULL,closes_at timestamptz NOT NULL,starts_at timestamptz NOT NULL,ends_at timestamptz NOT NULL,
      published boolean NOT NULL DEFAULT false,cancelled boolean NOT NULL DEFAULT false,
      created_by uuid NOT NULL,PRIMARY KEY(institution_id,id),
      FOREIGN KEY(institution_id,created_by) REFERENCES portal.memberships(institution_id,user_id),
      CHECK(opens_at<closes_at AND closes_at<=starts_at AND starts_at<ends_at));
      CREATE TABLE portal.campus_participations(
      institution_id uuid NOT NULL,id uuid NOT NULL DEFAULT gen_random_uuid(),activity_id uuid NOT NULL,user_id uuid NOT NULL,
      status text NOT NULL CHECK(status IN ('pending','registered','rejected','cancelled','attended')),
      created_at timestamptz NOT NULL DEFAULT clock_timestamp(),reviewed_by uuid,note text,
      certificate_id uuid,certificate_name text,certificate_title text,issued_at timestamptz,
      PRIMARY KEY(institution_id,id),UNIQUE(institution_id,activity_id,user_id),UNIQUE(institution_id,certificate_id),
      FOREIGN KEY(institution_id,activity_id) REFERENCES portal.campus_activities,
      FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id),
      FOREIGN KEY(institution_id,reviewed_by) REFERENCES portal.memberships(institution_id,user_id),
      CHECK(reviewed_by IS NULL OR reviewed_by<>user_id),
      CHECK((certificate_id IS NULL AND issued_at IS NULL) OR
        (certificate_id IS NOT NULL AND issued_at IS NOT NULL AND status='attended' AND certificate_name IS NOT NULL AND certificate_title IS NOT NULL)));
      CREATE TABLE portal.campus_participation_history(
      institution_id uuid NOT NULL,id uuid NOT NULL DEFAULT gen_random_uuid(),participation_id uuid NOT NULL,
      actor_id uuid NOT NULL,status text NOT NULL,note text NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      PRIMARY KEY(institution_id,id),FOREIGN KEY(institution_id,participation_id) REFERENCES portal.campus_participations);
      ALTER TABLE portal.campus_activities ENABLE ROW LEVEL SECURITY;
      ALTER TABLE portal.campus_participations ENABLE ROW LEVEL SECURITY;
      ALTER TABLE portal.campus_participation_history ENABLE ROW LEVEL SECURITY;
      GRANT SELECT ON portal.campus_activities,portal.campus_participations,portal.campus_participation_history TO portal_app;
      CREATE POLICY published_activities ON portal.campus_activities FOR SELECT TO portal_app USING(
        institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid AND published);
      CREATE POLICY own_participation ON portal.campus_participations FOR SELECT TO portal_app USING(
        institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid AND user_id=nullif(current_setting('portal.user_id',true),'')::uuid);
      CREATE POLICY own_history ON portal.campus_participation_history FOR SELECT TO portal_app USING(EXISTS(
        SELECT 1 FROM portal.campus_participations p WHERE (p.institution_id,p.id)=(campus_participation_history.institution_id,campus_participation_history.participation_id)));
    """)
    op.execute("""CREATE FUNCTION portal.save_campus_activity(target uuid,kind text,title text,description text,capacity integer,
      opens_at timestamptz,closes_at timestamptz,starts_at timestamptz,ends_at timestamptz,published boolean,cancelled boolean) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record; prior portal.campus_activities%ROWTYPE;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role IN ('management','user_admin');
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended('campus-activity:'||me.institution_id||target,0));
        SELECT * INTO prior FROM portal.campus_activities WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
        IF FOUND THEN
          IF (prior.kind,prior.title,prior.description,prior.capacity,prior.opens_at,prior.closes_at,prior.starts_at,prior.ends_at,prior.published,prior.cancelled)
            IS NOT DISTINCT FROM (kind,title,description,capacity,opens_at,closes_at,starts_at,ends_at,published,cancelled) THEN RETURN 'ok'; END IF;
          RETURN 'conflict'; -- published identity and rules are immutable; create a new activity instead.
        END IF;
        IF NOT published OR cancelled OR closes_at<=clock_timestamp() THEN RETURN 'invalid'; END IF;
        INSERT INTO portal.campus_activities VALUES(me.institution_id,target,kind,title,description,capacity,
          opens_at,closes_at,starts_at,ends_at,published,cancelled,me.user_id);
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
          VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'campus','publish',target,'published');
        RETURN 'ok';
      END $$;
      CREATE FUNCTION portal.join_campus_activity(target uuid,cancel boolean) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE campus uuid:=nullif(current_setting('portal.institution_id',true),'')::uuid;
      actor uuid:=nullif(current_setting('portal.user_id',true),'')::uuid;
      a portal.campus_activities%ROWTYPE;p portal.campus_participations%ROWTYPE;next_status text;
      BEGIN
        IF NOT EXISTS(SELECT 1 FROM portal.students WHERE (institution_id,user_id)=(campus,actor)) THEN RETURN 'missing'; END IF;
        SELECT * INTO a FROM portal.campus_activities WHERE (institution_id,id)=(campus,target) AND published FOR UPDATE;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        SELECT * INTO p FROM portal.campus_participations WHERE (institution_id,activity_id,user_id)=(campus,target,actor) FOR UPDATE;
        IF cancel THEN
          IF NOT FOUND THEN RETURN 'missing'; END IF;
          IF p.status='cancelled' THEN RETURN 'ok'; END IF;
          IF p.status NOT IN ('pending','registered') OR (a.kind='event' AND a.starts_at<=clock_timestamp()) THEN RETURN 'conflict'; END IF;
          UPDATE portal.campus_participations SET status='cancelled' WHERE (institution_id,id)=(campus,p.id);
          next_status:='cancelled';
        ELSE
          IF FOUND THEN RETURN 'conflict'; END IF;
          IF a.cancelled OR clock_timestamp()<a.opens_at OR clock_timestamp()>=a.closes_at THEN RETURN 'closed'; END IF;
          IF (SELECT count(*) FROM portal.campus_participations WHERE (institution_id,activity_id)=(campus,target)
            AND status IN ('pending','registered','attended'))>=a.capacity THEN RETURN 'full'; END IF;
          next_status:=CASE WHEN a.kind='event' THEN 'registered' ELSE 'pending' END;
          INSERT INTO portal.campus_participations(institution_id,activity_id,user_id,status)
            VALUES(campus,target,actor,next_status) RETURNING * INTO p;
        END IF;
        INSERT INTO portal.campus_participation_history(institution_id,participation_id,actor_id,status,note)
          VALUES(campus,p.id,actor,next_status,CASE WHEN cancel THEN 'Cancelled by student' ELSE 'Submitted by student' END);
        RETURN 'ok';
      END $$;
      CREATE FUNCTION portal.campus_activity_queue() RETURNS SETOF portal.campus_participations
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT p.* FROM portal.staff_actor() me JOIN portal.campus_participations p USING(institution_id)
        WHERE me.role IN ('management','user_admin') ORDER BY p.created_at,p.id LIMIT 200
      $$;
      CREATE FUNCTION portal.review_campus_participation(target uuid,next_status text,reason text) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record;p portal.campus_participations%ROWTYPE;a portal.campus_activities%ROWTYPE;student_name text;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role IN ('management','user_admin');
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        SELECT * INTO p FROM portal.campus_participations WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
        IF NOT FOUND OR p.user_id=me.user_id THEN RETURN 'missing'; END IF;
        IF p.status=next_status AND p.reviewed_by=me.user_id AND p.note=reason THEN RETURN 'ok'; END IF;
        SELECT * INTO a FROM portal.campus_activities WHERE (institution_id,id)=(p.institution_id,p.activity_id);
        IF a.cancelled THEN RETURN 'conflict'; END IF;
        IF NOT ((a.kind='club' AND p.status='pending' AND next_status IN ('registered','rejected')) OR
          (a.kind='event' AND p.status='registered' AND next_status='attended' AND a.ends_at<=clock_timestamp())) THEN RETURN 'conflict'; END IF;
        SELECT full_name INTO student_name FROM portal.students WHERE (institution_id,user_id)=(p.institution_id,p.user_id);
        UPDATE portal.campus_participations SET status=next_status,reviewed_by=me.user_id,note=reason,
          certificate_id=CASE WHEN next_status='attended' THEN gen_random_uuid() END,
          certificate_name=CASE WHEN next_status='attended' THEN student_name END,
          certificate_title=CASE WHEN next_status='attended' THEN a.title END,
          issued_at=CASE WHEN next_status='attended' THEN clock_timestamp() END
          WHERE (institution_id,id)=(p.institution_id,p.id);
        INSERT INTO portal.campus_participation_history(institution_id,participation_id,actor_id,status,note)
          VALUES(p.institution_id,p.id,me.user_id,next_status,reason);
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
          VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'campus','decision',p.id,p.status,next_status);
        RETURN 'ok';
      END $$;
    """)
    for fn in ('save_campus_activity(uuid,text,text,text,integer,timestamptz,timestamptz,timestamptz,timestamptz,boolean,boolean)',
        'join_campus_activity(uuid,boolean)','campus_activity_queue()','review_campus_participation(uuid,text,text)'):
        op.execute(f'REVOKE ALL ON FUNCTION portal.{fn} FROM PUBLIC')
        op.execute(f'GRANT EXECUTE ON FUNCTION portal.{fn} TO portal_app')

def downgrade():
    raise RuntimeError('Preserve event, club and certificate history; use a forward migration')
