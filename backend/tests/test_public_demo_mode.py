"""Focused tests verifying PUBLIC_DEMO_MODE blocks mutations while keeping reads open."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.core.database import Base, get_db
from backend.app.main import create_app


def _make_client():
    engine = create_engine(
        "sqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    app = create_app()

    def _override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    return TestClient(app)


def test_public_demo_mode_blocks_writes_and_allows_reads(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "true")
    client = _make_client()

    # Health and read-only endpoints remain accessible
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 200
    assert client.get("/api/v1/incidents").status_code == 200
    assert client.get("/api/v1/dashboard/summary").status_code == 200
    assert client.get("/api/v1/lineage/graph").status_code == 200

    # All mutating requests are rejected server-side with 403
    r_create = client.post(
        "/api/v1/incidents",
        json={"title": "Blocked", "source_pipeline": "online_retail_ii"},
    )
    assert r_create.status_code == 403
    assert "public demo mode" in r_create.json()["detail"].lower()

    assert client.patch("/api/v1/incidents/fake", json={"title": "Nope"}).status_code == 403
    assert client.put("/api/v1/incidents/fake", json={"title": "Nope"}).status_code == 403
    assert client.delete("/api/v1/incidents/fake").status_code == 403
    assert client.post("/api/v1/incidents/fake/investigate", json={}).status_code == 403


def test_normal_mode_allows_writes(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "false")
    client = _make_client()
    r = client.post(
        "/api/v1/incidents",
        json={"title": "Allowed locally", "source_pipeline": "online_retail_ii"},
    )
    assert r.status_code == 201
