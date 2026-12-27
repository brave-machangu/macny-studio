"""Startup reconciliation after a crash or restart (single-worker deployment).

Render jobs run in-process, so a restart always interrupts them. Nothing is resumed silently:
interrupted jobs become ``failed`` with an audited reason, their campaigns become
``render_failed`` (retryable), temp work is removed, and any artifact file with no committed
database row is moved to quarantine (never served, never deleted automatically).
"""

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.campaigns.service import transition_if
from app.core import eventlog
from app.models import Artifact, RenderJob, utc_now_iso


@dataclass
class RecoveryReport:
    interrupted_jobs: list[str] = field(default_factory=list)
    quarantined_files: list[str] = field(default_factory=list)
    temp_dirs_removed: int = 0


def recover_interrupted(factory: sessionmaker[Session], data_dir: Path) -> RecoveryReport:
    report = RecoveryReport()
    with factory() as s:
        jobs = (
            s.execute(select(RenderJob).where(RenderJob.status.in_(("queued", "running"))))
            .scalars()
            .all()
        )
        for job in jobs:
            job.status, job.finished_at = "failed", utc_now_iso()
            job.error = "interrupted: service restarted before the job finished"
            transition_if(s, job.campaign_id, "rendering", "render_failed", "SYSTEM")
            eventlog.append(
                s,
                actor="SYSTEM",
                action="render.interrupted",
                outcome="failed",
                explanation=job.error,
                evidence_refs=[f"render_job:{job.id}"],
                campaign_id=job.campaign_id,
            )
            report.interrupted_jobs.append(job.id)
        known = {a for (a,) in s.execute(select(Artifact.id))}
        artifacts = data_dir / "artifacts"
        quarantine = data_dir / "quarantine"
        for path in sorted(artifacts.glob("*/*")) if artifacts.is_dir() else []:
            artifact_id = path.name.split(".", 1)[0]
            if artifact_id in known:
                continue
            quarantine.mkdir(parents=True, exist_ok=True)
            dest = quarantine / f"{path.parent.name}__{path.name}"
            path.replace(dest)
            report.quarantined_files.append(str(dest.relative_to(data_dir)))
        if report.quarantined_files:
            eventlog.append(
                s,
                actor="SYSTEM",
                action="artifact.quarantined",
                outcome="isolated",
                explanation=f"{len(report.quarantined_files)} file(s) without a "
                "committed artifact record moved to quarantine.",
                evidence_refs=[f"file:{p}" for p in report.quarantined_files[:20]],
                campaign_id=None,
            )
        s.commit()
    tmp = data_dir / "render_tmp"
    if tmp.is_dir():
        for d in tmp.iterdir():
            shutil.rmtree(d, ignore_errors=True)
            report.temp_dirs_removed += 1
    return report
