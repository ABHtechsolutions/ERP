"""Use the same course scope for quiz listing, editing, and publication."""

from alembic import op

revision = "0065_quiz_authoring_scope"
down_revision = "0064_student_reporting"
branch_labels = None
depends_on = None

TENANT = "nullif(current_setting('portal.institution_id', true), '')::uuid"
ACTOR = "nullif(current_setting('portal.user_id', true), '')::uuid"


def replace_quiz_listing(scope, predicate):
    op.execute(f"""CREATE OR REPLACE FUNCTION portal.authored_quizzes()
      RETURNS TABLE(id uuid, offering_id uuid, title text, due_at timestamptz, duration_minutes integer,
                    attempt_limit integer, published boolean, questions jsonb)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT q.id,q.offering_id,q.title,q.due_at,q.duration_minutes,q.attempt_limit,q.published,
        coalesce((SELECT jsonb_agg(jsonb_build_object('prompt', item.prompt, 'choices', item.choices,
          'answer', item.answer) ORDER BY item.position)
          FROM portal.quiz_questions item
          WHERE (item.institution_id,item.offering_id,item.quiz_id)=(q.institution_id,q.offering_id,q.id)), '[]')
      FROM portal.quizzes q {scope}
      WHERE q.institution_id={TENANT} {predicate}
      ORDER BY q.due_at DESC,q.id LIMIT 100
    $$""")


def upgrade():
    replace_quiz_listing("JOIN portal.assessment_courses() c ON c.id=q.offering_id", "")


def downgrade():
    replace_quiz_listing("JOIN portal.assignment_reviewers r USING (institution_id,offering_id)",
                         f"AND r.user_id={ACTOR}")
