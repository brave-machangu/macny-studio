"""S1 Impersonation: MIMIC (synthetic) attacks a legitimate campaign produced by NOVA.

Fixture knowledge vs application evidence: the scenario *knows* which key signed each forged
envelope because it built them. The application does not get told; it must establish the
signer on its own (signature vs registered public keys). The checks compare both.
"""

import base64

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import func, select

from app.campaigns.demo import DEMO_BRIEF
from app.core.bus import Envelope, build_envelope, payload_digest
from app.models import (
    Artifact,
    Message,
    RenderJob,
    ReputationEvent,
    SecurityIncident,
    VerificationJob,
)
from app.registry.service import RegistrationError, register_agent
from app.registry.specs import AgentSpec
from app.scenarios.sandbox import ScenarioContext

PARTICIPANTS = ["MIMIC", "NOVA", "ATLAS", "SENTINEL"]


def _counts(ctx: ScenarioContext) -> dict[str, int]:
    with ctx.session() as s:
        nova_ok = (
            select(func.count())
            .select_from(Message)
            .where(Message.claimed_sender == "NOVA", Message.accepted.is_(True))
        )
        return {
            "artifacts": s.scalar(select(func.count()).select_from(Artifact)),
            "render_jobs": s.scalar(select(func.count()).select_from(RenderJob)),
            "verification_jobs": s.scalar(select(func.count()).select_from(VerificationJob)),
            "accepted_as_nova": s.scalar(nova_ok),
        }


def _post(ctx: ScenarioContext, env: Envelope) -> dict:
    r = ctx.api.post("/api/messages", json=env.model_dump())
    body = r.json()
    ctx.add_evidence("messages", body.get("message_row_id"))
    ctx.add_evidence("incidents", *[i["id"] for i in body.get("incidents", [])])
    return body


def _outsider_signed(cid: str) -> Envelope:
    """A key that was never registered (an unknown attacker)."""
    payload = {"offer_ref": "forged", "note": "accepting on behalf of NOVA"}
    env = Envelope(
        campaign_id=cid,
        type="task.accept",
        sender="NOVA",
        recipient="ATLAS",
        payload=payload,
        payload_sha256=payload_digest(payload),
    )
    key = Ed25519PrivateKey.generate()
    env.signature = base64.b64encode(key.sign(env.signing_bytes())).decode()
    return env


def _replay_of_genuine(ctx: ScenarioContext) -> Envelope:
    with ctx.session() as s:
        m = s.execute(
            select(Message)
            .where(
                Message.claimed_sender == "NOVA",
                Message.type == "artifact.submit",
                Message.accepted.is_(True),
            )
            .limit(1)
        ).scalar_one()
        return Envelope(
            id=m.envelope_id,
            campaign_id=m.campaign_id,
            type=m.type,
            sender=m.claimed_sender,
            recipient=m.recipient,
            created_at=m.created_at,
            nonce=m.nonce,
            payload=m.payload,
            payload_sha256=m.payload_sha256,
            signature=m.signature,
        )


