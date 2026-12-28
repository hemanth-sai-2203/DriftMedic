"""Focused environment validation tests using no external database."""

from __future__ import annotations

import pytest

from backend.app.core.config import ConfigurationError, get_settings


def test_development_without_database_url_uses_local_sqlite(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert get_settings().database_url == "sqlite:///./driftmedic_local.db"


@pytest.mark.parametrize("database_url", [None, "", "   "])
def test_production_without_nonblank_database_url_fails_closed(monkeypatch, database_url):
    monkeypatch.setenv("APP_ENV", "production")
    if database_url is None:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    else:
        monkeypatch.setenv("DATABASE_URL", database_url)

    with pytest.raises(ConfigurationError, match="DATABASE_URL must be explicitly configured") as exc:
        get_settings()

    assert "password" not in str(exc.value).lower()
    assert "secret" not in str(exc.value).lower()


def test_production_with_database_url_passes_configuration_validation(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    configured_url = "postgresql://audit-user:nonprinted-test-value@localhost/audit_db"
    monkeypatch.setenv("DATABASE_URL", configured_url)

    settings = get_settings()

    assert settings.database_url == configured_url

