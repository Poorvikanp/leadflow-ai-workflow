from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.llm import MockLLM


HOT = "I'm the CTO at Acme. Need CRM integration, budget 8 lakh, start next week."


def test_webhook_to_canonical_record_survives_app_restart(tmp_path):
    cfg = Settings(db_path=str(tmp_path / "runtime.sqlite"), webhook_secret="runtime-test-secret")
    client = TestClient(create_app(cfg, MockLLM()))

    assert client.get("/health").status_code == 200
    assert client.get("/docs").status_code == 200
    website = {
        "submission_id": "runtime-web-1",
        "name": "Asha",
        "email": "asha.runtime@example.test",
        "message": HOT,
    }

    assert client.post("/webhook/website", json=website).status_code == 401
    response = client.post(
        "/webhook/website", json=website, headers={"X-Webhook-Secret": "runtime-test-secret"})
    assert response.status_code == 200
    lead_id = response.json()["lead_id"]
    assert client.get("/leads").json()[0]["id"] == lead_id

    duplicate = client.post(
        "/webhook/website", json=website, headers={"X-Webhook-Secret": "runtime-test-secret"})
    assert duplicate.json() == {"outcome": "duplicate_webhook", "lead_id": lead_id}

    instagram = client.post(
        "/webhook/instagram",
        json={
            "message_id": "runtime-ig-1",
            "username": "@asha",
            "full_name": "Asha",
            "email": "ASHA.RUNTIME@example.test",
            "text": "Following up from Instagram.",
        },
        headers={"X-Webhook-Secret": "runtime-test-secret"},
    )
    assert instagram.status_code == 200
    assert instagram.json()["lead_id"] == lead_id
    client.close()

    restarted_client = TestClient(create_app(cfg, MockLLM()))
    persisted = restarted_client.get(f"/leads/{lead_id}").json()
    assert set(persisted["sources"]) == {"website", "instagram"}
    assert persisted["label"] == "Hot"
    assert persisted["messages"][0]["template"] == "hot_booking"
    assert persisted["audit"]
    restarted_client.close()
