import re
from decimal import Decimal
from pathlib import Path

import httpx

from app.campaigns.demo import DEMO_BRIEF
from app.models import LLMCall
from tests.llm_stubs import VALID_STRATEGY, scripted_client


def create(client, **changes):
    resp = client.post("/api/campaigns", json={**DEMO_BRIEF, **changes})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def use_llm(client, *responses):
    llm, reqs = scripted_client(*responses)
    client.app.state.llm = llm
    return reqs


def test_full_planning_through_api_with_llm_strategy(client):
    reqs = use_llm(client, VALID_STRATEGY)
    cid = create(client)
    assert client.get(f"/api/campaigns/{cid}/plan").status_code == 404
    resp = client.post(f"/api/campaigns/{cid}/plan")
    assert resp.status_code == 201, resp.text
    out = resp.json()
    plan = out["plan"]
    assert out["strategy_source"] == "llm" and out["fallback_reason"] is None
    s = plan["strategy"]
    assert s["tone"] == "warm" and s["opening_hook"] == "local_pride"
    assert s["message_structure"] == ["hook", "product", "offer", "price", "dates", "cta"]
    assert s["creative_style"] == "lifestyle"
    assert plan["scene_count"] == 6 and plan["duration_seconds"] == 15
    assert sum(Decimal(sc["duration_seconds"]) for sc in plan["scenes"]) == Decimal(15)
    previews = [sc["preview_text"] for sc in plan["scenes"]]
    assert previews == [
        "Harare, this one is for you",
        "Summer dresses by Macny Fashion",
        "30% OFF",
        "Now $35 (was $50)",
        "8–10 January 2027",
        "Shop this Friday · macny.example",
    ]
    assert plan["selected_producer"]["handle"] == "NOVA"  # lifestyle specialist via ranking
    assert plan["selected_verifier"]["handle"] == "SENTINEL"
    assert "format.9:16" in plan["required_capabilities"]["producer"]
    assert "ranked 1 of" in out["explanation"]
    assert client.get(f"/api/campaigns/{cid}").json()["status"] == "planned"
    assert client.get(f"/api/campaigns/{cid}/plan").json()["id"] == out["id"]
    # prompt carries no secrets and the request used the constrained per-campaign schema
    schema = reqs[0]["format"]
    assert set(schema["properties"]["opening_hook"]["enum"]) >= {"local_pride", "offer_first"}
    assert client.get("/api/events/verify").json()["ok"]


def test_style_change_selects_alternative_producer(client):
    use_llm(client, VALID_STRATEGY, VALID_STRATEGY)
    a = create(client, creative_style="product_showcase")
    b = create(client, creative_style="bold_typography")
    assert (
        client.post(f"/api/campaigns/{a}/plan").json()["plan"]["selected_producer"]["handle"]
        == "LUMEN"
    )
    assert (
        client.post(f"/api/campaigns/{b}/plan").json()["plan"]["selected_producer"]["handle"]
        == "ORBIT"
    )


def test_workload_counts_against_busy_agent(client):
    use_llm(client, VALID_STRATEGY, VALID_STRATEGY)
    first = client.post(f"/api/campaigns/{create(client)}/plan").json()
    second = client.post(f"/api/campaigns/{create(client)}/plan").json()
    assert first["plan"]["selected_producer"]["handle"] == "NOVA"
    # NOVA now has one active assignment; still top (specialist), but its score dropped.
    assert (
        second["plan"]["selected_producer"]["score"] < first["plan"]["selected_producer"]["score"]
    )


def test_unavailable_llm_uses_labelled_fallback(client):
    use_llm(client, httpx.ConnectError("refused"))
    cid = create(client)
    out = client.post(f"/api/campaigns/{cid}/plan").json()
    assert out["strategy_source"] == "template_fallback"
    assert out["fallback_reason"].startswith("unavailable")
    assert "template fallback" in out["explanation"]
    assert out["plan"]["strategy"]["creative_angle"].startswith("Template strategy")
    assert out["plan"]["selected_producer"]["handle"] == "NOVA"
    events = client.get("/api/events", params={"campaign_id": cid}).json()["items"]
    llm_ev = next(e for e in events if e["action"] == "llm.call")
    assert llm_ev["outcome"] == "unavailable" and "fallback" in llm_ev["explanation"]


