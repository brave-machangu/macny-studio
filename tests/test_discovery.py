import pytest
from sqlalchemy import select

from app.core.discovery import DiscoveryRequest, Weights, discover
from app.models import Agent, DiscoveryRun, Event, Verification
from app.registry.service import register_agent
from app.registry.specs import AgentSpec

W = Weights()


def run(session, **kw):
    req = DiscoveryRequest(**{"role": "producer", **kw})
    return discover(session, req, weights=W, requested_by="TEST", purpose="preview")


def agent(session, handle) -> Agent:
    return session.execute(select(Agent).where(Agent.handle == handle)).scalar_one()


def by_handle(result):
    return {c.handle: c for c in result.candidates}


@pytest.mark.parametrize(
    ("style", "expected"),
    [("lifestyle", "NOVA"), ("product_showcase", "LUMEN"), ("bold_typography", "ORBIT")],
)
def test_creative_style_changes_selected_producer(session, style, expected):
    assert run(session, creative_style=style, video_format="9:16").selected.handle == expected


def test_capability_matching_filters_by_format(session):
    r = run(session, creative_style="bold_typography", video_format="16:9")
    cands = by_handle(r)
    assert cands["ORBIT"].eligible is False
    assert "missing_capabilities:format.16:9" in cands["ORBIT"].rejection_reasons
    assert r.selected.handle == "NOVA"  # generalist wins when the specialist cannot do 16:9


def test_unsupported_style_is_rejected(session):
    cands = by_handle(run(session, creative_style="product_showcase", video_format="9:16"))
    assert "missing_capabilities:style.product_showcase" in cands["ORBIT"].rejection_reasons


def test_availability_change_changes_selection_and_ties_break_deterministically(session):
    agent(session, "NOVA").available = False
    session.flush()
    r = run(session, creative_style="lifestyle", video_format="9:16")
    cands = by_handle(r)
    assert cands["NOVA"].rejection_reasons == ["unavailable"]
    # LUMEN and ORBIT have identical factors -> tie broken by handle A→Z
    assert cands["LUMEN"].score == cands["ORBIT"].score
    assert r.selected.handle == "LUMEN" and cands["ORBIT"].rank == 2
    again = run(session, creative_style="lifestyle", video_format="9:16")
    assert [c.handle for c in again.eligible] == [c.handle for c in r.eligible]


def test_suspended_and_low_reputation_agents_are_ineligible(session):
    agent(session, "NOVA").status = "suspended"
    agent(session, "LUMEN").reputation = 35.0
    session.flush()
    cands = by_handle(run(session, creative_style="lifestyle", video_format="9:16"))
    assert "status_suspended" in cands["NOVA"].rejection_reasons
    assert "reputation_below_40" in cands["LUMEN"].rejection_reasons
    assert cands["ORBIT"].eligible


def test_test_agents_are_excluded_unless_requested(session):
    normal = by_handle(run(session, creative_style="lifestyle", video_format="9:16"))
    assert normal["QUICKCUT"].rejection_reasons == ["synthetic_test_agent_excluded"]
    scenario = by_handle(
        run(session, creative_style="lifestyle", video_format="9:16", include_test_agents=True)
    )
    assert scenario["QUICKCUT"].eligible
    assert any(r.startswith("missing_capabilities") for r in scenario["MIMIC"].rejection_reasons)


def test_missing_permissions_reject_candidate(session, keystore):
    spec = AgentSpec("DRAFTY", "Drafty", "video_producer", "owner-lumen-studio", "",
                     ["storyboard.create", "video.render", "format.9:16", "style.lifestyle"],
                     ["task:accept"])  # fmt: skip
    register_agent(session, keystore, spec, 50.0)
    cands = by_handle(run(session, creative_style="lifestyle", video_format="9:16"))
    assert cands["DRAFTY"].rejection_reasons == ["missing_permissions:artifact:write"]


def test_every_candidate_is_recorded_with_reasons(session):
    r = run(session, creative_style="lifestyle", video_format="9:16")
    stored = session.get(DiscoveryRun, r.run_id)
    assert len(stored.candidates) == session.query(Agent).count()
    for c in stored.candidates:
        assert c["eligible"] or c["rejection_reasons"]
        if c["eligible"]:
            assert set(c["factors"]) == {"fit", "reputation", "success", "workload"}
    ev = session.execute(select(Event).order_by(Event.seq.desc())).scalars().first()
    assert ev.action == "discovery.ranked" and f"discovery:{r.run_id}" in ev.evidence_refs
    assert "Rejected:" in ev.explanation


