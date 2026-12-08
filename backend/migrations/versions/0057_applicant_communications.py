"""Queue applicant updates atomically and preserve scoped communication history."""

from alembic import op

revision = "0057_applicant_communications"
down_revision = "0056_support_staff_routing"
branch_labels = None
depends_on = None

APP = ("admission_communication_history(uuid)", "log_admission_contact(uuid,uuid,text,text)", "export_targeted_notice_report()")
WORKER = ("next_applicant_update(boolean)", "finish_applicant_update(uuid,uuid,boolean)")


def upgrade():
    op.execute("""CREATE TABLE portal.admission_communications (
      institution_id uuid NOT NULL, admission_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(),
      kind text NOT NULL CHECK(kind IN ('inquiry','stage','interview','manual')),
      channel text NOT NULL CHECK(channel IN ('email','phone','meeting')),
      note text CHECK(length(btrim(note)) BETWEEN 1 AND 4000),
      actor_id uuid, created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
      destination text, attempts int NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 5),
      retry_at timestamptz NOT NULL DEFAULT statement_timestamp(), delivered_at timestamptz,
      PRIMARY KEY(institution_id,id),
      FOREIGN KEY(institution_id,admission_id) REFERENCES portal.admissions,
      FOREIGN KEY(institution_id,actor_id) REFERENCES portal.memberships,
      CHECK((kind='manual')=(actor_id IS NOT NULL)),
      CHECK((kind='manual')=(destination IS NULL))
    )""")
    op.execute("ALTER TABLE portal.admission_communications ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE INDEX applicant_updates_due ON portal.admission_communications(retry_at,id)
      WHERE kind<>'manual' AND delivered_at IS NULL AND attempts<5""")
    op.execute("""CREATE FUNCTION portal.queue_applicant_update() RETURNS trigger
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE event text; details text;
    BEGIN
      IF TG_TABLE_NAME='admission_interviews' THEN
        IF TG_OP='UPDATE' AND ROW(NEW.starts_at,NEW.ends_at,NEW.location)
           IS NOT DISTINCT FROM ROW(OLD.starts_at,OLD.ends_at,OLD.location) THEN RETURN NEW; END IF;
        INSERT INTO portal.admission_communications(institution_id,admission_id,kind,channel,note,destination)
        SELECT a.institution_id,a.id,'interview','email',lower(TG_OP),a.email
        FROM portal.admissions a WHERE (a.institution_id,a.id)=(NEW.institution_id,NEW.admission_id);
      ELSE
        IF TG_OP='INSERT' THEN
          IF NEW.source<>'website' THEN RETURN NEW; END IF;
          event := 'inquiry'; details := 'inquiry received';
        ELSE
          IF NEW.stage IS NOT DISTINCT FROM OLD.stage THEN RETURN NEW; END IF;
          event := 'stage'; details := NEW.stage;
        END IF;
        INSERT INTO portal.admission_communications(institution_id,admission_id,kind,channel,note,destination)
          VALUES(NEW.institution_id,NEW.id,event,'email',details,NEW.email);
      END IF;
      RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER queue_applicant_stage_update AFTER INSERT OR UPDATE OF stage ON portal.admissions
      FOR EACH ROW EXECUTE FUNCTION portal.queue_applicant_update()""")
    op.execute("""CREATE TRIGGER queue_applicant_interview_update AFTER INSERT OR UPDATE ON portal.admission_interviews
      FOR EACH ROW EXECUTE FUNCTION portal.queue_applicant_update()""")
    op.execute("""CREATE FUNCTION portal.admission_communication_history(target uuid)
      RETURNS TABLE(id uuid,kind text,channel text,note text,created_at timestamptz,status text,attempts int)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT c.id,c.kind,c.channel,c.note,c.created_at,
        CASE WHEN c.kind='manual' THEN 'logged' WHEN c.delivered_at IS NOT NULL THEN 'delivered'
             WHEN c.attempts>=5 THEN 'failed' WHEN c.attempts>0 THEN 'retrying' ELSE 'queued' END,c.attempts
      FROM portal.staff_actor() me JOIN portal.admissions a USING(institution_id)
      JOIN portal.admission_communications c ON (c.institution_id,c.admission_id)=(a.institution_id,a.id)
      WHERE a.id=target AND (me.role='management' OR (me.role='admissions' AND a.counselor_id=me.user_id))
      ORDER BY c.created_at DESC,c.id LIMIT 100
    $$""")
    op.execute("""CREATE FUNCTION portal.log_admission_contact(target uuid,event_id uuid,method text,details text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='admissions';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM 1 FROM portal.admissions WHERE (institution_id,id,counselor_id)=(me.institution_id,target,me.user_id)
        FOR SHARE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      INSERT INTO portal.admission_communications(institution_id,admission_id,id,kind,channel,note,actor_id)
      VALUES(me.institution_id,target,event_id,'manual',method,details,me.user_id) ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN
        IF EXISTS(SELECT 1 FROM portal.admission_communications c
          WHERE (c.institution_id,c.admission_id,c.id,c.actor_id,c.channel,c.note)=
            (me.institution_id,target,event_id,me.user_id,method,details)) THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'admissions','log_contact',target,method);
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.next_applicant_update(synthetic boolean)
      RETURNS TABLE(campus uuid,event_id uuid,destination text,kind text)
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT c.institution_id,c.id,c.destination,c.kind FROM portal.admission_communications c
      JOIN portal.institutions i ON i.id=c.institution_id
      WHERE i.active AND (synthetic AND c.destination ~* '[.](test|example|invalid)$' OR NOT synthetic AND NOT i.demo_only)
        AND c.kind<>'manual' AND c.delivered_at IS NULL
        AND c.attempts<5 AND c.retry_at<=statement_timestamp()
      ORDER BY c.retry_at,c.id LIMIT 1 FOR UPDATE OF c SKIP LOCKED
    $$""")
    op.execute("""CREATE FUNCTION portal.finish_applicant_update(campus uuid,event_id uuid,success boolean)
      RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      UPDATE portal.admission_communications
      SET attempts=attempts+1, delivered_at=CASE WHEN success THEN clock_timestamp() END,
          retry_at=clock_timestamp()+interval '15 minutes'
      WHERE (institution_id,id)=(campus,event_id) AND kind<>'manual' AND delivered_at IS NULL AND attempts<5
    $$""")
    op.execute("""CREATE FUNCTION portal.export_targeted_notice_report()
      RETURNS TABLE(id uuid,title text,audience text,published_at timestamptz,recipients bigint,delivered bigint,read_count bigint)
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE actor record; exported bigint;
    BEGIN
      SELECT * INTO actor FROM portal.staff_actor() WHERE role IN ('management','mentor','professor','assistant_professor');
      IF NOT FOUND THEN RETURN; END IF;
      RETURN QUERY SELECT * FROM portal.targeted_notice_report();
      GET DIAGNOSTICS exported=ROW_COUNT;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(actor.institution_id,actor.user_id,actor.binding_id,actor.role,'communications','export_delivery_report',
             actor.institution_id,exported::text);
    END $$""")
    for function in (*APP, *WORKER, "queue_applicant_update()"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
    for function in APP:
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.admission_communications)
      THEN RAISE EXCEPTION 'Preserve applicant communication history before downgrading'; END IF; END $$""")
    op.execute("DROP TRIGGER queue_applicant_stage_update ON portal.admissions")
    op.execute("DROP TRIGGER queue_applicant_interview_update ON portal.admission_interviews")
    for function in (*APP, *WORKER, "queue_applicant_update()"):
        op.execute(f"DROP FUNCTION portal.{function}")
    op.execute("DROP TABLE portal.admission_communications")
