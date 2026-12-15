"""Shared testing startup must fail before reaching an unintended database."""
import sys
from pathlib import Path
import pytest
from scripts.run_shared_portals import main


def test_shared_launcher_requires_private_file_before_starting(monkeypatch,tmp_path):
    monkeypatch.setattr(sys,'argv',['launcher','--env-file',str(tmp_path/'missing.env'),'--check'])
    with pytest.raises(SystemExit,match='Private backend-runtime.env is missing'):main()


@pytest.mark.parametrize('url',[
    'postgresql+psycopg://portal_app@127.0.0.1/original_database',
    'postgresql+psycopg://portal_app.differentproject0000@aws.example.pooler.supabase.com/postgres?sslmode=require',
    'postgresql+psycopg://portal_owner@127.0.0.1/postgres',
])
def test_shared_launcher_rejects_local_owner_and_wrong_project_before_connection(monkeypatch,tmp_path,url):
    path=tmp_path/'private.env';path.write_text('PORTAL_DATABASE_URL='+url+'\nPORTAL_JWT_SECRET='+'synthetic-key-for-configuration-check-only'*2+'\n');path.chmod(0o600)
    monkeypatch.setattr(sys,'argv',['launcher','--env-file',str(path),'--check'])
    with pytest.raises(SystemExit,match='Shared test database verification failed'):main()


def test_shared_launcher_does_not_accept_same_ports(monkeypatch):
    monkeypatch.setattr(sys,'argv',['launcher','--backend-port','8028','--frontend-port','8028'])
    with pytest.raises(SystemExit,match='different localhost ports'):main()
