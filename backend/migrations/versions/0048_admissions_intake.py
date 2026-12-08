"""Route public inquiries and manage interviews on existing admission records."""

from alembic import op

revision = "0048_admissions_intake"
down_revision = "0047_staff_mfa"
branch_labels = None
depends_on = None

FUNCTIONS = (
    "set_public_admission_route(uuid,uuid,boolean)", "public_admission_programs(text,boolean)",
    "submit_public_admission(text,uuid,uuid,text,text,bytea,boolean)",
    "admission_interview(uuid)", "schedule_admission_interview(uuid,timestamptz,timestamptz,text)",
    "admission_offer_pdf_data(uuid)", "grant_admission_status(uuid,bytea)", "view_admission_status(uuid,bytea,boolean)",
)
COUNSELOR = """FROM portal.staff_role_bindings b JOIN portal.staff_profiles p USING(institution_id,user_id)
  JOIN portal.memberships m USING(institution_id,user_id) JOIN portal.users u ON u.id=b.user_id
  WHERE b.role='admissions' AND b.active AND p.active AND m.active AND u.active"""


def upgrade():
    op.execute("""ALTER TABLE portal.admissions
      ADD COLUMN status_digest bytea CHECK(octet_length(status_digest)=32),
      ADD COLUMN status_expires_at timestamptz""")
    op.execute("""CREATE TABLE portal.public_admission_routes (
      institution_id uuid NOT NULL,program_id uuid NOT NULL,counselor_id uuid NOT NULL,
      PRIMARY KEY(institution_id,program_id),
      FOREIGN KEY(institution_id,program_id) REFERENCES portal.programs,
      FOREIGN KEY(institution_id,counselor_id) REFERENCES portal.staff_profiles
    )""")
    op.execute("""CREATE TABLE portal.admission_inquiry_limits (
      institution_id uuid NOT NULL,ip_digest bytea NOT NULL,hour_bucket timestamptz NOT NULL,attempts int NOT NULL,
      PRIMARY KEY(institution_id,ip_digest,hour_bucket),
      FOREIGN KEY(institution_id) REFERENCES portal.institutions
    )""")
    op.execute("""CREATE TABLE portal.admission_interviews (
      institution_id uuid NOT NULL,admission_id uuid NOT NULL,
      starts_at timestamptz NOT NULL,ends_at timestamptz NOT NULL,location text NOT NULL,
      PRIMARY KEY(institution_id,admission_id),
      FOREIGN KEY(institution_id,admission_id) REFERENCES portal.admissions,
      CHECK(ends_at>starts_at AND ends_at-starts_at<=interval '4 hours'),
      CHECK(length(btrim(location)) BETWEEN 1 AND 180)
    )""")
    for table in ("public_admission_routes", "admission_inquiry_limits", "admission_interviews"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"""CREATE FUNCTION portal.set_public_admission_route(program uuid,counselor uuid,enabled boolean)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
      IF NOT FOUND OR NOT EXISTS (SELECT 1 FROM portal.programs p
        WHERE (p.institution_id,p.id)=(me.institution_id,program)) THEN RETURN 'missing'; END IF;
      IF enabled THEN
        IF NOT EXISTS (SELECT 1 {COUNSELOR} AND (b.institution_id,b.user_id)=(me.institution_id,counselor))
          THEN RETURN 'missing'; END IF;
        INSERT INTO portal.public_admission_routes VALUES(me.institution_id,program,counselor)
          ON CONFLICT(institution_id,program_id) DO UPDATE SET counselor_id=EXCLUDED.counselor_id
          WHERE public_admission_routes.counselor_id<>EXCLUDED.counselor_id;
      ELSE
        DELETE FROM portal.public_admission_routes WHERE (institution_id,program_id)=(me.institution_id,program);
      END IF;
      IF FOUND THEN
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions','public_route',program,enabled::text);
      END IF;
      RETURN 'ok';
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.public_admission_programs(campus text,allow_demo boolean)
      RETURNS TABLE(id uuid,name text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT p.id,p.name FROM portal.institutions i JOIN portal.public_admission_routes r ON r.institution_id=i.id
      JOIN portal.programs p ON (p.institution_id,p.id)=(i.id,r.program_id)
      WHERE i.slug=campus AND i.active AND (allow_demo OR NOT i.demo_only)
      AND EXISTS (SELECT 1 {COUNSELOR} AND (b.institution_id,b.user_id)=(i.id,r.counselor_id))
      ORDER BY p.name,p.id LIMIT 200
    $$""")
    op.execute(f"""CREATE FUNCTION portal.submit_public_admission(campus text,program uuid,target uuid,
      applicant text,contact text,peer bytea,allow_demo boolean) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE route record; tries integer;
    BEGIN
      SELECT r.* INTO route FROM portal.institutions i JOIN portal.public_admission_routes r ON r.institution_id=i.id
      WHERE i.slug=campus AND i.active AND (allow_demo OR NOT i.demo_only) AND r.program_id=program
      AND EXISTS (SELECT 1 {COUNSELOR} AND (b.institution_id,b.user_id)=(i.id,r.counselor_id));
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      INSERT INTO portal.admission_inquiry_limits VALUES(route.institution_id,peer,date_trunc('hour',statement_timestamp()),1)
      ON CONFLICT(institution_id,ip_digest,hour_bucket)
        DO UPDATE SET attempts=least(admission_inquiry_limits.attempts+1,11)
      RETURNING attempts INTO tries;
      IF tries>10 THEN RETURN 'limited'; END IF;
      INSERT INTO portal.admissions(institution_id,id,counselor_id,program_id,full_name,email,source)
      VALUES(route.institution_id,target,route.counselor_id,program,applicant,contact,'website')
      ON CONFLICT DO NOTHING;
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.admission_interview(target uuid)
      RETURNS TABLE(starts_at timestamptz,ends_at timestamptz,location text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT i.starts_at,i.ends_at,i.location FROM portal.staff_actor() me JOIN portal.admissions a USING(institution_id)
      JOIN portal.admission_interviews i ON (i.institution_id,i.admission_id)=(a.institution_id,a.id)
      WHERE a.id=target AND (me.role='management' OR (me.role='admissions' AND a.counselor_id=me.user_id))
    $$""")
    op.execute("""CREATE FUNCTION portal.schedule_admission_interview(target uuid,starts timestamptz,ends timestamptz,place text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; item record; before_time timestamptz;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='admissions';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended('admission-interviews:'||me.institution_id,0));
      SELECT a.stage INTO item FROM portal.admissions a
        WHERE (a.institution_id,a.id,a.counselor_id)=(me.institution_id,target,me.user_id) FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF item.stage<>'documents_verified' OR starts<=statement_timestamp() OR ends<=starts
        OR ends-starts>interval '4 hours' THEN RETURN 'conflict'; END IF;
      IF EXISTS (SELECT 1 FROM portal.admission_interviews i
        JOIN portal.admissions a ON (a.institution_id,a.id)=(i.institution_id,i.admission_id)
        WHERE i.institution_id=me.institution_id AND i.admission_id<>target AND a.counselor_id=me.user_id
          AND a.stage='documents_verified' AND tstzrange(i.starts_at,i.ends_at,'[)') && tstzrange(starts,ends,'[)')
      ) THEN RETURN 'conflict'; END IF;
      SELECT i.starts_at INTO before_time FROM portal.admission_interviews i
        WHERE (i.institution_id,i.admission_id)=(me.institution_id,target);
      INSERT INTO portal.admission_interviews VALUES(me.institution_id,target,starts,ends,place)
        ON CONFLICT(institution_id,admission_id) DO UPDATE
        SET starts_at=EXCLUDED.starts_at,ends_at=EXCLUDED.ends_at,location=EXCLUDED.location
        WHERE (admission_interviews.starts_at,admission_interviews.ends_at,admission_interviews.location)
          IS DISTINCT FROM (EXCLUDED.starts_at,EXCLUDED.ends_at,EXCLUDED.location);
      IF FOUND THEN
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions','schedule_interview',
          target,before_time::text,starts::text);
      END IF;
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.admission_offer_pdf_data(target uuid)
      RETURNS TABLE(institution text,program text,applicant text,roll_number text,fee_paise bigint,expires_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT i.name,p.name,a.full_name,a.roll_number,a.fee_paise,a.offer_expires_at
      FROM portal.staff_actor() me JOIN portal.admissions a USING(institution_id)
      JOIN portal.programs p ON (p.institution_id,p.id)=(a.institution_id,a.program_id)
      JOIN portal.institutions i ON i.id=a.institution_id
      WHERE a.id=target AND a.stage='offered' AND a.offer_expires_at>statement_timestamp() AND
        (me.role='management' OR (me.role='admissions' AND a.counselor_id=me.user_id))
    $$""")
    op.execute("""CREATE FUNCTION portal.grant_admission_status(target uuid,digest bytea)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='admissions';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      UPDATE portal.admissions SET status_digest=digest,status_expires_at=clock_timestamp()+interval '30 days'
      WHERE (institution_id,id,counselor_id)=(me.institution_id,target,me.user_id);
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions','grant_status_code',target,'issued');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.view_admission_status(target uuid,digest bytea,allow_demo boolean)
      RETURNS TABLE(stage text,updated_at timestamptz,interview_starts_at timestamptz,interview_ends_at timestamptz,
                    interview_location text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT a.stage,a.updated_at,v.starts_at,v.ends_at,v.location
      FROM portal.admissions a JOIN portal.institutions i ON i.id=a.institution_id
      LEFT JOIN portal.admission_interviews v ON (v.institution_id,v.admission_id)=(a.institution_id,a.id)
        AND a.stage='documents_verified' AND v.ends_at>statement_timestamp()
      WHERE a.id=target AND a.status_digest=digest AND a.status_expires_at>statement_timestamp()
        AND i.active AND (allow_demo OR NOT i.demo_only)
      LIMIT 1
    $$""")
    for function in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.admission_interviews) OR
      EXISTS(SELECT 1 FROM portal.public_admission_routes) OR EXISTS(SELECT 1 FROM portal.admissions WHERE status_digest IS NOT NULL)
      THEN RAISE EXCEPTION 'Preserve public admission routes and interviews before downgrading'; END IF; END $$""")
    for function in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{function}")
    op.execute("DROP TABLE portal.admission_interviews, portal.admission_inquiry_limits, portal.public_admission_routes")
    op.execute("ALTER TABLE portal.admissions DROP COLUMN status_digest, DROP COLUMN status_expires_at")
