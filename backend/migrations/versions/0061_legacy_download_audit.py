"""Audit authorized legacy proof downloads without storing file contents."""

from alembic import op

revision = "0061_legacy_download_audit"
down_revision = "0060_stop_prices_calendar"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.legacy_download_audit (
      institution_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(),
      actor_id uuid NOT NULL, artifact text NOT NULL CHECK(artifact IN ('document_proof','leave_proof')),
      record_id uuid NOT NULL, occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      PRIMARY KEY(institution_id,id),
      FOREIGN KEY(institution_id,actor_id) REFERENCES portal.memberships
    )""")
    op.execute("ALTER TABLE portal.legacy_download_audit ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE INDEX legacy_download_recent ON portal.legacy_download_audit(institution_id,occurred_at DESC,id)""")
    op.execute("""CREATE FUNCTION portal.audit_legacy_proof(target uuid, artifact text) RETURNS bytea
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE document bytea;
    BEGIN
      document := CASE artifact
        WHEN 'document_proof' THEN portal.document_review_attachment(target)
        WHEN 'leave_proof' THEN portal.leave_review_proof(target)
      END;
      IF document IS NOT NULL THEN
        INSERT INTO portal.legacy_download_audit(institution_id,actor_id,artifact,record_id)
        VALUES(nullif(current_setting('portal.institution_id',true),'')::uuid,
               nullif(current_setting('portal.user_id',true),'')::uuid,artifact,target);
      END IF;
      RETURN document;
    END $$""")
    op.execute("""CREATE FUNCTION portal.legacy_download_report()
      RETURNS TABLE(actor_id uuid,artifact text,record_id uuid,occurred_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT l.actor_id,l.artifact,l.record_id,l.occurred_at FROM portal.staff_actor() a
      JOIN portal.legacy_download_audit l USING(institution_id) WHERE a.role='management'
      ORDER BY l.occurred_at DESC,l.id LIMIT 100
    $$""")
    for signature in ("audit_legacy_proof(uuid,text)", "legacy_download_report()"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.legacy_download_audit)
      THEN RAISE EXCEPTION 'Preserve legacy download audit entries before downgrading'; END IF; END $$""")
    op.execute("DROP FUNCTION portal.legacy_download_report(), portal.audit_legacy_proof(uuid,text)")
    op.execute("DROP TABLE portal.legacy_download_audit")
