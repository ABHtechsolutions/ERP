from uuid import UUID

from sqlalchemy import Connection, create_engine, text
from sqlalchemy.engine import make_url


def make_engine(database_url: str):
    url = make_url(database_url)
    if url.drivername != "postgresql+psycopg" or url.username != "portal_app":
        raise ValueError("The API must use the PostgreSQL portal_app role")
    return create_engine(url, pool_pre_ping=True)


def set_identity(connection: Connection, institution_id: UUID, user_id: UUID) -> None:
    connection.execute(
        text("""
            SELECT set_config('portal.institution_id', :institution, true),
                   set_config('portal.user_id', :student_user, true)
        """),
        {"institution": str(institution_id), "student_user": str(user_id)},
    )
