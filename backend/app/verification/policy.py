"""Verification policy: thresholds + sampling, hashed so a cached verdict is only reused for
the exact same artifact bytes under the exact same policy."""

import hashlib
import json
from dataclasses import asdict, dataclass

from app.verification.factcheck import Thresholds

POLICY_VERSION = "sentinel-1"


@dataclass(frozen=True)
class VerificationPolicy:
    thresholds: Thresholds
    samples_per_scene: int
    coverage_interval_seconds: float
    duration_tolerance_seconds: float = 0.1
    version: str = POLICY_VERSION

    @classmethod
    def from_settings(cls, s) -> "VerificationPolicy":
        return cls(
            Thresholds(
                s.verify_pass_confidence,
                s.verify_contradiction_confidence,
                s.verify_contradiction_min_frames,
                s.verify_legible_confidence,
            ),
            s.verify_samples_per_scene,
            s.verify_coverage_interval_seconds,
        )

    def as_dict(self) -> dict:
        return asdict(self)

    @property
    def hash(self) -> str:
        return hashlib.sha256(json.dumps(self.as_dict(), sort_keys=True).encode()).hexdigest()