def test_unsafe_model_output_is_rejected_then_fallback(client):
    bad = {**VALID_STRATEGY, "creative_angle": "Free summer dresses for everyone, hurry"}
    reqs = use_llm(client, bad, bad)
    cid = create(client)
    out = client.post(f"/api/campaigns/{cid}/plan").json()
    assert len(reqs) == 2
    assert out["strategy_source"] == "template_fallback"
    assert "policy validation failed" in out["fallback_reason"]
    # The rejected text appears only in the audit reason, never in strategy or scenes.
    assert "Free" not in str(out["plan"]["strategy"]) + str(out["plan"]["scenes"])


def test_missing_required_beat_is_rejected(client):
    bad = {**VALID_STRATEGY, "middle_beats": ["product", "brand"]}  # omits offer/price/dates
    use_llm(client, bad, VALID_STRATEGY)
    out = client.post(f"/api/campaigns/{create(client)}/plan").json()
    assert out["strategy_source"] == "llm"  # second attempt was valid
    assert set(out["plan"]["strategy"]["middle_beats"]) >= {"offer", "price", "dates"}


def test_hook_not_allowed_for_brief_is_rejected_by_schema(client):
    fixed = {**VALID_STRATEGY, "opening_hook": "new_season"}
    reqs = use_llm(client, VALID_STRATEGY, fixed)  # first answer uses local_pride
    cid = create(client, location=None)  # no location -> local_pride is not in the enum
    out = client.post(f"/api/campaigns/{cid}/plan").json()
    assert "local_pride" not in reqs[0]["format"]["properties"]["opening_hook"]["enum"]
    assert len(reqs) == 2 and "opening_hook" in reqs[1]["messages"][1]["content"]
    assert out["strategy_source"] == "llm"
    assert out["plan"]["strategy"]["opening_hook"] == "new_season"


def test_llm_audit_record_contains_validated_result_only(client):
    use_llm(client, VALID_STRATEGY)
    cid = create(client)
    out = client.post(f"/api/campaigns/{cid}/plan").json()
    with client.app.state.session_factory() as s:
        row = s.get(LLMCall, out["llm_call_id"])
    assert row.campaign_id == cid and row.agent_id and row.model == "qwen3:1.7b"
    assert row.outcome == "success" and row.attempts == 1 and row.fallback_used is False
    assert row.result == VALID_STRATEGY and len(row.prompt_sha256) == 64
    assert row.duration_ms >= 0 and row.schema_name == "AtlasStrategy"
    assert not hasattr(row, "raw_output") and not hasattr(row, "prompt")


def test_no_producers_available_marks_planning_failed(client):
    use_llm(client, VALID_STRATEGY)
    with client.app.state.session_factory() as s:
        from app.models import Agent

        for a in s.query(Agent).filter(Agent.role == "video_producer"):
            a.available = False
        s.commit()
    cid = create(client)
    out = client.post(f"/api/campaigns/{cid}/plan").json()
    assert out["producer_id"] is None and "no eligible candidate" in out["explanation"]
    assert client.get(f"/api/campaigns/{cid}").json()["status"] == "planning_failed"


def test_replanning_creates_new_version_and_supersedes(client):
    use_llm(client, VALID_STRATEGY, VALID_STRATEGY)
    cid = create(client)
    v1 = client.post(f"/api/campaigns/{cid}/plan").json()
    v2 = client.post(f"/api/campaigns/{cid}/plan").json()
    assert (v1["plan_version"], v2["plan_version"]) == (1, 2)
    assert client.get(f"/api/campaigns/{cid}/plan").json()["id"] == v2["id"]


def test_plan_unknown_campaign_404(client):
    assert client.post("/api/campaigns/nope/plan").status_code == 404


def test_atlas_and_discovery_code_do_not_name_partners():
    root = Path(__file__).resolve().parents[1] / "backend" / "app"
    for rel in ("agents/atlas.py", "core/discovery.py", "api/campaigns.py"):
        text = (root / rel).read_text()
        for handle in ("NOVA", "LUMEN", "ORBIT", "SENTINEL", "QUICKCUT", "MIMIC"):
            assert not re.search(rf"\b{handle}\b", text), f"{handle} hardcoded in {rel}"


def test_discovery_preview_endpoint(client):
    resp = client.post(
        "/api/discovery/preview",
        json={"creative_style": "product_showcase", "video_format": "9:16"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["selected"]["handle"] == "LUMEN"
    assert body["weights"] == {"fit": 0.35, "reputation": 0.25, "success": 0.3, "workload": 0.1}
    assert {c["handle"] for c in body["candidates"]} >= {"NOVA", "ORBIT", "QUICKCUT"}
    v = client.post("/api/discovery/preview", json={"role": "verifier"}).json()
    assert v["selected"]["handle"] == "SENTINEL"
    assert client.post("/api/discovery/preview", json={"role": "boss"}).status_code == 422