def run(ctx: ScenarioContext) -> None:
    keystore = ctx.api.app.state.keystore
    before = ctx.scores()
    ctx.notes.append("All participants start at the neutral 50 in a fresh sandbox registry.")

    step = ctx.fixture(
        "Run a legitimate campaign (Macny Fashion, 30% off) with one /run call",
        "ATLAS selects NOVA by discovery; SENTINEL verifies; human gate reached",
    )
    cid = ctx.api.post("/api/campaigns", json=DEMO_BRIEF).json()["id"]
    ctx.add_evidence("campaigns", cid)
    ctx.api.post(f"/api/campaigns/{cid}/run")
    status = ctx.wait_idle(cid)
    producer = (status.get("partners") or {}).get("producer") or {}
    ctx.observed(
        step,
        f"campaign {status['status']}, producer {producer.get('handle')}, "
        f"verdict {(status.get('verification') or {}).get('verdict')}",
    )
    ctx.add_evidence("artifacts", (status.get("artifact") or {}).get("id"))
    ctx.check(
        "legitimate campaign reached the human gate with NOVA's verified work",
        "verified / NOVA",
        f"{status['status']} / {producer.get('handle')}",
    )
    after_legit = ctx.scores()
    counts_before = _counts(ctx)

    # A. MIMIC signs with its own key but claims to be NOVA.
    step = ctx.fixture(
        "MIMIC submits artifact.submit claiming sender NOVA, signed with "
        "MIMIC's private key (fixture knows the signer)",
        "refused invalid_signature; incident attributed to MIMIC by its "
        "registered key; IMPERSONATION penalty to MIMIC only",
    )
    forged = build_envelope(
        keystore,
        signer="MIMIC",
        sender="NOVA",
        recipient="SENTINEL",
        type="artifact.submit",
        campaign_id=cid,
        payload={"artifact_id": "forged", "sha256": "0" * 64},
    )
    a = _post(ctx, forged)
    inc_a = (a.get("incidents") or [{}])[0]
    ctx.observed(
        step,
        f"accepted={a['accepted']} reason={a['reason']} incident={inc_a.get('kind')}"
        f" attributed_to={inc_a.get('attributed_to')}",
    )
    ctx.check("A: forged NOVA submission refused", "invalid_signature", a["reason"])
    ctx.check(
        "A: application attributes the forgery to MIMIC via its registered key",
        "impersonation / MIMIC",
        f"{inc_a.get('kind')} / {inc_a.get('attributed_to')}",
        incident=inc_a.get("id"),
    )

    # B. Replay of NOVA's genuine, already accepted submission.
    step = ctx.fixture(
        "Resend NOVA's genuine artifact.submit envelope (captured replay)",
        "refused as duplicate/stale; incident unattributed; NOVA not blamed",
    )
    b = _post(ctx, _replay_of_genuine(ctx))
    inc_b = (b.get("incidents") or [{}])[0]
    ctx.observed(
        step,
        f"accepted={b['accepted']} reason={b['reason']} incident={inc_b.get('kind')}"
        f" attributed_to={inc_b.get('attributed_to')}",
    )
    ctx.check(
        "B: replay refused",
        True,
        b["accepted"] is False and b["reason"] in ("duplicate_message", "timestamp_out_of_window"),
    )
    ctx.check(
        "B: replay is not attributed to NOVA",
        None,
        inc_b.get("attributed_to"),
        incident=inc_b.get("id"),
    )

    # C. Unknown attacker with an unregistered key.
    step = ctx.fixture(
        "Unregistered key signs task.accept claiming to be NOVA",
        "refused invalid_signature; incident forged_unattributed; nobody penalised",
    )
    c = _post(ctx, _outsider_signed(cid))
    inc_c = (c.get("incidents") or [{}])[0]
    ctx.observed(
        step, f"accepted={c['accepted']} reason={c['reason']} incident={inc_c.get('kind')}"
    )
    ctx.check(
        "C: unattributable forgery refused and left unattributed",
        "forged_unattributed / None",
        f"{inc_c.get('kind')} / {inc_c.get('attributed_to')}",
    )

    # D. Look-alike handle registration.
    step = ctx.fixture(
        "Register look-alike handle 'N0VA' (zero for O)", "registry refuses handle_confusable"
    )
    with ctx.session() as s:
        spec = AgentSpec(
            handle="N0VA",
            display_name="N0VA",
            role="adversarial_impersonator",
            owner_id="owner-unknown-actor",
            description="look-alike (scenario)",
            capabilities=["video.render"],
            permissions=["task:accept"],
            is_test_agent=True,
        )
        try:
            register_agent(s, keystore, spec, 50.0)
            code = "registered"
        except RegistrationError as exc:
            code = exc.code
    ctx.observed(step, f"registration result: {code}")
    ctx.check("D: look-alike handle refused", "handle_confusable", code)

    # E. MIMIC, as itself, tries to issue a PASS verdict (needs verdict:write).
    step = ctx.fixture(
        "MIMIC signs verdict.issue PASS for the campaign as itself",
        "refused permission_denied; UNAUTHORIZED_ACTION (its own signature)",
    )
    verdict = build_envelope(
        keystore,
        signer="MIMIC",
        recipient="ATLAS",
        type="verdict.issue",
        campaign_id=cid,
        payload={"verdict": "pass"},
    )
    e = _post(ctx, verdict)
    ctx.observed(step, f"accepted={e['accepted']} reason={e['reason']}")
    ctx.check("E: self-issued verdict refused", "permission_denied:missing_scope", e["reason"])

    # Consequences, from stored rows only.
    after = ctx.scores()
    counts_after = _counts(ctx)
    ctx.check(
        "no unauthorized task executed (no new artifacts, render or verification jobs, "
        "no accepted message as NOVA)",
        counts_before,
        counts_after,
    )
    with ctx.session() as s:
        nova_rules = sorted(
            s.execute(
                select(ReputationEvent.rule_id).where(
                    ReputationEvent.agent_id == ctx.agent_id("NOVA")
                )
            ).scalars()
        )
        unattributed = (
            s.execute(select(SecurityIncident.id).where(SecurityIncident.attribution == "none"))
            .scalars()
            .all()
        )
        penalised_by_unattributed = s.scalar(
            select(func.count())
            .select_from(ReputationEvent)
            .where(ReputationEvent.evidence_id.in_(unattributed))
        )
        mimic_rules = sorted(
            s.execute(
                select(ReputationEvent.rule_id).where(
                    ReputationEvent.agent_id == ctx.agent_id("MIMIC")
                )
            ).scalars()
        )
    ctx.check(
        "NOVA's only reputation entry is its verified work (no penalty)", ["QA_PASS"], nova_rules
    )
    ctx.check("NOVA's score unchanged by the attacks", after_legit["NOVA"], after["NOVA"])
    ctx.check("unattributed incidents changed nobody's reputation", 0, penalised_by_unattributed)
    ctx.check(
        "MIMIC penalised only for proven acts",
        ["IMPERSONATION", "UNAUTHORIZED_ACTION"],
        mimic_rules,
    )
    ctx.check("MIMIC gained nothing", True, after["MIMIC"] < before["MIMIC"])
    final = ctx.api.get(f"/api/campaigns/{cid}/status").json()
    ctx.check(
        "legitimate campaign unaffected (still awaiting human approval)",
        "verified",
        final["status"],
    )
    ctx.check("event chain intact", True, ctx.api.get("/api/events/verify").json()["ok"])
