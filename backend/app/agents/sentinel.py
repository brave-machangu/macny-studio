"""SENTINEL: independent verification agent.

SENTINEL never trusts the producer's own claims. From an accepted, signed ``artifact.submit``
it independently loads the locked campaign facts, the approved plan, the producer's registry
identity and the actual file, then checks integrity, identity, technical properties and the
visible commercial facts (ffprobe + FFmpeg frames + Tesseract OCR). The manifest is used only
as a *hint* for where text boxes may be; sampling positions come from the approved plan and the
real duration. The verdict is stored with its evidence and sent as a signed ``verdict.issue``.
"""

import asyncio
import json
import shutil
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.campaigns.service import facts_of
from app.core import eventlog, policy
from app.core.bus import MessageBus, build_envelope
from app.core.canonical import canonical_json, sha256_hex
from app.core.timing import Stopwatch
from app.models import (
    Agent,
    Artifact,
    Campaign,
    CampaignPlan,
    Message,
    Verification,
    VerificationJob,
    utc_now_iso,
)
from app.production.pipeline import file_sha256
from app.render import ffmpeg
from app.render.ocr import LIGHT_VARIANTS, Region, ocr_frame
from app.verification.factcheck import FrameReading, decide, evaluate
from app.verification.policy import VerificationPolicy
from app.verification.sampling import plan_samples

OCR_PARALLELISM = 4
LIMITATION = (
    "Sampled-frame verification: only the listed frames were inspected, not every frame. "
    "Text shown briefly between samples could be missed."
)


class VerificationUnauthorized(PermissionError):
    pass


def _chk(name: str, expected, actual) -> dict:
    return {"check": name, "expected": expected, "actual": actual, "ok": expected == actual}


def _tool_available(binary: str) -> bool:
    return shutil.which(binary) is not None or Path(binary).is_file()


