"""Production pipeline for one render job.

Message flow over the authenticated bus (each agent signs with its own key):
  coordinator --task.offer--> producer --task.accept|task.decline--> coordinator
  producer --artifact.submit--> verifier
The artifact starts as ``pending_verification``. Nothing here approves it.
"""

import asyncio
import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sqlalchemy.orm import Session

from app.assets_catalog import brand_logos, product_images
from app.campaigns.service import facts_of, transition_if
from app.core import eventlog
from app.core.bus import MessageBus, build_envelope
from app.core.canonical import sha256_hex
from app.core.timing import Stopwatch
from app.models import Agent, Artifact, Campaign, CampaignPlan, RenderJob, utc_now_iso
from app.producers.base import ProducerDeclined, RenderContext
from app.producers.registry import studio_for
from app.render import ffmpeg
from app.render.compiler import EncodeSettings
from app.render.engine import render
from app.render.text import text_box

MANIFEST_VERSION = 1


class RenderValidationError(RuntimeError):
    pass


@dataclass
class JobRuntime:
    cancel: asyncio.Event
    handle: ffmpeg.ProcessHandle


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _send(
    session: Session,
    state,
    *,
    signer: Agent,
    recipient: Agent,
    type: str,
    payload: dict,
    campaign_id: str,
) -> str:
    env = build_envelope(
        state.keystore,
        signer=signer.handle,
        recipient=recipient.handle,
        type=type,
        payload=payload,
        campaign_id=campaign_id,
    )
    result = MessageBus(session, max_skew_seconds=state.settings.message_max_skew_seconds).submit(
        env
    )
    if not result.accepted:
        raise RuntimeError(f"bus rejected {type} from {signer.handle}: {result.reason}")
    return result.message_row_id


def _log(
    session: Session,
    actor: str,
    action: str,
    outcome: str,
    text: str,
    refs: list[str],
    campaign_id: str,
    data: dict | None = None,
) -> None:
    eventlog.append(
        session,
        actor=actor,
        action=action,
        outcome=outcome,
        explanation=text,
        evidence_refs=refs,
        campaign_id=campaign_id,
        data=data,
    )


def _check_cancel(rt: JobRuntime) -> None:
    if rt.cancel.is_set():
        raise ffmpeg.ProcessCancelled()


def _validate_output(
    probe: ffmpeg.ProbeResult, w: int, h: int, fps: int, duration: float, faststart: bool
) -> None:
    problems = []
    if probe.codec != "h264":
        problems.append(f"codec {probe.codec}")
    if probe.pix_fmt != "yuv420p":
        problems.append(f"pix_fmt {probe.pix_fmt}")
    if (probe.width, probe.height) != (w, h):
        problems.append(f"resolution {probe.width}x{probe.height}")
    if abs(probe.fps - fps) > 0.01:
        problems.append(f"fps {probe.fps}")
    if abs(probe.duration - duration) > 1.0 / fps + 0.05:
        problems.append(f"duration {probe.duration}s (expected {duration}s)")
    if not faststart:
        problems.append("moov atom not at the start (faststart missing)")
    if problems:
        raise RenderValidationError("output failed technical checks: " + ", ".join(problems))


