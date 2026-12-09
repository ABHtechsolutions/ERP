import pytest
from sqlalchemy.pool import NullPool
from app.core.database import make_engine


def test_hosted_pooler_uses_restricted_role_and_tls():
    engine = make_engine('postgresql+psycopg://portal_app.zqsmzkvgwnaqumweumxj:synthetic@aws-0-ap-northeast-1.pooler.supabase.com:6543/postgres?sslmode=require')
    assert isinstance(engine.pool, NullPool)
    _, options = engine.dialect.create_connect_args(engine.url)
    assert options['sslmode'] == 'require'
    engine.dispose()
    for login in ('postgres.zqsmzkvgwnaqumweumxj', 'portal_owner.zqsmzkvgwnaqumweumxj', 'portal_app.'):
        with pytest.raises(ValueError, match='portal_app'):
            make_engine(f'postgresql+psycopg://{login}:synthetic@aws-0-ap-northeast-1.pooler.supabase.com:5432/postgres?sslmode=require')
    with pytest.raises(ValueError, match='TLS'):
        make_engine('postgresql+psycopg://portal_app:synthetic@db.zqsmzkvgwnaqumweumxj.supabase.co/postgres')
    with pytest.raises(ValueError, match='portal_app'):
        make_engine('postgresql+psycopg://portal_app.zqsmzkvgwnaqumweumxj:synthetic@untrusted.example/postgres?sslmode=require')
