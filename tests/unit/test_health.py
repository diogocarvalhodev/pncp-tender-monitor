import pytest
from fastapi.testclient import TestClient

from app.api.main import app


def test_health(monkeypatch: pytest.MonkeyPatch) -> None:
    # Nothing listens there: health must not query the database.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://demo:demo_password@127.0.0.1:1/pncp")
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