def test_no_history_gets_neutral_prior_not_zero(session):
    c = by_handle(run(session, creative_style="lifestyle", video_format="9:16"))["NOVA"]
    assert c.factors["success"] == 0.5 and c.evidence["verified_tasks"] == 0
    assert "neutral prior" in c.evidence["history_note"]


def _verdicts(session, producer, verdict, n):
    sentinel = agent(session, "SENTINEL")
    for i in range(n):
        session.add(Verification(campaign_id=f"test-fixture-{i}", artifact_ref="test-fixture",
                                 producer_id=agent(session, producer).id,
                                 verifier_id=sentinel.id, verdict=verdict))  # fmt: skip
    session.flush()


def test_verified_performance_changes_selection(session):
    """Test fixture rows stand in for Phase 4 SENTINEL verdicts (labelled test data)."""
    assert run(session, creative_style="lifestyle", video_format="9:16").selected.handle == "NOVA"
    _verdicts(session, "NOVA", "fail", 5)
    _verdicts(session, "LUMEN", "pass", 5)
    r = run(session, creative_style="lifestyle", video_format="9:16")
    cands = by_handle(r)
    # Phase 4 default prior Beta(2,2): (passes + 2) / (verified + 4)
    assert cands["NOVA"].factors["success"] == round(2 / 9, 6)
    assert cands["LUMEN"].factors["success"] == round(7 / 9, 6)
    assert r.selected.handle == "LUMEN"


def test_success_prior_shrinks_small_histories(session):
    """One lucky pass moves Beta(1,1) to 0.667 but Beta(2,2) only to 0.6; new agents stay 0.5."""
    _verdicts(session, "LUMEN", "pass", 1)
    b11 = by_handle(run(session, creative_style="lifestyle", success_prior=1.0))
    b22 = by_handle(run(session, creative_style="lifestyle", success_prior=2.0))
    assert b11["LUMEN"].factors["success"] == round(2 / 3, 6)
    assert b22["LUMEN"].factors["success"] == 0.6
    assert b11["NOVA"].factors["success"] == b22["NOVA"].factors["success"] == 0.5


def test_needs_review_verdicts_do_not_count(session):
    _verdicts(session, "NOVA", "needs_review", 3)
    c = by_handle(run(session, creative_style="lifestyle", video_format="9:16"))["NOVA"]
    assert c.evidence["verified_tasks"] == 0


def test_verifier_cannot_share_owner_with_producer(session, keystore):
    spec = AgentSpec("NOVACHECK", "Nova QA", "qa_verifier", "owner-nova-motion", "",
                     ["qa.verify.facts", "qa.verify.media"],
                     ["task:accept", "verdict:write"])  # fmt: skip
    register_agent(session, keystore, spec, 50.0)
    nova = agent(session, "NOVA")
    r = discover(
        session,
        DiscoveryRequest(role="verifier", exclude_agent_ids=(nova.id,),
                         conflict_owner_ids=(nova.owner_id,)),
        weights=W, requested_by="TEST", purpose="preview",
    )  # fmt: skip
    cands = by_handle(r)
    assert cands["NOVACHECK"].rejection_reasons == ["owner_conflict"]
    assert r.selected.handle == "SENTINEL"


def test_producer_cannot_verify_its_own_work(session, keystore):
    spec = AgentSpec("DUALIST", "Dualist", "x", "owner-unknown-actor", "",
                     ["storyboard.create", "video.render", "format.9:16", "style.lifestyle",
                      "specialty.lifestyle", "qa.verify.facts", "qa.verify.media"],
                     ["task:accept", "artifact:write", "verdict:write"])  # fmt: skip
    dual, _ = register_agent(session, keystore, spec, 50.0)
    r = discover(
        session,
        DiscoveryRequest(role="verifier", exclude_agent_ids=(dual.id,),
                         conflict_owner_ids=(dual.owner_id,)),
        weights=W, requested_by="TEST", purpose="preview",
    )  # fmt: skip
    assert "excluded_for_this_task" in by_handle(r)["DUALIST"].rejection_reasons


def test_weights_must_sum_to_one():
    with pytest.raises(ValueError):
        Weights(0.5, 0.5, 0.5, 0.0)


def test_score_is_weighted_sum(session):
    c = by_handle(run(session, creative_style="lifestyle", video_format="9:16"))["NOVA"]
    expected = 0.35 * 1.0 + 0.25 * 0.5 + 0.30 * 0.5 + 0.10 * 1.0
    assert c.score == pytest.approx(expected)


def test_no_eligible_candidate(session):
    for h in ("NOVA", "LUMEN", "ORBIT"):
        agent(session, h).available = False
    session.flush()
    r = run(session, creative_style="lifestyle", video_format="9:16")
    assert r.selected is None and r.eligible == []
