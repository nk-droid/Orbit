from fastapi.testclient import TestClient

from orbit.main import app

client = TestClient(app)


def test_health():
    assert client.get("/api/health").json() == {"status": "ok", "app": "orbit"}
