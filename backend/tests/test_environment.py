import pytest

from backend.environment import (
    UnsafeDatabaseError,
    app_env,
    is_remote_database,
    production_warnings,
)
from backend.orm.session import build_engine, normalize_database_url

LOCAL = "postgresql://paragraphy:paragraphy@db:5432/paragraphy"
REMOTE = "postgresql://postgres.ref:s3cret@aws-0-x.pooler.supabase.com:5432/postgres"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("ALLOW_REMOTE_DB", raising=False)


@pytest.mark.parametrize(
    ("url", "remote"),
    [
        (LOCAL, False),
        ("postgresql://u:p@localhost:5433/x", False),
        ("postgresql:///x?host=/var/run/postgresql", False),
        ("sqlite:////tmp/x.db", False),
        (REMOTE, True),
        ("postgresql://u:p@localhost/x?host=db.example.com", True),
    ],
)
def test_is_remote_database(url, remote):
    assert is_remote_database(normalize_database_url(url)) is remote


@pytest.mark.parametrize("env", [None, "", "development", "prod", "staging"])
def test_non_production_refuses_remote_db(monkeypatch, env):
    if env is not None:
        monkeypatch.setenv("APP_ENV", env)
    with pytest.raises(UnsafeDatabaseError) as error:
        build_engine(normalize_database_url(REMOTE))
    assert "s3cret" not in str(error.value)


def test_local_db_is_allowed_in_development():
    build_engine(normalize_database_url(LOCAL)).dispose()


@pytest.mark.parametrize(
    ("name", "value"), [("APP_ENV", "production"), ("ALLOW_REMOTE_DB", "true")]
)
def test_remote_db_is_allowed_when_explicit(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    build_engine(normalize_database_url(REMOTE)).dispose()


def test_production_warns_about_development_settings(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET_KEY", "")
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:5173")
    monkeypatch.setenv("OAUTH_REDIRECT_BASE_URL", "")
    monkeypatch.setenv("CORS_ORIGIN", "https://example.com")
    text = "\n".join(production_warnings(LOCAL))
    for name in ("DATABASE_URL", "JWT_SECRET_KEY", "FRONTEND_URL", "OAUTH_REDIRECT"):
        assert name in text
    assert "CORS_ORIGIN" not in text


def test_production_with_proper_settings_has_no_warnings(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET_KEY", "x" * 64)
    for name in ("FRONTEND_URL", "OAUTH_REDIRECT_BASE_URL", "CORS_ORIGIN"):
        monkeypatch.setenv(name, "https://example.com")
    assert production_warnings(REMOTE) == []


def test_development_has_no_production_warnings():
    assert app_env() == "development"
    assert production_warnings(LOCAL) == []
