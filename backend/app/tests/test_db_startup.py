"""The API must start (degraded) when the database is unreachable, not crash."""
import alembic.command

from app import main


def test_db_startup_returns_false_instead_of_raising_when_migrations_fail(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("database unreachable")

    monkeypatch.setattr(alembic.command, "upgrade", boom)

    assert main._run_db_startup() is False


def test_db_startup_returns_false_when_table_creation_fails(monkeypatch):
    monkeypatch.setattr(alembic.command, "upgrade", lambda *a, **k: None)

    def boom(*args, **kwargs):
        raise RuntimeError("database unreachable")

    monkeypatch.setattr(main.Base.metadata, "create_all", boom)

    assert main._run_db_startup() is False
