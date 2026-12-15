import os

from alembic import context
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

load_dotenv()
url = make_url(os.environ["PORTAL_MIGRATION_DATABASE_URL"])
if url.drivername != "postgresql+psycopg":
    raise RuntimeError("Use a PostgreSQL psycopg migration URL")

if context.is_offline_mode():
    context.configure(url=url, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
