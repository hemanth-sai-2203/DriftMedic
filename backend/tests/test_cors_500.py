"""Regression tests ensuring CORSMiddleware attaches headers on unexpected HTTP 500s."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_cors_header_present_on_unhandled_500_and_no_secret_leak(monkeypatch):
    allowed_origin = "http://localhost:3000"
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", allowed_origin)
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "true")
    monkeypatch.setenv("PUBLIC_INTERACTIVE_LAB_ENABLED", "true")

    app = create_app()

    @app.get("/__test/boom")
    def _boom():
        raise RuntimeError("sensitive_internal_token=super_secret_value")

    client = TestClient(app, raise_server_exceptions=False)

    # Normal cross-origin 200 still succeeds with CORS header.
    ok_res = client.get("/health/live", headers={"Origin": allowed_origin})
    assert ok_res.status_code == 200
    assert ok_res.headers.get("access-control-allow-origin") == allowed_origin
    assert "x-correlation-id" in ok_res.headers

    # Unhandled 500 still carries CORS header and redacts internal exception details.
    err_res = client.get("/__test/boom", headers={"Origin": allowed_origin})
    assert err_res.status_code == 500
    assert err_res.headers.get("access-control-allow-origin") == allowed_origin
    assert "x-correlation-id" in err_res.headers
    assert err_res.json() == {"detail": "Internal server error."}
    assert "super_secret_value" not in err_res.text
    assert "RuntimeError" not in err_res.text