async def run_job(state, job_id: str, rt: JobRuntime) -> None:
    settings = state.settings
    work = settings.data_dir / "render_tmp" / job_id
    with state.session_factory() as s:
        job = s.get(RenderJob, job_id)
        campaign = s.get(Campaign, job.campaign_id)
        plan_row = s.get(CampaignPlan, job.plan_id)
        producer = s.get(Agent, plan_row.producer_id)
        verifier = s.get(Agent, plan_row.verifier_id)
        planner = s.get(Agent, plan_row.planner_id)
        cid = campaign.id
        produced: list[Path] = []  # files to remove if the job does not complete
        watch = Stopwatch()  # monotonic stage timings, recorded in the manifest
        try:
            _check_cancel(rt)
            job.status, job.started_at = "running", utc_now_iso()
            _log(
                s,
                producer.handle,
                "render.started",
                "running",
                f"Render job {job_id[:8]} started for {producer.handle}.",
                [f"render_job:{job_id}"],
                cid,
            )
            s.commit()

            # 1. Coordinator offers the task over the signed bus.
            offer_id = _send(
                s,
                state,
                signer=planner,
                recipient=producer,
                type="task.offer",
                campaign_id=cid,
                payload={
                    "role": "producer",
                    "plan_id": plan_row.id,
                    "plan_version": plan_row.plan_version,
                    "facts_sha256": campaign.facts_sha256,
                    "video_format": campaign.video_format,
                    "duration_seconds": campaign.duration_seconds,
                },
            )

            # 2. Producer evaluates the offer with its own rules.
            facts = facts_of(campaign)
            studio = studio_for(producer.handle)
            decline = None
            if studio is None:
                decline = "no production studio implementation for this agent"
            elif campaign.video_format not in studio.FORMATS:
                decline = f"format {campaign.video_format} not supported by this studio"
            elif facts.sha256() != campaign.facts_sha256:
                decline = "campaign facts failed integrity check"
            elif producer.status != "active" or not producer.available:
                decline = "producer is not active and available"
            if decline:
                _send(
                    s,
                    state,
                    signer=producer,
                    recipient=planner,
                    type="task.decline",
                    campaign_id=cid,
                    payload={"offer_message": offer_id, "reason": decline},
                )
                raise ProducerDeclined(decline)
            _send(
                s,
                state,
                signer=producer,
                recipient=planner,
                type="task.accept",
                campaign_id=cid,
                payload={"offer_message": offer_id, "studio": studio.FAMILY},
            )
            watch.lap("handshake")
            _check_cancel(rt)

            # 3. Producer's creative decisions.
            images, issues = product_images(settings.assets_dir, facts.business_name, facts.product)
            logos, logo_issues = brand_logos(settings.assets_dir, facts.business_name)
            w, h = settings.frame_size(campaign.video_format)
            ctx = RenderContext(
                cid,
                facts,
                plan_row.plan,
                plan_row.plan["strategy"]["tone"],
                campaign.brand_colors,
                campaign.video_format,
                campaign.duration_seconds,
                w,
                h,
                settings.render_fps,
                images,
                issues,
                {"quickcut_fault": settings.quickcut_fault, "ffmpeg": settings.ffmpeg_binary},
                logos,
            )
            ctx.asset_issues += [i for i in logo_issues if i not in ctx.asset_issues]
            output = studio.build(ctx)
            watch.lap("creative_decisions")
            decisions = [d.as_dict() for d in output.decisions]
            summary = "; ".join(
                f"{d['decision']}={d['choice']} ({d['reason']})" for d in decisions[:5]
            )
            if output.fallbacks:
                summary += " | FALLBACK: " + "; ".join(f["reason"] for f in output.fallbacks)
            _log(
                s,
                producer.handle,
                "producer.decisions",
                "success",
                summary[:1500],
                [f"render_job:{job_id}", f"plan:{plan_row.id}"],
                cid,
            )
            s.commit()

            # 4. Render (cancellable), into a temporary directory.
            tmp_out = work / "output.mp4"
            encode = EncodeSettings(
                settings.render_preset, settings.render_crf, settings.render_threads
            )
            outcome = await render(
                output.storyboard,
                tmp_out,
                work,
                encode=encode,
                ffmpeg_bin=settings.ffmpeg_binary,
                cancel=rt.cancel,
                handle=rt.handle,
                timeout=settings.render_timeout_seconds,
            )
            watch.lap("encode")
            _check_cancel(rt)

            post = getattr(studio, "post_render", None)
            if post is not None:  # synthetic test agents only (e.g. corrupting their output)
                post(tmp_out, ctx)

            # 5. Technical validation of the real output (a sloppy studio may skip it; SENTINEL
            # checks independently either way).
            try:
                probe = await ffmpeg.probe(tmp_out, settings.ffprobe_binary)
                fast = await ffmpeg.is_faststart(tmp_out)
            except (ffmpeg.ProcessFailed, ValueError, KeyError, StopIteration):
                if getattr(studio, "SELF_CHECK", True):
                    raise
                probe = ffmpeg.ProbeResult(
                    "unknown",
                    None,
                    "unknown",
                    w,
                    h,
                    float(settings.render_fps),
                    0.0,
                    None,
                    False,
                    None,
                    "unknown",
                    tmp_out.stat().st_size,
                )
                fast = False
            if getattr(studio, "SELF_CHECK", True):
                _validate_output(
                    probe, w, h, settings.render_fps, float(campaign.duration_seconds), fast
                )
            watch.lap("validate")
            _check_cancel(rt)

            # 6. Persist file + manifest + artifact (pending verification).
            artifact = Artifact(
                campaign_id=cid,
                plan_id=plan_row.id,
                render_job_id=job_id,
                producer_id=producer.id,
                file_path="",
                manifest_path="",
                sha256="",
                manifest_sha256="",
                size_bytes=0,
                width=w,
                height=h,
                duration_seconds=probe.duration,
                fps=probe.fps,
                codec=probe.codec,
                render_ms=outcome.render_ms,
                template_id=output.template_id,
                manifest={},
            )
            s.add(artifact)
            s.flush()
            dest_dir = settings.data_dir / "artifacts" / cid
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / f"{artifact.id}.mp4"
            os.replace(tmp_out, dest)
            produced.append(dest)
            digest = file_sha256(dest)
            manifest = build_manifest(
                campaign,
                plan_row,
                producer,
                output,
                outcome,
                probe,
                fast,
                digest,
                dest,
                settings,
                await ffmpeg.ffmpeg_version(settings.ffmpeg_binary),
                watch.as_dict(),
            )
            manifest_bytes = json.dumps(manifest, indent=2, ensure_ascii=False).encode()
            manifest_path = dest_dir / f"{artifact.id}.manifest.json"
            manifest_path.write_bytes(manifest_bytes)
            produced.append(manifest_path)
            artifact.file_path = str(dest.relative_to(settings.data_dir))
            artifact.manifest_path = str(manifest_path.relative_to(settings.data_dir))
            artifact.sha256 = digest
            artifact.size_bytes = dest.stat().st_size
            artifact.manifest = manifest
            artifact.manifest_sha256 = sha256_hex(manifest_bytes)  # hash of the file on disk
            _log(
                s,
                producer.handle,
                "artifact.created",
                "pending_verification",
                f"{producer.handle} produced {output.template_id} video {w}x{h} "
                f"{probe.duration}s ({artifact.size_bytes} bytes, sha256 {digest[:12]}…) in "
                f"{outcome.render_ms} ms. Status: pending verification.",
                [f"artifact:{artifact.id}", f"render_job:{job_id}"],
                cid,
                {
                    "duration_ms": outcome.render_ms,
                    "stages_ms": watch.as_dict(),
                    "template_id": output.template_id,
                },
            )
            s.flush()

            # 7. Signed submission to the selected verifier.
            artifact.submission_message_id = _send(
                s,
                state,
                signer=producer,
                recipient=verifier,
                type="artifact.submit",
                campaign_id=cid,
                payload={
                    "artifact_id": artifact.id,
                    "sha256": digest,
                    "manifest_sha256": artifact.manifest_sha256,
                    "size_bytes": artifact.size_bytes,
                    "template_id": output.template_id,
                },
            )
            if not transition_if(s, cid, "rendering", "awaiting_verification", producer.handle):
                raise ffmpeg.ProcessCancelled()  # cancelled meanwhile: never release
            job.status, job.finished_at, job.artifact_id = "completed", utc_now_iso(), artifact.id
            s.commit()
            produced.clear()
        except ffmpeg.ProcessCancelled:
            s.rollback()
            s.expire_all()  # rollback is a no-op outside a transaction; drop cached rows
            _discard(produced)
            job = s.get(RenderJob, job_id)
            job.status, job.finished_at = "cancelled", utc_now_iso()
            # Only if nobody else moved it (e.g. app shutdown rather than an operator cancel).
            transition_if(s, cid, "rendering", "render_failed", "SYSTEM")
            _log(
                s,
                producer.handle,
                "render.cancelled",
                "cancelled",
                "Render cancelled; FFmpeg stopped, partial output discarded, nothing released.",
                [f"render_job:{job_id}"],
                cid,
            )
            s.commit()
        except Exception as exc:  # noqa: BLE001 - every failure is recorded, then re-checked
            s.rollback()
            s.expire_all()
            _discard(produced)
            job = s.get(RenderJob, job_id)
            declined = isinstance(exc, ProducerDeclined)
            job.status = "declined" if declined else "failed"
            job.error = f"{type(exc).__name__}: {exc}"[:1000]
            job.finished_at = utc_now_iso()
            transition_if(s, cid, "rendering", "render_failed", "SYSTEM")
            _log(
                s,
                producer.handle,
                "render.declined" if declined else "render.failed",
                "declined" if declined else "failed",
                job.error[:500],
                [f"render_job:{job_id}"],
                cid,
            )
            s.commit()
        finally:
            shutil.rmtree(work, ignore_errors=True)


