"""Allocate hostel rooms and transport seats using the existing student and fee ledger."""

from alembic import op

revision = "0033_hostel_transport"
down_revision = "0032_hr_operations"
branch_labels = None
depends_on = None

FUNCTIONS = (
    "logistics_resources()", "logistics_students(text)", "logistics_allocations(uuid)",
    "save_logistics_resource(uuid,text,text,text,text[],integer,bigint,boolean)",
    "allocate_logistics(uuid,uuid,uuid,date,date,text)", "release_logistics(uuid,date)",
    "student_logistics()",
)


def upgrade():
    op.execute("""CREATE TABLE portal.logistics_resources (
      institution_id uuid NOT NULL REFERENCES portal.institutions, id uuid NOT NULL,
      kind text NOT NULL CHECK(kind IN ('hostel','transport')),
      code text NOT NULL CHECK(length(btrim(code)) BETWEEN 1 AND 40), title text NOT NULL CHECK(length(btrim(title)) BETWEEN 1 AND 180),
      stops text[] NOT NULL DEFAULT '{}', capacity integer NOT NULL CHECK(capacity BETWEEN 1 AND 2000),
      fee_paise bigint NOT NULL CHECK(fee_paise BETWEEN 0 AND 10000000000), active boolean NOT NULL,
      PRIMARY KEY(institution_id,id), UNIQUE(institution_id,id,kind), UNIQUE(institution_id,kind,code),
      CHECK((kind='hostel' AND cardinality(stops)=0) OR (kind='transport' AND cardinality(stops) BETWEEN 1 AND 50))
    )""")
    op.execute("""CREATE TABLE portal.logistics_allocations (
      institution_id uuid NOT NULL, id uuid NOT NULL, resource_id uuid NOT NULL,
      kind text NOT NULL, student_user_id uuid NOT NULL, start_on date NOT NULL, end_on date NOT NULL,
      release_on date, released_at timestamptz, pickup_stop text, invoice_id uuid,
      fee_paise bigint NOT NULL CHECK(fee_paise BETWEEN 0 AND 10000000000),
      created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
      PRIMARY KEY(institution_id,id), UNIQUE(institution_id,invoice_id),
      FOREIGN KEY(institution_id,resource_id,kind) REFERENCES portal.logistics_resources(institution_id,id,kind),
      FOREIGN KEY(institution_id,student_user_id) REFERENCES portal.students(institution_id,user_id),
      FOREIGN KEY(institution_id,invoice_id,student_user_id) REFERENCES portal.fee_invoices(institution_id,id,user_id),
      CHECK(end_on-start_on BETWEEN 1 AND 366),
      CHECK(release_on IS NULL OR release_on BETWEEN start_on AND end_on),
      CHECK((release_on IS NULL)=(released_at IS NULL)),
      CHECK((invoice_id IS NULL)=(fee_paise=0)),
      CHECK((pickup_stop IS NOT NULL)=(kind='transport'))
    )""")
    op.execute("""CREATE INDEX logistics_resource_dates
      ON portal.logistics_allocations(institution_id,resource_id,start_on,end_on)""")
    op.execute("""CREATE INDEX logistics_student_dates
      ON portal.logistics_allocations(institution_id,student_user_id,kind,start_on,end_on)""")
    for table in ("logistics_resources", "logistics_allocations"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
    add_queries()
    add_commands()
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def add_queries():
    op.execute("""CREATE FUNCTION portal.logistics_resources()
      RETURNS TABLE(id uuid,kind text,code text,title text,stops text[],capacity integer,fee_paise bigint,
                    active boolean,occupied_today bigint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT r.id,r.kind,r.code,r.title,r.stops,r.capacity,r.fee_paise,r.active,
        (SELECT count(*) FROM portal.logistics_allocations a
         WHERE (a.institution_id,a.resource_id)=(r.institution_id,r.id)
           AND current_date>=a.start_on AND current_date<coalesce(a.release_on,a.end_on))
      FROM portal.staff_actor() me JOIN portal.logistics_resources r USING(institution_id)
      WHERE me.role IN ('hostel_transport','management')
      ORDER BY r.kind,r.code,r.id LIMIT 200
      $$""")
    op.execute("""CREATE FUNCTION portal.logistics_students(term text)
      RETURNS TABLE(id uuid,name text,roll_number text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT s.id,s.full_name,s.roll_number FROM portal.staff_actor() me JOIN portal.students s USING(institution_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(s.institution_id,s.user_id)
      JOIN portal.users u ON u.id=s.user_id
      WHERE me.role='hostel_transport' AND m.active AND u.active
        AND (strpos(lower(s.full_name),lower(term))>0 OR strpos(lower(s.roll_number),lower(term))>0)
      ORDER BY s.full_name,s.id LIMIT 40
      $$""")
    op.execute("""CREATE FUNCTION portal.logistics_allocations(resource uuid)
      RETURNS TABLE(id uuid,student_id uuid,student text,roll_number text,resource_id uuid,kind text,title text,
                    start_on date,end_on date,release_on date,pickup_stop text,invoice_id uuid,fee_paise bigint,
                    paid_paise bigint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT a.id,s.id,s.full_name,s.roll_number,r.id,r.kind,r.title,a.start_on,a.end_on,a.release_on,
        a.pickup_stop,a.invoice_id,a.fee_paise,
        coalesce((SELECT sum(p.amount_paise) FROM portal.fee_payments p
                  WHERE (p.institution_id,p.invoice_id)=(a.institution_id,a.invoice_id) AND p.status='settled'),0)::bigint
      FROM portal.staff_actor() me JOIN portal.logistics_allocations a USING(institution_id)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(a.institution_id,a.student_user_id)
      JOIN portal.logistics_resources r ON (r.institution_id,r.id)=(a.institution_id,a.resource_id)
      WHERE me.role IN ('hostel_transport','management') AND (resource IS NULL OR r.id=resource)
      ORDER BY a.created_at DESC,a.id DESC LIMIT 200
      $$""")
    op.execute("""CREATE FUNCTION portal.student_logistics()
      RETURNS TABLE(id uuid,kind text,title text,start_on date,end_on date,release_on date,pickup_stop text,
                    invoice_id uuid,fee_paise bigint,paid_paise bigint)
      LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
      SELECT a.id,a.kind,r.title,a.start_on,a.end_on,a.release_on,a.pickup_stop,a.invoice_id,a.fee_paise,
        coalesce((SELECT sum(p.amount_paise) FROM portal.fee_payments p
                  WHERE (p.institution_id,p.invoice_id)=(a.institution_id,a.invoice_id) AND p.status='settled'),0)::bigint
      FROM portal.logistics_allocations a JOIN portal.logistics_resources r
        ON (r.institution_id,r.id)=(a.institution_id,a.resource_id)
      WHERE a.institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid
        AND a.student_user_id=nullif(current_setting('portal.user_id',true),'')::uuid
      ORDER BY a.start_on DESC,a.id DESC LIMIT 100
      $$""")
    op.execute("""CREATE POLICY logistics_own_booking ON portal.logistics_allocations FOR SELECT TO portal_app
      USING(institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid
        AND student_user_id=nullif(current_setting('portal.user_id',true),'')::uuid)""")
    op.execute("""CREATE POLICY logistics_booked_resource ON portal.logistics_resources FOR SELECT TO portal_app
      USING(EXISTS (SELECT 1 FROM portal.logistics_allocations a WHERE (a.institution_id,a.resource_id)
                    =(logistics_resources.institution_id,logistics_resources.id)))""")
    op.execute("GRANT SELECT ON portal.logistics_allocations,portal.logistics_resources TO portal_app")


def add_commands():
    op.execute("""CREATE FUNCTION portal.save_logistics_resource(
      target uuid, category text, resource_code text, description text, route_stops text[],
      seat_limit integer, amount bigint, enabled boolean)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; prior portal.logistics_resources%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='hostel_transport';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended(me.institution_id::text||target::text||'logistics-resource',0));
      SELECT * INTO prior FROM portal.logistics_resources WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
      IF FOUND THEN
        IF prior.kind<>category THEN RETURN 'conflict'; END IF;
        IF (prior.code,prior.title,prior.stops,prior.capacity,prior.fee_paise,prior.active)
          =(resource_code,description,route_stops,seat_limit,amount,enabled) THEN RETURN 'ok'; END IF;
        IF EXISTS (SELECT 1 FROM portal.logistics_allocations a
          WHERE (a.institution_id,a.resource_id)=(me.institution_id,target)
            AND coalesce(a.release_on,a.end_on)>current_date AND a.start_on<coalesce(a.release_on,a.end_on)
            AND (seat_limit<prior.capacity OR (a.pickup_stop IS NOT NULL AND NOT (a.pickup_stop=ANY(route_stops)))))
        THEN RETURN 'conflict'; END IF;
        BEGIN
          UPDATE portal.logistics_resources SET code=resource_code,title=description,stops=route_stops,
            capacity=seat_limit,fee_paise=amount,active=enabled WHERE (institution_id,id)=(me.institution_id,target);
        EXCEPTION WHEN unique_violation THEN RETURN 'conflict';
        END;
      ELSE
        INSERT INTO portal.logistics_resources(institution_id,id,kind,code,title,stops,capacity,fee_paise,active)
        VALUES(me.institution_id,target,category,resource_code,description,route_stops,seat_limit,amount,enabled)
        ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN RETURN 'conflict'; END IF;
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'hostel_transport','save_resource',target,
             CASE WHEN enabled THEN 'active' ELSE 'inactive' END);
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.allocate_logistics(target uuid, resource uuid, student uuid,
                                                         starts date, ends date, stop text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; item portal.logistics_resources%ROWTYPE; previous portal.logistics_allocations%ROWTYPE;
            learner uuid; bill uuid;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='hostel_transport';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT s.user_id INTO learner FROM portal.students s JOIN portal.memberships m USING(institution_id,user_id)
         JOIN portal.users u ON u.id=s.user_id
      WHERE (s.institution_id,s.id)=(me.institution_id,student) AND m.active AND u.active;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended(me.institution_id::text||learner::text||'logistics-student',0));
      SELECT * INTO item FROM portal.logistics_resources WHERE (institution_id,id)=(me.institution_id,resource) FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO previous FROM portal.logistics_allocations WHERE (institution_id,id)=(me.institution_id,target);
      IF FOUND THEN
        IF (previous.resource_id,previous.student_user_id,previous.start_on,previous.end_on)=(resource,learner,starts,ends)
           AND previous.pickup_stop IS NOT DISTINCT FROM stop THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      IF NOT item.active THEN RETURN 'conflict'; END IF;
      IF starts<current_date OR ends-starts NOT BETWEEN 1 AND 366 OR
         (item.kind='hostel' AND stop IS NOT NULL) OR
         (item.kind='transport' AND (stop IS NULL OR NOT(stop=ANY(item.stops)))) THEN RETURN 'invalid'; END IF;
      IF EXISTS (SELECT 1 FROM portal.logistics_allocations a WHERE
        (a.institution_id,a.student_user_id,a.kind)=(me.institution_id,learner,item.kind)
        AND a.start_on<ends AND coalesce(a.release_on,a.end_on)>starts
        AND a.start_on<coalesce(a.release_on,a.end_on)) THEN RETURN 'conflict'; END IF;
      IF EXISTS (
        WITH dates AS (SELECT starts AS day UNION
          SELECT a.start_on FROM portal.logistics_allocations a
          WHERE (a.institution_id,a.resource_id)=(me.institution_id,resource)
            AND a.start_on>=starts AND a.start_on<ends)
        SELECT 1 FROM dates WHERE (SELECT count(*) FROM portal.logistics_allocations a
          WHERE (a.institution_id,a.resource_id)=(me.institution_id,resource)
            AND a.start_on<=dates.day AND coalesce(a.release_on,a.end_on)>dates.day)>=item.capacity
      ) THEN RETURN 'conflict'; END IF;
      BEGIN
        IF item.fee_paise>0 THEN
          INSERT INTO portal.fee_invoices(institution_id,user_id,reference,description,due_on,amount_paise)
          VALUES(me.institution_id,learner,'ALLOCATION-'||target,item.title,starts,item.fee_paise)
          RETURNING id INTO bill;
        END IF;
        INSERT INTO portal.logistics_allocations(institution_id,id,resource_id,kind,student_user_id,start_on,end_on,
                                                 pickup_stop,invoice_id,fee_paise)
        VALUES(me.institution_id,target,resource,item.kind,learner,starts,ends,stop,bill,item.fee_paise);
      EXCEPTION WHEN unique_violation THEN RETURN 'conflict';
      END;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'hostel_transport','allocate',target,'allocated');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.release_logistics(target uuid, release_date date)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; item portal.logistics_allocations%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='hostel_transport';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO item FROM portal.logistics_allocations WHERE (institution_id,id)=(me.institution_id,target);
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended(me.institution_id::text||item.student_user_id::text||'logistics-student',0));
      PERFORM 1 FROM portal.logistics_resources WHERE (institution_id,id)=(me.institution_id,item.resource_id) FOR UPDATE;
      SELECT * INTO item FROM portal.logistics_allocations WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
      IF item.release_on=release_date THEN RETURN 'ok'; END IF;
      IF item.release_on IS NOT NULL THEN RETURN 'conflict'; END IF;
      IF release_date<current_date OR release_date NOT BETWEEN item.start_on AND item.end_on THEN RETURN 'invalid'; END IF;
      UPDATE portal.logistics_allocations SET release_on=release_date,released_at=clock_timestamp()
        WHERE (institution_id,id)=(me.institution_id,target);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'hostel_transport','release',target,'allocated','released');
      RETURN 'ok';
    END $$""")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM portal.logistics_resources)
      THEN RAISE EXCEPTION 'Preserve logistics inventory and allocation history before downgrading'; END IF; END $$""")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP POLICY logistics_booked_resource ON portal.logistics_resources")
    op.execute("DROP TABLE portal.logistics_allocations")
    op.execute("DROP TABLE portal.logistics_resources")
