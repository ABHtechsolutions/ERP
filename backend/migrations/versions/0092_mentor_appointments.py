"""Assigned-mentor booking, atomic rescheduling and cancellation history."""
from alembic import op
revision="0092_mentor_appointments"
down_revision="0091_student_activities"
branch_labels=None
depends_on=None

def upgrade():
    op.execute("""CREATE TABLE portal.mentor_slots(
      institution_id uuid NOT NULL,id uuid NOT NULL,mentor_id uuid NOT NULL,binding_id uuid NOT NULL,
      starts_at timestamptz NOT NULL,ends_at timestamptz NOT NULL,location text NOT NULL CHECK(length(btrim(location)) BETWEEN 1 AND 200),
      PRIMARY KEY(institution_id,id),FOREIGN KEY(institution_id,mentor_id,binding_id) REFERENCES portal.staff_role_bindings,
      CHECK(starts_at<ends_at));
      CREATE TABLE portal.mentor_bookings(
      institution_id uuid NOT NULL,id uuid NOT NULL,user_id uuid NOT NULL,slot_id uuid NOT NULL,
      status text NOT NULL CHECK(status IN ('booked','cancelled','rescheduled')),
      reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 5 AND 1000),created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      closed_at timestamptz,replaces uuid,PRIMARY KEY(institution_id,id),
      FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id),
      FOREIGN KEY(institution_id,slot_id) REFERENCES portal.mentor_slots,
      FOREIGN KEY(institution_id,replaces) REFERENCES portal.mentor_bookings);
      CREATE UNIQUE INDEX one_active_mentor_booking ON portal.mentor_bookings(institution_id,slot_id) WHERE status='booked';
      CREATE UNIQUE INDEX one_replacement_booking ON portal.mentor_bookings(institution_id,replaces) WHERE replaces IS NOT NULL;
      ALTER TABLE portal.mentor_slots ENABLE ROW LEVEL SECURITY;
      ALTER TABLE portal.mentor_bookings ENABLE ROW LEVEL SECURITY;
      GRANT SELECT ON portal.mentor_slots,portal.mentor_bookings TO portal_app;
    """)
    op.execute("""CREATE FUNCTION portal.mentor_student_slots() RETURNS SETOF portal.mentor_slots
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT s.* FROM portal.mentor_slots s JOIN portal.staff_mentee_scope m
        ON (m.institution_id,m.user_id,m.binding_id)=(s.institution_id,s.mentor_id,s.binding_id)
      JOIN portal.staff_role_bindings b ON (b.institution_id,b.user_id,b.id)=(m.institution_id,m.user_id,m.binding_id)
      JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(b.institution_id,b.user_id)
      WHERE m.institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid
        AND m.student_user_id=nullif(current_setting('portal.user_id',true),'')::uuid
        AND b.active AND b.role='mentor' AND p.active
      $$;
      CREATE POLICY assigned_mentor_slots ON portal.mentor_slots FOR SELECT TO portal_app USING(EXISTS(
        SELECT 1 FROM portal.mentor_student_slots() s WHERE (s.institution_id,s.id)=(mentor_slots.institution_id,mentor_slots.id)));
      CREATE POLICY own_mentor_bookings ON portal.mentor_bookings FOR SELECT TO portal_app USING(
        institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid AND user_id=nullif(current_setting('portal.user_id',true),'')::uuid);
      CREATE FUNCTION portal.publish_mentor_slot(target uuid,first_time timestamptz,last_time timestamptz,place text) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record;prior portal.mentor_slots%ROWTYPE;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='mentor';
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended('mentor-slots:'||me.institution_id||me.user_id,0));
        SELECT * INTO prior FROM portal.mentor_slots WHERE (institution_id,id)=(me.institution_id,target);
        IF FOUND THEN
          IF (prior.mentor_id,prior.binding_id,prior.starts_at,prior.ends_at,prior.location)=(me.user_id,me.binding_id,first_time,last_time,place) THEN RETURN 'ok'; END IF;
          RETURN 'conflict';
        END IF;
        IF first_time<=clock_timestamp() OR first_time>=last_time OR EXISTS(SELECT 1 FROM portal.mentor_slots
          WHERE (institution_id,mentor_id)=(me.institution_id,me.user_id) AND starts_at<last_time AND ends_at>first_time) THEN RETURN 'conflict'; END IF;
        INSERT INTO portal.mentor_slots VALUES(me.institution_id,target,me.user_id,me.binding_id,first_time,last_time,place);
        RETURN 'ok';
      END $$;
      CREATE FUNCTION portal.change_mentor_booking(operation uuid,target uuid,prior_booking uuid,reason text,cancel boolean) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE campus uuid:=nullif(current_setting('portal.institution_id',true),'')::uuid;
      actor uuid:=nullif(current_setting('portal.user_id',true),'')::uuid;
      slot portal.mentor_slots%ROWTYPE;previous portal.mentor_bookings%ROWTYPE;existing portal.mentor_bookings%ROWTYPE;
      BEGIN
        PERFORM pg_advisory_xact_lock(hashtextextended('mentor-booking:'||campus||actor,0));
        SELECT * INTO existing FROM portal.mentor_bookings WHERE (institution_id,id)=(campus,operation);
        IF FOUND AND NOT cancel THEN
          IF (existing.user_id,existing.slot_id,existing.reason)=(actor,target,reason) AND existing.replaces IS NOT DISTINCT FROM prior_booking THEN RETURN 'ok'; END IF;
          RETURN 'conflict';
        END IF;
        IF prior_booking IS NOT NULL THEN
          SELECT * INTO previous FROM portal.mentor_bookings WHERE (institution_id,id,user_id)=(campus,prior_booking,actor) FOR UPDATE;
          IF NOT FOUND THEN RETURN 'missing'; END IF;
          IF cancel AND previous.status='cancelled' THEN RETURN 'ok'; END IF;
          IF previous.status<>'booked' THEN RETURN 'conflict'; END IF;
          IF EXISTS(SELECT 1 FROM portal.mentor_slots WHERE (institution_id,id)=(campus,previous.slot_id) AND starts_at<=clock_timestamp()) THEN RETURN 'closed'; END IF;
        END IF;
        IF cancel THEN
          IF prior_booking IS NULL THEN RETURN 'invalid'; END IF;
          UPDATE portal.mentor_bookings SET status='cancelled',closed_at=clock_timestamp() WHERE (institution_id,id)=(campus,prior_booking);
          RETURN 'ok';
        END IF;
        SELECT s.* INTO slot FROM portal.mentor_student_slots() s WHERE s.id=target;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        PERFORM 1 FROM portal.mentor_slots WHERE (institution_id,id)=(campus,target) FOR UPDATE;
        IF slot.starts_at<=clock_timestamp() OR EXISTS(SELECT 1 FROM portal.mentor_bookings WHERE (institution_id,slot_id)=(campus,target) AND status='booked') THEN RETURN 'conflict'; END IF;
        IF EXISTS(SELECT 1 FROM portal.mentor_bookings b JOIN portal.mentor_slots s ON (s.institution_id,s.id)=(b.institution_id,b.slot_id)
          WHERE (b.institution_id,b.user_id)=(campus,actor) AND b.status='booked' AND b.id IS DISTINCT FROM prior_booking
          AND s.starts_at<slot.ends_at AND s.ends_at>slot.starts_at) THEN RETURN 'conflict'; END IF;
        INSERT INTO portal.mentor_bookings(institution_id,id,user_id,slot_id,status,reason,replaces)
          VALUES(campus,operation,actor,target,'booked',reason,prior_booking);
        IF prior_booking IS NOT NULL THEN UPDATE portal.mentor_bookings SET status='rescheduled',closed_at=clock_timestamp()
          WHERE (institution_id,id)=(campus,prior_booking); END IF;
        RETURN 'ok';
      END $$;
      CREATE FUNCTION portal.mentor_booking_queue() RETURNS SETOF portal.mentor_bookings
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT b.* FROM portal.staff_actor() me JOIN portal.mentor_slots s
          ON (s.institution_id,s.mentor_id,s.binding_id)=(me.institution_id,me.user_id,me.binding_id)
        JOIN portal.mentor_bookings b ON (b.institution_id,b.slot_id)=(s.institution_id,s.id)
        WHERE me.role='mentor' ORDER BY b.created_at DESC LIMIT 200
      $$;
    """)
    op.execute("""CREATE FUNCTION portal.available_mentor_slots() RETURNS SETOF jsonb
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT to_jsonb(s)||jsonb_build_object('available',NOT EXISTS(SELECT 1 FROM portal.mentor_bookings b
          WHERE (b.institution_id,b.slot_id)=(s.institution_id,s.id) AND b.status='booked'))
        FROM portal.mentor_student_slots() s ORDER BY s.starts_at LIMIT 200
      $$;
      REVOKE ALL ON FUNCTION portal.available_mentor_slots() FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION portal.available_mentor_slots() TO portal_app;
    """)
    for fn in ('mentor_student_slots()','publish_mentor_slot(uuid,timestamptz,timestamptz,text)',
        'change_mentor_booking(uuid,uuid,uuid,text,boolean)','mentor_booking_queue()'):
        op.execute(f'REVOKE ALL ON FUNCTION portal.{fn} FROM PUBLIC')
        op.execute(f'GRANT EXECUTE ON FUNCTION portal.{fn} TO portal_app')

def downgrade():
    raise RuntimeError('Preserve mentor booking history; use a forward migration')
