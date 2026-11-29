from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app


def test_health_without_external_credentials():
    with patch.dict("os.environ", {"RAILWAY_GIT_COMMIT_SHA": "test-revision"}, clear=True):
        response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "revision": "test-revision"}
