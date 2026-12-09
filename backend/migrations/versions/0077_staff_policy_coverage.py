"""Expand actions available for institution Staff restrictions."""

from alembic import op

revision = "0077_staff_policy_coverage"
down_revision = "0076_staff_oidc"
branch_labels = None
depends_on = None

BASE_ACTIONS = ("staff_invitation", "targeted_notices", "report_export")
ACTIONS = BASE_ACTIONS + (
    "staff_accounts", "approval_decisions", "teaching_assessments", "teaching_attendance",
    "teaching_curriculum", "teaching_marks", "teaching_discussions", "mentoring", "admissions",
    "finance", "staff_leave", "payroll", "logistics", "support", "academic_coordination",
    "exam_administration", "management_tasks", "management_feedback", "guardian_policy",
)


def replace_constraint(actions):
    values = ", ".join(f"'{action}'" for action in actions)
    op.execute(f"""ALTER TABLE portal.staff_action_requests
        DROP CONSTRAINT staff_action_requests_capability_check,
        ADD CONSTRAINT staff_action_requests_capability_check CHECK(capability IN ({values}))""")


def upgrade():
    replace_constraint(ACTIONS)


def downgrade():
    replace_constraint(BASE_ACTIONS)
