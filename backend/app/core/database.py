import os
from uuid import UUID

from sqlalchemy import Connection, create_engine, text
from sqlalchemy.engine import make_url


def pool_size() -> int:
    """Connections kept per backend process. Vercel starts many short-lived processes, so each keeps fewer to stay
    under Supabase's per-role connection cap. PORTAL_DB_POOL_SIZE overrides (1 to 10)."""
    try:
        configured = int(os.getenv('PORTAL_DB_POOL_SIZE', ''))
    except ValueError:
        configured = 0
    if configured > 0:
        return min(configured, 10)
    return 2 if os.getenv('VERCEL') else 3


def make_engine(database_url: str):
    url = make_url(database_url)
    host = (url.host or '').lower()
    if (url.password or '') in {'PASSWORD', 'YOUR_PASSWORD', 'REPLACE_PRIVATELY'} or host in {'host', 'pooler_host'} \
            or 'PROJECTREF' in (url.username or ''):
        raise ValueError('The database URL still contains a placeholder (PASSWORD, HOST or PROJECTREF). '
                         'Replace it with your real Supabase values.')
    supabase_pool = host.endswith('.pooler.supabase.com')
    username = url.username or ''
    # Supavisor selects the project using a role.project-ref login. The effective
    # PostgreSQL role must still be the restricted portal_app role.
    restricted_login = username == 'portal_app' or (
        supabase_pool and username.startswith('portal_app.')
        and len(username.split('.', 1)[1]) == 20
        and username.split('.', 1)[1].isalnum()
    )
    if url.drivername != 'postgresql+psycopg' or not restricted_login:
        raise ValueError('The API must use the PostgreSQL portal_app role')
    local = url.host in (None, 'localhost', '127.0.0.1', '::1')
    if not local and url.query.get('sslmode') not in ('require', 'verify-ca', 'verify-full'):
        raise ValueError('Hosted PostgreSQL requires an explicit TLS sslmode')
    options = {'pool_pre_ping': True, 'hide_parameters': True, 'connect_args': {'connect_timeout': 5}}
    if supabase_pool:
        # Supavisor session mode has a per-role client cap. Reuse a bounded pool
        # instead of opening one connection for every simultaneous UI request.
        # Three connections per process (two on Vercel) also leaves room for four local backends
        # against the verified 15-client testing pool. Identity is transaction-local.
        options.update(pool_size=pool_size(), max_overflow=0, pool_timeout=30, pool_recycle=300)
        # Remain compatible with transaction-mode poolers too.
        options['connect_args']['prepare_threshold'] = None
    return create_engine(url, **options)


def set_identity(connection: Connection, institution_id: UUID, user_id: UUID) -> None:
    connection.execute(
        text("""
            SELECT set_config('portal.institution_id', :institution, true),
                   set_config('portal.user_id', :student_user, true)
        """),
        {'institution': str(institution_id), 'student_user': str(user_id)},
    )
