import pytest
from sqlalchemy.pool import QueuePool
from app.core.database import make_engine


def test_hosted_pooler_uses_restricted_role_and_tls():
    engine = make_engine('postgresql+psycopg://portal_app.zqsmzkvgwnaqumweumxj:synthetic@aws-0-ap-northeast-1.pooler.supabase.com:6543/postgres?sslmode=require')
    assert isinstance(engine.pool, QueuePool)
    assert engine.pool.size() == 3
    assert engine.pool._max_overflow == 0
    assert engine.hide_parameters is True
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


def test_staff_ui_can_be_served_without_enabling_demo_authentication():
    import secrets
    from fastapi.testclient import TestClient
    from app.main import create_app
    app = create_app('postgresql+psycopg://portal_app@127.0.0.1:1/not_connected',
                     secrets.token_urlsafe(48), demo_enabled=False, staff_ui_enabled=True)
    with TestClient(app) as client:
        page = client.get('/demo/staff')
        assert page.status_code == 200
        assert 'Staff workspace' in page.text
        assert client.get('/demo/assets/staff.js').status_code == 200
        from hashlib import sha256
        from pathlib import Path
        source = Path(__file__).parents[1] / "app/demo/assets/staff.js"
        assert "/demo/assets/staff.js?v=" + sha256(source.read_bytes()).hexdigest()[:16] in page.text
        assert page.headers["cache-control"] == "no-store"


def test_hosted_pool_stays_bounded_with_four_user_wait_budget():
    engine = make_engine("postgresql+psycopg://portal_app.abcdefghijklmnopqrst:synthetic@aws-0-ap-northeast-1.pooler.supabase.com:5432/postgres?sslmode=require")
    try:
        assert engine.pool.size() == 3
        assert engine.pool._max_overflow == 0
        assert engine.pool.timeout() == 30
    finally:
        engine.dispose()
