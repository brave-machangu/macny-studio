import json

from app.core.bus import MessageBus, build_envelope


def test_app_starts_and_health_reports(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["database"] == "ok" and body["agents"] == 10
    assert body["ollama"] == "unreachable"  # tests point at a closed port on purpose
    assert isinstance(body["ffmpeg"], bool) and isinstance(body["tesseract"], bool)


def test_list_agents(client):
    resp = client.get("/api/agents")
    assert resp.status_code == 200
    agents = resp.json()
    assert len(agents) == 10
    # legitimate agents first (alphabetical), synthetic test agents after
    assert [a["handle"] for a in agents[:5]] == ["ATLAS", "LUMEN", "NOVA", "ORBIT", "SENTINEL"]
    assert all(a["is_test_agent"] for a in agents[5:])
    nova = next(a for a in agents if a["handle"] == "NOVA")
    assert nova["owner"]["name"].startswith("Nova Motion Labs")
    assert "video.render" in nova["capabilities"] and "artifact:write" in nova["permissions"]
    assert nova["reputation"] == 50.0 and nova["available"] is True


def test_list_agents_filters(client):
    primary = client.get("/api/agents", params={"include_test": False}).json()
    assert {a["handle"] for a in primary} == {"ATLAS", "LUMEN", "NOVA", "ORBIT", "SENTINEL"}
    render = client.get("/api/agents", params={"capability": "video.render"}).json()
    assert {a["handle"] for a in render} == {"NOVA", "LUMEN", "ORBIT", "MIMIC", "QUICKCUT"}


def test_get_agent_by_id_and_handle(client):
    nova = client.get("/api/agents/nova").json()
    assert nova["handle"] == "NOVA"
    assert client.get(f"/api/agents/{nova['id']}").json()["id"] == nova["id"]


def test_unknown_agent_returns_structured_404(client):
    resp = client.get("/api/agents/does-not-exist")
    assert resp.status_code == 404
    body = resp.json()
    assert body["status"] == 404 and body["title"] == "Not Found"
    assert "not found" in body["detail"]


def test_validation_error_is_structured(client):
    resp = client.get("/api/events", params={"limit": 0})
    assert resp.status_code == 422 and resp.json()["type"] == "validation_error"


def test_events_endpoint_and_pagination(client):
    page = client.get("/api/events", params={"limit": 5}).json()
    assert len(page["items"]) == 5 and page["next_after_seq"] == 5
    assert page["items"][0]["action"] == "agent.registered"
    rest = client.get("/api/events", params={"after_seq": 5}).json()
    assert len(rest["items"]) == 5 and rest["next_after_seq"] is None


def test_events_verify_endpoint(client):
    body = client.get("/api/events/verify").json()
    assert body["ok"] is True and body["count"] == 10 and "anchor" in body["limitation"]


def test_no_private_key_material_in_any_response(client, settings):
    app = client.app
    keystore = app.state.keystore
    with app.state.session_factory() as s:
        MessageBus(s).submit(
            build_envelope(keystore, signer="ATLAS", recipient="NOVA", type="task.offer")
        )
    pem_bodies = [p.read_text() for p in settings.keys_dir.glob("*.pem")]
    secrets = [
        line for pem in pem_bodies for line in pem.splitlines() if line and "-----" not in line
    ]
    assert secrets
    paths = [
        "/health",
        "/api/agents",
        "/api/agents/NOVA",
        "/api/events",
        "/api/events/verify",
        "/openapi.json",
    ]
    for path in paths:
        text = client.get(path).text
        assert "PRIVATE KEY" not in text
        assert not any(secret in text for secret in secrets), path
    agent = client.get("/api/agents/ATLAS").json()
    assert not any("private" in key.lower() for key in agent)
    assert "private" not in json.dumps(client.get("/openapi.json").json()).lower()


def test_unhandled_error_is_structured_and_leaks_nothing(settings):
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app(settings)

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("secret internal detail")

    with TestClient(app, raise_server_exceptions=False) as c:
        resp = c.get("/boom")
    assert resp.status_code == 500
    assert resp.json()["title"] == "Internal server error"
    assert "secret internal detail" not in resp.text
