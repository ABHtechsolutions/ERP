"""Track interview calendar synchronization without replacing interview records."""

from alembic import op

revision = "0086_admission_calendar_sync"
down_revision = "0085_external_fee_reminders"
branch_labels = None
depends_on = None

WORKER = ("next_admission_calendar(text,boolean)", "finish_admission_calendar(uuid,uuid,integer,boolean,text,boolean)")


def upgrade():
    op.execute("""CREATE TABLE portal.admission_calendar_sync (
      institution_id uuid NOT NULL,admission_id uuid NOT NULL,synced_sequence integer NOT NULL DEFAULT -1,
      synced_cancelled boolean NOT NULL DEFAULT false,etag text,
      delivered_at timestamptz,attempts integer NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 5),
      retry_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      PRIMARY KEY(institution_id,admission_id),
      FOREIGN KEY(institution_id,admission_id) REFERENCES portal.admission_interviews
    );
    ALTER TABLE portal.admission_calendar_sync ENABLE ROW LEVEL SECURITY;
    """)
    op.execute("""CREATE FUNCTION portal.next_admission_calendar(school text,synthetic boolean)
      RETURNS TABLE(campus uuid,admission_id uuid,starts_at timestamptz,ends_at timestamptz,location text,
                    sequence integer,updated_at timestamptz,cancelled boolean,etag text)
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      BEGIN
        INSERT INTO portal.admission_calendar_sync(institution_id,admission_id)
        SELECT i.institution_id,i.admission_id FROM portal.admission_interviews i
        JOIN portal.institutions t ON t.id=i.institution_id
        WHERE t.slug=school AND t.active AND (synthetic OR NOT t.demo_only) ON CONFLICT DO NOTHING;
        RETURN QUERY SELECT i.institution_id,i.admission_id,i.starts_at,i.ends_at,i.location,
          i.calendar_sequence,CASE WHEN a.stage='rejected' THEN a.updated_at ELSE i.calendar_updated_at END,
          a.stage='rejected',s.etag
        FROM portal.admission_calendar_sync s JOIN portal.admission_interviews i USING(institution_id,admission_id)
        JOIN portal.admissions a ON (a.institution_id,a.id)=(i.institution_id,i.admission_id)
        JOIN portal.institutions t ON t.id=i.institution_id
        WHERE t.slug=school AND t.active AND (synthetic OR NOT t.demo_only)
          AND (s.synced_sequence<i.calendar_sequence OR s.synced_cancelled IS DISTINCT FROM (a.stage='rejected'))
          AND s.attempts<5 AND s.retry_at<=clock_timestamp()
        ORDER BY s.retry_at,i.admission_id LIMIT 1 FOR UPDATE OF s,i SKIP LOCKED;
      END $$""")
    op.execute("""CREATE FUNCTION portal.finish_admission_calendar(
      campus uuid,application uuid,version integer,cancelled boolean,remote_etag text,success boolean)
      RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      UPDATE portal.admission_calendar_sync s SET attempts=CASE WHEN success THEN 0 ELSE s.attempts+1 END,
        retry_at=clock_timestamp()+interval '15 minutes',
        synced_sequence=CASE WHEN success THEN version ELSE s.synced_sequence END,
        synced_cancelled=CASE WHEN success THEN cancelled ELSE s.synced_cancelled END,
        etag=CASE WHEN success THEN remote_etag ELSE s.etag END,
        delivered_at=CASE WHEN success THEN clock_timestamp() ELSE s.delivered_at END
      WHERE (s.institution_id,s.admission_id)=(campus,application)
    $$""")
    op.execute("""CREATE FUNCTION portal.admission_calendar_status(target uuid)
      RETURNS TABLE(sequence integer,synced_sequence integer,delivered_at timestamptz,attempts integer)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT i.calendar_sequence,s.synced_sequence,s.delivered_at,s.attempts
      FROM portal.staff_actor() me JOIN portal.admissions a USING(institution_id)
      JOIN portal.admission_interviews i ON (i.institution_id,i.admission_id)=(a.institution_id,a.id)
      LEFT JOIN portal.admission_calendar_sync s ON (s.institution_id,s.admission_id)=(i.institution_id,i.admission_id)
      WHERE a.id=target AND (me.role='management' OR me.role='admissions' AND a.counselor_id=me.user_id)
    $$""")
    op.execute("""CREATE FUNCTION portal.reset_admission_calendar_retry() RETURNS trigger
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE application uuid;
      BEGIN
        IF TG_TABLE_NAME='admission_interviews' THEN
          IF NEW.calendar_sequence=OLD.calendar_sequence THEN RETURN NEW; END IF;
          application:=NEW.admission_id;
        ELSE
          IF (NEW.stage='rejected')=(OLD.stage='rejected') THEN RETURN NEW; END IF;
          application:=NEW.id;
        END IF;
        UPDATE portal.admission_calendar_sync SET attempts=0,retry_at=clock_timestamp()
          WHERE (institution_id,admission_id)=(NEW.institution_id,application);
        RETURN NEW;
      END $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.reset_admission_calendar_retry() FROM PUBLIC")
    op.execute("""CREATE TRIGGER reset_interview_sync AFTER UPDATE ON portal.admission_interviews
      FOR EACH ROW EXECUTE FUNCTION portal.reset_admission_calendar_retry();
      CREATE TRIGGER reset_interview_cancellation_sync AFTER UPDATE OF stage ON portal.admissions
      FOR EACH ROW EXECUTE FUNCTION portal.reset_admission_calendar_retry();
    """)
    for signature in (*WORKER, "admission_calendar_status(uuid)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.admission_calendar_status(uuid) TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS(SELECT 1 FROM portal.admission_calendar_sync) THEN RAISE EXCEPTION 'Preserve calendar synchronization history'; END IF;
    END $$""")
    op.execute("DROP FUNCTION portal.admission_calendar_status(uuid)")
    for signature in reversed(WORKER):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP TRIGGER reset_interview_sync ON portal.admission_interviews")
    op.execute("DROP TRIGGER reset_interview_cancellation_sync ON portal.admissions")
    op.execute("DROP FUNCTION portal.reset_admission_calendar_retry()")
    op.execute("DROP TABLE portal.admission_calendar_sync")
