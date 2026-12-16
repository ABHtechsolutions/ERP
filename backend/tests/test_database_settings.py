import pytest

from app.core.database import make_engine, pool_size

REF = "abcdefghijklmnopqrst"
POOLER = "aws-0-ap-northeast-1.pooler.supabase.com"


@pytest.mark.parametrize("url", [
    f"postgresql+psycopg://portal_app.{REF}:PASSWORD@{POOLER}:5432/postgres?sslmode=require",
    f"postgresql+psycopg://portal_app.{REF}:secret@HOST:5432/postgres?sslmode=require",
    f"postgresql+psycopg://portal_app.PROJECTREF:secret@{POOLER}:5432/postgres?sslmode=require",
])
def test_placeholder_urls_get_a_clear_error(url):
    with pytest.raises(ValueError, match="placeholder"):
        make_engine(url)


def test_real_looking_url_is_accepted():
    engine = make_engine(f"postgresql+psycopg://portal_app.{REF}:secret@{POOLER}:5432/postgres?sslmode=require")
    assert engine.pool.size() == pool_size()
    engine.dispose()


def test_pool_size_defaults_and_overrides(monkeypatch):
    monkeypatch.delenv("PORTAL_DB_POOL_SIZE", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    assert pool_size() == 3
    monkeypatch.setenv("VERCEL", "1")
    assert pool_size() == 2
    monkeypatch.setenv("PORTAL_DB_POOL_SIZE", "5")
    assert pool_size() == 5
    monkeypatch.setenv("PORTAL_DB_POOL_SIZE", "500")
    assert pool_size() == 10
    monkeypatch.setenv("PORTAL_DB_POOL_SIZE", "abc")
    assert pool_size() == 2
