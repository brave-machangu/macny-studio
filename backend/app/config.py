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

    # Media
    render_width: int = 720  # development default; 1080x1920 is an optional final export
    render_height: int = 1280

    initial_reputation: float = 50.0

    @cached_property
    def keys_dir(self) -> Path:
        return self.data_dir / ".keys"

    @cached_property
    def resolved_database_url(self) -> str:
        return self.database_url or f"sqlite:///{self.data_dir / 'macny.db'}"
