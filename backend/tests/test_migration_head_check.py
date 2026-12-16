import sys
import pytest
from scripts.check_migration_head import main


def test_head_check_refuses_missing_disposable_environment(monkeypatch):
    monkeypatch.delenv('PORTAL_TEST_OWNER_URL',raising=False)
    monkeypatch.setattr(sys,'argv',['check','--test-environment'])
    with pytest.raises(SystemExit,match='disposable student_portal_test'):main()


def test_head_check_refuses_original_database_before_connection(monkeypatch):
    monkeypatch.setenv('PORTAL_TEST_OWNER_URL','postgresql+psycopg://portal_owner@127.0.0.1/student_portal')
    monkeypatch.setattr(sys,'argv',['check','--test-environment'])
    with pytest.raises(SystemExit,match='disposable student_portal_test'):main()


def test_head_check_matches_real_disposable_schema_without_writes(monkeypatch,capsys):
    monkeypatch.setattr(sys,'argv',['check','--test-environment'])
    main()
    output=capsys.readouterr().out
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    for head in ScriptDirectory.from_config(Config("alembic.ini")).get_heads():
        assert f"Code head: {head}" in output
        assert f"Database head: {head}" in output
    assert 'PASS: migration heads match (read-only)' in output
