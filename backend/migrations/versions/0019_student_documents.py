"""Store private student documents and issued certificates."""

from alembic import op

revision = "0019_student_documents"
down_revision = "0018_student_fees"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.student_documents (
        institution_id uuid NOT NULL, id uuid NOT NULL, user_id uuid NOT NULL,
        kind text NOT NULL CHECK (kind IN ('identity','prior_marksheet','category','bonafide','transfer','transcript','admission_letter')),
        purpose text NOT NULL CHECK (length(btrim(purpose)) BETWEEN 1 AND 1000),
        attachment bytea CHECK (attachment IS NULL OR octet_length(attachment) BETWEEN 8 AND 5242880),
        issued_pdf bytea CHECK (issued_pdf IS NULL OR octet_length(issued_pdf) BETWEEN 8 AND 5242880),
        status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','verified','rejected','issued')),
        reviewed_by uuid, reviewed_at timestamptz, review_note text,
        submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY (institution_id,id),
        FOREIGN KEY (institution_id,user_id) REFERENCES portal.students (institution_id,user_id),
        FOREIGN KEY (institution_id,reviewed_by) REFERENCES portal.memberships (institution_id,user_id),
        CHECK ((status = 'issued') = (issued_pdf IS NOT NULL)),
        CHECK ((status = 'pending') = (reviewed_at IS NULL)),
        CHECK (kind NOT IN ('identity','prior_marksheet','category') OR attachment IS NOT NULL)
    )""")
    tenant = "nullif(current_setting('portal.institution_id', true), '')::uuid"
    actor = "nullif(current_setting('portal.user_id', true), '')::uuid"
    own = f"institution_id = {tenant} AND user_id = {actor}"
    op.execute("ALTER TABLE portal.student_documents ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY own_documents ON portal.student_documents FOR SELECT TO portal_app USING ({own})")
    op.execute(f"""CREATE POLICY submit_documents ON portal.student_documents FOR INSERT TO portal_app
        WITH CHECK ({own} AND status = 'pending' AND kind <> 'admission_letter')""")
    op.execute("GRANT SELECT ON portal.student_documents TO portal_app")
    op.execute("GRANT INSERT (institution_id,id,user_id,kind,purpose,attachment) ON portal.student_documents TO portal_app")
    op.execute(f"""CREATE FUNCTION portal.document_review_queue()
        RETURNS TABLE(id uuid, student text, kind text, purpose text, has_attachment boolean)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT d.id,s.full_name,d.kind,d.purpose,d.attachment IS NOT NULL
        FROM portal.student_documents d JOIN portal.students s USING (institution_id,user_id)
        WHERE d.institution_id = {tenant} AND d.user_id <> {actor} AND d.status = 'pending'
          AND portal.service_access(d.institution_id,'documents')
        ORDER BY d.submitted_at,d.id LIMIT 100
        $$""")
    op.execute(f"""CREATE FUNCTION portal.document_review_attachment(target uuid) RETURNS bytea
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT attachment FROM portal.student_documents WHERE institution_id = {tenant} AND id = target
          AND user_id <> {actor} AND portal.service_access(institution_id,'documents')
        $$""")
    op.execute(f"""CREATE FUNCTION portal.decide_student_document(target uuid, outcome text, note text, document bytea)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE item portal.student_documents%ROWTYPE;
    BEGIN
        SELECT * INTO item FROM portal.student_documents WHERE institution_id = {tenant} AND id = target
         AND user_id <> {actor} AND portal.service_access(institution_id,'documents') FOR UPDATE;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF item.status = outcome AND item.review_note = note AND item.issued_pdf IS NOT DISTINCT FROM document
          THEN RETURN 'ok'; END IF;
        IF item.status <> 'pending' THEN RETURN 'conflict'; END IF;
        IF NOT ((outcome = 'issued' AND item.kind IN ('bonafide','transfer','transcript') AND document IS NOT NULL)
           OR (outcome = 'verified' AND item.kind IN ('identity','prior_marksheet','category') AND document IS NULL)
           OR (outcome = 'rejected' AND document IS NULL)) THEN RETURN 'invalid'; END IF;
        UPDATE portal.student_documents SET status = outcome, reviewed_by = {actor}, reviewed_at = clock_timestamp(),
            review_note = note, issued_pdf = document
        WHERE institution_id = item.institution_id AND id = item.id;
        RETURN 'ok';
    END $$""")
    for name in ("document_review_queue()", "document_review_attachment(uuid)", "decide_student_document(uuid, text, text, bytea)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{name} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{name} TO portal_app")


def downgrade():
    raise RuntimeError("Student documents and certificate records must be preserved.")
