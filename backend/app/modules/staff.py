"""Staff session and workspace discovery."""

from dataclasses import replace
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import Connection, text

from app.core.database import set_identity
from app.modules import auth

ROLE_TITLES = {
    "professor": "Professor",
    "assistant_professor": "Assistant Professor",
    "mentor": "Mentor",
    "hod": "Head of Department",
    "management": "Management",
    "admissions": "Admissions",
    "finance": "Finance",
    "exam_cell": "Exam Cell",
    "academic_coordinator": "Academic Coordination",
    "hr": "Human Resources",
    "support": "Support",
    "hostel_transport": "Hostel and Transport",
    "user_admin": "User Administration",
}


class Role(BaseModel):
    id: UUID
    code: str
    title: str


class Workspace(BaseModel):
    name: str
    roles: list[Role]
    active_role: Role | None


class Selection(BaseModel):
    binding_id: UUID


class Access(BaseModel):
    access_token: str
    workspace: Workspace


def workspace(connection: Connection, identity: auth.Identity) -> Workspace:
    set_identity(connection, identity.institution, identity.user_id)
    session = connection.execute(text("""
        SELECT p.full_name, s.staff_binding_id
        FROM portal.sessions s
        JOIN portal.staff_profiles p USING (institution_id, user_id)
        WHERE s.id = :session AND s.institution_id = :institution AND s.user_id = :user_id
          AND s.staff AND s.role_version = :version AND p.active
          AND s.revoked_at IS NULL AND s.expires_at > clock_timestamp()
    """), session_params(identity)).one_or_none()
    if session is None:
        raise auth.unauthorized()
    rows = connection.execute(text("""
        SELECT id, role FROM portal.staff_role_bindings
        WHERE institution_id = :institution AND user_id = :user_id AND active
        ORDER BY role
    """), session_params(identity))
    roles = [Role(id=row.id, code=row.role, title=ROLE_TITLES[row.role]) for row in rows]
    if not roles:
        raise auth.unauthorized()
    active_role = next((role for role in roles if role.id == session.staff_binding_id), None)
    return Workspace(name=session.full_name, roles=roles, active_role=active_role)


def session_params(identity: auth.Identity) -> dict:
    return {
        "session": identity.session_id,
        "institution": identity.institution,
        "user_id": identity.user_id,
        "version": identity.role_version,
    }


def select_role(connection: Connection, identity: auth.Identity, binding_id: UUID,
                jwt_secret: str) -> Access:
    current = workspace(connection, identity)
    role = next((role for role in current.roles if role.id == binding_id), None)
    if role is None:
        raise HTTPException(403, "Role unavailable")
    version = connection.execute(text("""
        UPDATE portal.sessions s
        SET staff_binding_id = :binding, role_version = role_version + 1
        WHERE s.id = :session AND s.institution_id = :institution AND s.user_id = :user_id
          AND s.staff AND s.role_version = :version AND s.revoked_at IS NULL
          AND s.expires_at > clock_timestamp()
          AND EXISTS (SELECT 1 FROM portal.staff_role_bindings b
                      WHERE (b.institution_id, b.user_id, b.id) = (s.institution_id, s.user_id, :binding)
                        AND b.active)
        RETURNING role_version
    """), {**session_params(identity), "binding": binding_id}).scalar_one_or_none()
    if version is None:
        raise auth.unauthorized()
    selected = current.model_copy(update={"active_role": role})
    return Access(access_token=auth.make_access(replace(identity, role_version=version), jwt_secret),
                  workspace=selected)


class Dashboard(Role):
    metrics: dict[str, int]


def dashboard(connection: Connection, identity: auth.Identity) -> Dashboard:
    active = workspace(connection, identity).active_role
    if active is None:
        raise HTTPException(403, "Select an active staff role")
    metrics = connection.execute(text("""
        SELECT portal.staff_dashboard_metrics(:session, :version)
    """), session_params(identity)).scalar_one()
    if metrics is None:
        raise auth.unauthorized()
    return Dashboard(**active.model_dump(), metrics=metrics)


def activate(connection: Connection, identity: auth.Identity) -> Role:
    active = workspace(connection, identity).active_role
    if active is None:
        raise HTTPException(403, "Select an active staff role")
    connection.execute(text("""
        SELECT set_config('portal.staff_session', :session, true),
               set_config('portal.staff_version', :version, true)
    """), {"session": str(identity.session_id), "version": str(identity.role_version)})
    return active