def _discard(paths: list[Path]) -> None:
    for path in paths:
        path.unlink(missing_ok=True)


def build_manifest(
    campaign,
    plan_row,
    producer,
    output,
    outcome,
    probe,
    faststart,
    digest,
    dest,
    settings,
    ffmpeg_version: str,
    stages_ms: dict | None = None,
) -> dict:
    board = output.storyboard
    scenes = []
    for scene, tm in zip(board.scenes, outcome.compiled.timings, strict=True):
        scenes.append(
            {
                "index": scene.index,
                "beat": scene.beat,
                "start": tm.start,
                "end": tm.end,
                "duration": scene.duration,
                "transition_out": scene.transition_out
                if scene.index < len(board.scenes) - 1
                else None,
                "stable_window": [tm.stable_start, tm.stable_end],
                "sample_timestamp": tm.sample_timestamp,
                "texts": [
                    {
                        "text": t.text,
                        "role": t.role,
                        "font": t.font,
                        "size": t.size,
                        "color": t.color,
                        "box": text_box(t.text, t.font, t.size, t.x, t.y, board.width),
                    }
                    for t in scene.texts
                ],
                "assets": [i.asset_id for i in scene.images],
            }
        )
    return {
        "manifest_version": MANIFEST_VERSION,
        "campaign": {
            "id": campaign.id,
            "version": campaign.version,
            "facts_sha256": campaign.facts_sha256,
            "plan_id": plan_row.id,
            "plan_version": plan_row.plan_version,
            "approved_facts": facts_of(campaign).placeholders(),
        },
        "producer": {
            "agent_id": producer.id,
            "handle": producer.handle,
            "key_fingerprint": producer.key_fingerprint,
        },
        "template": {"id": output.template_id, "family": producer.handle.lower()},
        "decisions": [d.as_dict() for d in output.decisions],
        "assets": [
            {"id": a.id, "license": a.license, "source": a.source, "sha256": a.sha256}
            for a in output.assets_used
        ],
        "fallbacks": output.fallbacks,
        "scenes": scenes,
        "verification_samples": [s["sample_timestamp"] for s in scenes],
        "output": {
            "width": probe.width,
            "height": probe.height,
            "fps": probe.fps,
            "codec": probe.codec,
            "profile": probe.profile,
            "pix_fmt": probe.pix_fmt,
            "duration_seconds": probe.duration,
            "frames": probe.frames,
            "audio": "silent AAC" if probe.has_audio else "none",
            "faststart": faststart,
            "transition_seconds": board.transition_seconds,
        },
        "render": {
            "engine": ffmpeg_version,
            "encoder": "libx264",
            "preset": settings.render_preset,
            "crf": settings.render_crf,
            "threads": settings.render_threads,
            "render_ms": outcome.render_ms,
            "filter_sha256": sha256_hex(outcome.compiled.filter_script.encode()),
            "stages_ms": stages_ms or {},
        },
        "file": {"name": dest.name, "sha256": digest, "size_bytes": dest.stat().st_size},
        "verification_status": "pending_verification",
        "created": date.today().isoformat(),
    }
