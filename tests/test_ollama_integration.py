"""Real local inference (qwen3:1.7b via Ollama). Run explicitly: pytest -m llm -s

This test FAILS (does not skip) if Ollama is unreachable, so it cannot be miscounted as passed.
"""

import json
import os
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.campaigns.demo import DEMO_BRIEF
from app.config import Settings
from app.main import create_app
from app.models import LLMCall

pytestmark = pytest.mark.llm


def test_real_ollama_plans_macny_fashion_campaign(tmp_path):
    settings = Settings(data_dir=tmp_path / "data")  # default localhost:11434, qwen3:1.7b
    with TestClient(create_app(settings)) as client:
        client.app.state.today = lambda: date(2026, 12, 27)
        assert client.get("/health").json()["ollama"] == "ok", "Ollama must be running"
        cid = client.post("/api/campaigns", json=DEMO_BRIEF).json()["id"]
        resp = client.post(f"/api/campaigns/{cid}/plan")
        assert resp.status_code == 201, resp.text
        out = resp.json()
        with client.app.state.session_factory() as s:
            call = s.get(LLMCall, out["llm_call_id"])
            record = {
                "outcome": call.outcome,
                "attempts": call.attempts,
                "duration_ms": call.duration_ms,
                "fallback_used": call.fallback_used,
                "validation_errors": call.validation_errors,
                "result": call.result,
            }
        report = {"llm_call": record, "plan": out}
        dest = os.environ.get("MACNY_LLM_REPORT")
        if dest:
            with open(dest, "w") as fh:
                json.dump(report, fh, indent=2, ensure_ascii=False)
        print(json.dumps(record, indent=2, ensure_ascii=False))

    # The real model must have produced the strategy (no fallback) ...
    assert record["outcome"] == "success" and record["fallback_used"] is False, record
    assert out["strategy_source"] == "llm"
    # ... and the facts in the plan are exactly the approved facts.
    previews = " | ".join(sc["preview_text"] for sc in out["plan"]["scenes"])
    assert "30% OFF" in previews and "Now $35 (was $50)" in previews
    assert "8–10 January 2027" in previews
    assert sum(Decimal(sc["duration_seconds"]) for sc in out["plan"]["scenes"]) == 15