class Sentinel:
    def __init__(self, state, agent: Agent) -> None:
        self.state = state
        self.agent = agent
        self.settings = state.settings
        self.policy = VerificationPolicy.from_settings(state.settings)

    # -- authorisation (fail closed) -------------------------------------------------------
    def authorize(
        self, msg: Message | None, artifact: Artifact, plan: CampaignPlan, producer: Agent
    ) -> None:
        me = self.agent
        problems = []
        if msg is None or not msg.accepted or msg.type != "artifact.submit":
            problems.append("no accepted artifact.submit message")
        elif msg.recipient != me.handle:
            problems.append("submission was addressed to a different verifier")
        elif msg.sender_id != artifact.producer_id:
            problems.append("submission sender is not the artifact's producer")
        if plan.verifier_id != me.id:
            problems.append("not the verifier selected for this campaign")
        if me.id == producer.id:
            problems.append("an agent may not verify its own work")
        if me.owner_id == producer.owner_id:
            problems.append("verifier shares an owner with the producer")
        for scope in ("verdict:write", "artifact:read"):
            if policy.check(me, scope) is not None:
                problems.append(f"verifier lacks {scope} or is suspended")
        if problems:
            raise VerificationUnauthorized("; ".join(problems))

    # -- main entry ------------------------------------------------------------------------
    async def verify(
        self, s: Session, job: VerificationJob, cancel: asyncio.Event
    ) -> tuple[Verification, bool]:
        """Returns (verification, cached). Cached means the same bytes were already verified
        under the same policy; no new verdict or reputation effect is produced."""
        st = self.settings
        msg = s.get(Message, job.submission_message_id)
        artifact = s.get(Artifact, job.artifact_id)
        campaign = s.get(Campaign, artifact.campaign_id)
        plan = s.get(CampaignPlan, artifact.plan_id)
        producer = s.get(Agent, artifact.producer_id)
        self.authorize(msg, artifact, plan, producer)

        watch = Stopwatch()
        path = st.data_dir / artifact.file_path
        actual_sha = file_sha256(path) if path.is_file() else None
        cached = s.execute(
            select(Verification).where(
                Verification.artifact_id == artifact.id,
                Verification.artifact_sha256 == actual_sha,
                Verification.policy_hash == self.policy.hash,
            )
        ).scalar_one_or_none()
        if cached is not None:
            return cached, True

        payload = msg.payload
        mpath = st.data_dir / artifact.manifest_path
        manifest_bytes = mpath.read_bytes() if mpath.is_file() else b""
        manifest_sha = sha256_hex(manifest_bytes) if manifest_bytes else None
        facts = facts_of(campaign)
        integrity = [
            _chk("file_present", True, path.is_file()),
            _chk("file_sha256_equals_signed_submission", payload.get("sha256"), actual_sha),
            _chk("file_sha256_equals_artifact_record", artifact.sha256, actual_sha),
            _chk(
                "manifest_sha256_equals_signed_submission",
                payload.get("manifest_sha256"),
                manifest_sha,
            ),
            _chk("campaign_facts_sha256", campaign.facts_sha256, facts.sha256()),
            _chk(
                "plan_built_for_these_facts", campaign.facts_sha256, plan.plan.get("facts_sha256")
            ),
        ]
        manifest = json.loads(manifest_bytes) if manifest_bytes else {}
        mprod, mcamp = manifest.get("producer", {}), manifest.get("campaign", {})
        identity = [
            _chk("manifest_producer_id", producer.id, mprod.get("agent_id")),
            _chk(
                "manifest_producer_key_fingerprint",
                producer.key_fingerprint,
                mprod.get("key_fingerprint"),
            ),
            _chk("manifest_campaign_id", campaign.id, mcamp.get("id")),
            _chk("manifest_facts_sha256", campaign.facts_sha256, mcamp.get("facts_sha256")),
            _chk(
                "producer_may_write_artifacts",
                True,
                policy.check(producer, "artifact:write") is None,
            ),
        ]
        watch.lap("integrity_identity")

        missing = [
            b
            for b in (st.ffmpeg_binary, st.ffprobe_binary, st.tesseract_binary)
            if not _tool_available(b)
        ]
        dependency_error = (
            f"verification tools unavailable: {', '.join(missing)}" if missing else None
        )
        technical, probe = [], None
        w, h = st.frame_size(campaign.video_format)
        if path.is_file() and not dependency_error:
            try:
                probe = await ffmpeg.probe(path, st.ffprobe_binary)
            except (ffmpeg.ProcessFailed, ValueError, KeyError, StopIteration) as exc:
                technical.append(
                    _chk(
                        "readable_video",
                        "ffprobe can read it",
                        f"unreadable ({type(exc).__name__})",
                    )
                )
            if probe is not None:
                tol = self.policy.duration_tolerance_seconds
                technical += [
                    _chk("readable_video", True, True),
                    _chk("codec", "h264", probe.codec),
                    _chk("pix_fmt", "yuv420p", probe.pix_fmt),
                    _chk("resolution", f"{w}x{h}", f"{probe.width}x{probe.height}"),
                    _chk("fps", float(st.render_fps), probe.fps),
                    {
                        "check": "duration_seconds",
                        "expected": float(campaign.duration_seconds),
                        "actual": probe.duration,
                        "ok": abs(probe.duration - campaign.duration_seconds) <= tol,
                    },
                    _chk("faststart", True, await ffmpeg.is_faststart(path)),
                    _chk(
                        "decodes_without_errors",
                        None,
                        await ffmpeg.decode_errors(path, st.ffmpeg_binary, cancel),
                    ),
                    _chk(
                        "scene_structure",
                        [sc["beat"] for sc in plan.plan["scenes"]],
                        [sc.get("beat") for sc in manifest.get("scenes", [])],
                    ),
                ]
        watch.lap("technical")
        self._check_cancel(cancel)

        facts_eval, samples = None, []
        provable = [c for c in integrity + identity + technical if not c["ok"]]
        if not provable and not dependency_error and probe is not None:
            samples = plan_samples(
                plan.plan,
                probe.duration,
                probe.fps,
                per_scene=self.policy.samples_per_scene,
                coverage_interval=self.policy.coverage_interval_seconds,
            )
            readings = await self._read_frames(
                path, samples, manifest, (w, h), job.id, cancel, watch
            )
            facts_eval = evaluate(facts, plan.plan, readings, self.policy.thresholds)
            watch.lap("ocr_and_facts")
        decision = decide(
            integrity=integrity,
            identity=identity,
            technical=technical,
            facts_eval=facts_eval,
            dependency_error=dependency_error,
        )
        self._check_cancel(cancel)
        return self._persist(
            s,
            job,
            artifact,
            campaign,
            plan,
            producer,
            msg,
            actual_sha,
            manifest_sha,
            integrity,
            identity,
            technical,
            facts_eval,
            samples,
            probe,
            decision,
            watch,
        ), False

    # -- helpers ---------------------------------------------------------------------------
    @staticmethod
    def _check_cancel(cancel: asyncio.Event) -> None:
        if cancel.is_set():
            raise ffmpeg.ProcessCancelled()

    async def _read_frames(self, path, samples, manifest, size, job_id, cancel, watch):
        st = self.settings
        work = st.data_dir / "verify_tmp" / job_id
        try:
            frames = await ffmpeg.extract_frames(
                path,
                [x.timestamp for x in samples],
                work / "frames",
                st.ffmpeg_binary,
                parallel=OCR_PARALLELISM,
                cancel=cancel,
            )
            watch.lap("frame_extraction")
            hints = {sc.get("index"): sc.get("texts", []) for sc in manifest.get("scenes", [])}
            gate = asyncio.Semaphore(OCR_PARALLELISM)

            async def read(i, sample, frame) -> FrameReading:
                async with gate:
                    self._check_cancel(cancel)
                    regions = []
                    if sample.full:  # manifest boxes are only hints; pixels decide
                        for t in hints.get(sample.scene_index, []):
                            box = t.get("box")
                            if isinstance(box, list) and len(box) == 4:
                                regions.append(
                                    Region(*[int(v) for v in box], label=t.get("role", ""))
                                )
                    results = await ocr_frame(
                        frame,
                        work / f"f{i}",
                        st.tesseract_binary,
                        regions,
                        st.ffmpeg_binary,
                        size,
                        None if sample.full else LIGHT_VARIANTS,
                    )
                    return FrameReading(sample.timestamp, sample.kind, sample.scene_index, results)

            return list(
                await asyncio.gather(
                    *(
                        read(i, smp, fr)
                        for i, (smp, fr) in enumerate(zip(samples, frames, strict=True))
                    )
                )
            )
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _persist(
        self,
        s,
        job,
        artifact,
        campaign,
        plan,
        producer,
        msg,
        actual_sha,
        manifest_sha,
        integrity,
        identity,
        technical,
        facts_eval,
        samples,
        probe,
        decision,
        watch,
    ):
        timings = watch.as_dict()
        record = {
            "campaign_id": campaign.id,
            "artifact": {"id": artifact.id, "sha256": actual_sha, "manifest_sha256": manifest_sha},
            "producer": {
                "agent_id": producer.id,
                "handle": producer.handle,
                "key_fingerprint": producer.key_fingerprint,
            },
            "verifier": {
                "agent_id": self.agent.id,
                "handle": self.agent.handle,
                "key_fingerprint": self.agent.key_fingerprint,
            },
            "submission_message_id": msg.row_id,
            "checks": {"integrity": integrity, "identity": identity, "technical": technical},
            "expected_facts": {k: v for k, v in facts_of(campaign).placeholders().items()},
            "facts": facts_eval,
            "ocr_min_confidence": facts_eval["ocr_min_confidence"] if facts_eval else None,
            "sampling": {
                "source": "approved plan timeline + actual duration (manifest not used)",
                "timestamps": [x.timestamp for x in samples],
                "scene_samples": [
                    [x.timestamp, x.scene_index] for x in samples if x.kind == "scene"
                ],
                "coverage_samples": [x.timestamp for x in samples if x.kind == "coverage"],
                "frames_inspected": len(samples),
                "video_frames": probe.frames if probe else None,
                "complete_coverage": False,
                "limitation": LIMITATION,
            },
            "verdict": decision.verdict,
            "category": decision.category,
            "reasons": decision.reasons,
            "explanation": self._explain(decision, samples, facts_eval),
            "policy": {
                "version": self.policy.version,
                "hash": self.policy.hash,
                **self.policy.as_dict(),
            },
            "timings_ms": timings,
            "created_at": utc_now_iso(),
        }
        record_sha = sha256_hex(canonical_json(record))
        row = Verification(
            campaign_id=campaign.id,
            artifact_ref=f"artifact:{artifact.id}",
            producer_id=producer.id,
            verifier_id=self.agent.id,
            verdict=decision.verdict,
            findings=[{"reason": r} for r in decision.reasons],
            artifact_id=artifact.id,
            artifact_sha256=actual_sha,
            manifest_sha256=manifest_sha,
            policy_hash=self.policy.hash,
            category=decision.category,
            explanation=record["explanation"],
            record=record,
            record_sha256=record_sha,
            ocr_min_confidence=record["ocr_min_confidence"],
            submission_message_id=msg.row_id,
            consequences_applied=False,
            duration_ms=int(timings["total"]),
        )
        s.add(row)
        s.flush()
        self._fact_events(s, self.agent.handle, campaign.id, row.id, facts_eval)
        planner = s.get(Agent, plan.planner_id)
        env = build_envelope(
            self.state.keystore,
            signer=self.agent.handle,
            recipient=planner.handle,
            type="verdict.issue",
            campaign_id=campaign.id,
            payload={"verification_id": row.id, "record_sha256": record_sha, **record},
        )
        res = MessageBus(s, max_skew_seconds=self.settings.message_max_skew_seconds).submit(env)
        if not res.accepted:
            raise RuntimeError(f"verdict message rejected: {res.reason}")
        row.verdict_message_id = res.message_row_id
        eventlog.append(
            s,
            actor=self.agent.handle,
            action="verification.completed",
            outcome=decision.verdict,
            explanation=record["explanation"][:900],
            evidence_refs=[
                f"verification:{row.id}",
                f"artifact:{artifact.id}",
                f"message:{res.message_row_id}",
            ],
            campaign_id=campaign.id,
            data={
                "duration_ms": timings.get("total"),
                "verdict": decision.verdict,
                "category": decision.category,
                "frames_inspected": len(samples),
                "ocr_min_confidence": record["ocr_min_confidence"],
            },
        )
        s.commit()
        return row

    @staticmethod
    def _fact_events(s, actor: str, campaign_id: str, vid: str, facts_eval: dict | None) -> None:
        """One event per required fact, from the real OCR evaluation (real progress n of m)."""
        required = (facts_eval or {}).get("required", {})
        for i, (key, f) in enumerate(sorted(required.items()), start=1):
            eventlog.append(
                s,
                actor=actor,
                action="verification.fact_checked",
                outcome=f["status"],
                explanation=f"{key} '{f['expected']}': {f['status']}"
                + (f" (OCR confidence {f['confidence']})" if f["confidence"] is not None else ""),
                evidence_refs=[f"verification:{vid}"],
                campaign_id=campaign_id,
                data={
                    "fact": key,
                    "expected": f["expected"],
                    "status": f["status"],
                    "confidence": f["confidence"],
                    "progress": {"done": i, "total": len(required), "unit": "required facts"},
                },
            )

    @staticmethod
    def _explain(decision, samples, facts_eval) -> str:
        head = {"pass": "PASS", "fail": "FAIL", "needs_review": "NEEDS REVIEW"}[decision.verdict]
        text = f"{head} ({decision.category}): " + "; ".join(decision.reasons[:6])
        if samples:
            text += (
                f". Inspected {len(samples)} sampled frames (not every frame); lowest "
                f"required-fact OCR confidence {facts_eval['ocr_min_confidence']}."
            )
        return text
