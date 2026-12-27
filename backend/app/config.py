"""Application configuration, loaded from environment variables prefixed with MACNY_."""

from functools import cached_property
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MACNY_", env_file=".env", extra="ignore")

    data_dir: Path = REPO_ROOT / "data"
    database_url: str | None = None  # defaults to sqlite file inside data_dir

    # Inter-agent message acceptance
    message_max_skew_seconds: int = 300

    # Local AI (Ollama). Only localhost is used; no external inference.
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:1.7b"
    ollama_timeout_seconds: float = 60.0
    ollama_keep_alive: str = "30m"
    ollama_temperature: float = 0.3
    ollama_num_predict: int = 400
    llm_max_attempts: int = Field(2, ge=1, le=2)  # hard cap: at most two attempts

    # Discovery scoring (weights must sum to 1.0; see docs/AGENT_PROTOCOL.md section 4)
    discovery_weight_fit: float = 0.35
    discovery_weight_reputation: float = 0.25
    discovery_weight_success: float = 0.30
    discovery_weight_workload: float = 0.10
    discovery_min_reputation: float = 40.0

    # Media / rendering (CPU libx264; no usable hardware encoder on the dev machine)
    render_width: int = 720  # vertical frame width; 1080 = optional final-export profile
    render_height: int = 1280
    render_fps: int = 30
    render_preset: str = "medium"
    render_crf: int = 20
    render_threads: int = 4
    render_max_concurrency: int = Field(1, ge=1, le=2)
    render_timeout_seconds: float = 300.0
    ffmpeg_binary: str = "ffmpeg"
    ffprobe_binary: str = "ffprobe"
    tesseract_binary: str = "tesseract"
    assets_dir: Path = REPO_ROOT / "assets"

    # Verification (SENTINEL). Changing any value changes the policy hash, so cached
    # verdicts are only reused for the exact same artifact *and* policy.
    verify_pass_confidence: float = 70.0  # a required fact must be read at least this well
    verify_contradiction_confidence: float = 85.0  # a wrong value counts as shown above this
    verify_contradiction_min_frames: int = 2  # ...and only if seen in this many frames
    verify_legible_confidence: float = 80.0  # a scene counts as legible above this
    verify_samples_per_scene: int = Field(2, ge=1, le=4)
    verify_coverage_interval_seconds: float = Field(1.0, ge=0.25, le=5.0)
    verify_timeout_seconds: float = 300.0
    verify_automatically: bool = True  # queue SENTINEL as soon as a submission arrives
    sse_poll_seconds: float = Field(0.25, gt=0, le=5)
    sse_heartbeat_seconds: float = Field(15.0, gt=0, le=120)
    sse_retry_ms: int = 3000
    allow_remote_clients: bool = False  # the API is unauthenticated: loopback only by default

    # Reputation (deltas live in core/reputation.py::RULES)
    reputation_suspend_below: float = 20.0
    reputation_consecutive_fail_suspend: int = 3
    max_auto_reassignments: int = Field(1, ge=0, le=1)
    discovery_success_prior: float = 2.0  # Beta(a, a) prior: (passes + a) / (verified + 2a)

    # Synthetic adversarial producer behaviour (test agent QUICKCUT only)
    quickcut_fault: str = "wrong_discount"

    def frame_size(self, video_format: str) -> tuple[int, int]:
        """(width, height) for a campaign format; 16:9 swaps the vertical dimensions."""
        if video_format == "16:9":
            return self.render_height, self.render_width
        return self.render_width, self.render_height

    initial_reputation: float = 50.0

    @cached_property
    def keys_dir(self) -> Path:
        return self.data_dir / ".keys"

    @cached_property
    def resolved_database_url(self) -> str:
        return self.database_url or f"sqlite:///{self.data_dir / 'macny.db'}"
