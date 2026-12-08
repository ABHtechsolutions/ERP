"""Track revaluation and publish corrections as new term-result revisions."""

from alembic import op

revision = "0014_revaluation"
down_revision = "0013_student_services"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.revaluations (
        institution_id uuid NOT NULL, user_id uuid NOT NULL, result_id uuid NOT NULL,
        offering_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(),
        reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 1 AND 1000),
        status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','proposed','approved','rejected')),
        submitted_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        proposed_by uuid, proposed_at timestamptz, proposal jsonb, recommendation text,
        decided_by uuid, decided_at timestamptz, decision_note text, corrected_result_id uuid,
        PRIMARY KEY (institution_id, id), UNIQUE (institution_id, user_id, result_id, offering_id),
        FOREIGN KEY (institution_id, result_id, offering_id) REFERENCES portal.term_result_lines (institution_id, result_id, offering_id),
        FOREIGN KEY (institution_id, user_id) REFERENCES portal.students (institution_id, user_id),
        FOREIGN KEY (institution_id, proposed_by) REFERENCES portal.memberships (institution_id, user_id),
        FOREIGN KEY (institution_id, decided_by) REFERENCES portal.memberships (institution_id, user_id),
        FOREIGN KEY (institution_id, corrected_result_id) REFERENCES portal.term_results (institution_id, id)
    )""")
    tenant = "nullif(current_setting('portal.institution_id', true), '')::uuid"
    actor = "nullif(current_setting('portal.user_id', true), '')::uuid"
    owns = f"institution_id = {tenant} AND user_id = {actor}"
    op.execute("ALTER TABLE portal.revaluations ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY own_revaluations ON portal.revaluations FOR SELECT TO portal_app USING ({owns})")
    op.execute(f"""CREATE POLICY request_revaluation ON portal.revaluations FOR INSERT TO portal_app
        WITH CHECK ({owns} AND status = 'pending' AND EXISTS (
            SELECT 1 FROM portal.term_result_lines l
            WHERE (l.institution_id,l.result_id,l.offering_id,l.user_id) =
                  (revaluations.institution_id,revaluations.result_id,revaluations.offering_id,revaluations.user_id)
        ))""")
    op.execute("""GRANT SELECT ON portal.revaluations TO portal_app""")
    op.execute("GRANT INSERT (institution_id, user_id, result_id, offering_id, reason) ON portal.revaluations TO portal_app")

    op.execute(f"""CREATE FUNCTION portal.revaluation_queue()
        RETURNS TABLE(id uuid, student text, course text, reason text, status text, proposal jsonb, recommendation text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT r.id, s.full_name, l.course_title, r.reason, r.status, r.proposal, r.recommendation
        FROM portal.revaluations r
        JOIN portal.students s USING (institution_id, user_id)
        JOIN portal.term_result_lines l USING (institution_id, result_id, offering_id)
        WHERE r.institution_id = {tenant} AND r.user_id <> {actor} AND (
            (r.status = 'pending' AND portal.service_access(r.institution_id, 'revaluation'))
            OR (r.status = 'proposed' AND portal.service_access(r.institution_id, 'management')
                AND r.proposed_by <> {actor}))
        ORDER BY r.submitted_at, r.id LIMIT 100
        $$""")
    op.execute(f"""CREATE FUNCTION portal.propose_revaluation(target uuid, correction jsonb, note text)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE item portal.revaluations%ROWTYPE;
    DECLARE source portal.term_results%ROWTYPE;
    BEGIN
        SELECT * INTO item FROM portal.revaluations
        WHERE institution_id = {tenant} AND id = target AND user_id <> {actor}
          AND portal.service_access(institution_id, 'revaluation') FOR UPDATE;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF item.status = 'proposed' AND item.proposed_by = {actor}
          AND item.proposal IS NOT DISTINCT FROM correction AND item.recommendation = note THEN RETURN 'ok'; END IF;
        IF item.status <> 'pending' THEN RETURN 'closed'; END IF;
        SELECT * INTO source FROM portal.term_results WHERE institution_id = item.institution_id AND id = item.result_id;
        IF source.published_at IS NULL THEN RETURN 'closed'; END IF;
        IF (correction->>'sgpa')::numeric NOT BETWEEN 0 AND source.gpa_scale
          OR (correction->>'cgpa')::numeric NOT BETWEEN 0 AND source.gpa_scale THEN RETURN 'invalid'; END IF;
        UPDATE portal.revaluations SET status = 'proposed', proposal = correction,
            proposed_by = {actor}, proposed_at = clock_timestamp(), recommendation = note
        WHERE institution_id = item.institution_id AND id = item.id;
        RETURN 'ok';
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.decide_revaluation(target uuid, approve boolean, note text)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE item portal.revaluations%ROWTYPE;
    DECLARE source portal.term_results%ROWTYPE;
    DECLARE published_id uuid;
    DECLARE next_version integer;
    BEGIN
        SELECT * INTO item FROM portal.revaluations WHERE institution_id = {tenant} AND id = target
          AND user_id <> {actor} AND proposed_by <> {actor} AND portal.service_access(institution_id, 'management')
        FOR UPDATE;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF item.status = (CASE WHEN approve THEN 'approved' ELSE 'rejected' END)
          AND item.decided_by = {actor} AND item.decision_note = note THEN RETURN 'ok'; END IF;
        IF item.status <> 'proposed' THEN RETURN 'closed'; END IF;
        IF approve AND item.proposal IS NULL THEN RETURN 'invalid'; END IF;
        IF approve THEN
            SELECT * INTO source FROM portal.term_results WHERE institution_id = item.institution_id AND id = item.result_id;
            PERFORM pg_advisory_xact_lock(hashtextextended(
                'term-result:' || source.institution_id || ':' || source.user_id || ':' || source.semester_id, 0));
            IF source.published_at IS NULL OR EXISTS (
                SELECT 1 FROM portal.term_results r WHERE
                    (r.institution_id,r.user_id,r.semester_id) = (source.institution_id,source.user_id,source.semester_id)
                    AND r.version > source.version
            ) THEN RETURN 'stale'; END IF;
            next_version := source.version + 1;
            INSERT INTO portal.term_results (institution_id, user_id, semester_id, version, gpa_scale, sgpa, cgpa,
                promotion_status, published_at)
            VALUES (source.institution_id, source.user_id, source.semester_id, next_version, source.gpa_scale,
                (item.proposal->>'sgpa')::numeric, (item.proposal->>'cgpa')::numeric,
                item.proposal->>'promotion_status', clock_timestamp())
            RETURNING id INTO published_id;
            INSERT INTO portal.term_result_lines (institution_id,result_id,user_id,semester_id,offering_id,
                 course_code,course_title,internal_marks,external_marks,total_marks,grade)
            SELECT l.institution_id,published_id,l.user_id,l.semester_id,l.offering_id,l.course_code,l.course_title,
                CASE WHEN l.offering_id = item.offering_id THEN (item.proposal->>'internal_marks')::numeric ELSE l.internal_marks END,
                CASE WHEN l.offering_id = item.offering_id THEN (item.proposal->>'external_marks')::numeric ELSE l.external_marks END,
                CASE WHEN l.offering_id = item.offering_id THEN (item.proposal->>'internal_marks')::numeric +
                    (item.proposal->>'external_marks')::numeric ELSE l.total_marks END,
                CASE WHEN l.offering_id = item.offering_id THEN item.proposal->>'grade' ELSE l.grade END
            FROM portal.term_result_lines l WHERE l.institution_id = item.institution_id AND l.result_id = item.result_id;
        END IF;
        UPDATE portal.revaluations SET status = CASE WHEN approve THEN 'approved' ELSE 'rejected' END,
            decided_by = {actor}, decided_at = clock_timestamp(), decision_note = note, corrected_result_id = published_id
        WHERE institution_id = item.institution_id AND id = item.id;
        RETURN 'ok';
    END $$""")
    for name in ("revaluation_queue()", "propose_revaluation(uuid, jsonb, text)", "decide_revaluation(uuid, boolean, text)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{name} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{name} TO portal_app")


def downgrade():
    raise RuntimeError("Published result revisions and revaluation decisions must be preserved.")
