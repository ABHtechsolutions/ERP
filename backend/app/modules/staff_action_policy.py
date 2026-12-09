"""Requests for additional institution restrictions on existing Staff permissions."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, StringConstraints, model_validator

Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


CATALOG = {
    "staff_invitation": ('Staff invitations', ('user_admin',)),
    "targeted_notices": ('Targeted notice publishing', ('management', 'mentor', 'professor', 'assistant_professor')),
    "report_export": ('Staff report exports', ('management', 'finance', 'hr', 'mentor', 'professor', 'assistant_professor', 'hod', 'academic_coordinator')),
    "staff_accounts": ('Staff account and role changes', ('user_admin',)),
    "approval_decisions": ('Workflow approval decisions', ('management',)),
    "teaching_assessments": ('Assignment and quiz authoring and grading', ('professor', 'assistant_professor')),
    "teaching_attendance": ('Attendance entry, publication and correction', ('professor', 'assistant_professor', 'hod', 'academic_coordinator')),
    "teaching_curriculum": ('Curriculum changes and review', ('professor', 'assistant_professor', 'hod', 'academic_coordinator')),
    "teaching_marks": ('Marks submission, review and finalization', ('professor', 'assistant_professor', 'hod', 'exam_cell')),
    "teaching_discussions": ('Course discussion moderation', ('professor', 'assistant_professor', 'hod')),
    "mentoring": ('Mentoring cases, guardian follow-ups and Student chat', ('mentor', 'professor', 'assistant_professor')),
    "admissions": ('Admissions applications, interviews, offers and enrollment', ('admissions', 'management', 'finance', 'academic_coordinator')),
    "finance": ('Invoice, payment and finance adjustment changes', ('finance', 'management')),
    "staff_leave": ('Staff leave policies and decisions', ('hr', 'hod')),
    "payroll": ('Payroll input and review', ('hr', 'management')),
    "logistics": ('Hostel and transport changes', ('hostel_transport', 'management')),
    "support": ('Support ticket actions', ('support',)),
    "academic_coordination": ('Faculty allocation and class scheduling', ('academic_coordinator',)),
    "exam_administration": ('Exam, eligibility and hall ticket changes', ('exam_cell',)),
    "management_tasks": ('Assigning Staff tasks', ('management',)),
    "management_feedback": ('Publishing faculty survey templates', ('management',)),
    "guardian_policy": ('Guardian authorization and risk policies', ('management',)),
}


class PolicyRequest(BaseModel):
    id: UUID
    role: str
    capability: str
    blocked: bool
    reason: Note

    @model_validator(mode="after")
    def supported_role_and_action(self):
        if self.capability not in CATALOG or self.role not in CATALOG[self.capability][1]:
            raise ValueError("Choose a supported role for this action")
        return self


class PolicyDecision(BaseModel):
    approve: bool
    note: Note
