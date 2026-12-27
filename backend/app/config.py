"""Application configuration, loaded from environment variables prefixed with MACNY_."""

from functools import cached_property
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MACNY_", env_file=".env", extra="ignore")

    data_dir: Path = REPO_ROOT / "data"
    database_url: str | None = None  # defaults to sqlite file inside data_dir

    # Inter-agent message acceptance
    message_max_skew_seconds: int = 300

    # Local AI + media (used from Phase 2 onwards)
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:1.7b"
    render_width: int = 720  # development default; 1080x1920 is an optional final export
    render_height: int = 1280

    initial_reputation: float = 50.0

    @cached_property
    def keys_dir(self) -> Path:
        return self.data_dir / ".keys"

    @cached_property
    def resolved_database_url(self) -> str:
        return self.database_url or f"sqlite:///{self.data_dir / 'macny.db'}"
