"""Runtime configuration, loaded from environment variables (prefix LAOP_) and .env."""

from __future__ import annotations

import ipaddress
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Secrets file on the Linux filesystem (chmod 600); a local .env overrides it if present.
USER_ENV_FILE = Path.home() / ".config" / "laop" / "env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LAOP_", env_file=(USER_ENV_FILE, ".env"), extra="ignore")

    # Inference runtime (raw API is loopback-only)
    ollama_url: str = "http://127.0.0.1:11434"
    default_model: str = "qwen3:8b"
    default_num_ctx: int = Field(8192, ge=512)
    think: bool = False  # reasoning models: disable hidden "thinking" output by default

    # Gateway
    host: str = "127.0.0.1"
    port: int = Field(8000, ge=1, le=65535)
    allow_non_loopback: bool = False
    api_token: SecretStr = SecretStr("")

    # Limits
    max_request_bytes: int = Field(256 * 1024, ge=1024)
    max_tokens_cap: int = Field(4096, ge=1)
    default_max_tokens: int = Field(1024, ge=1)
    request_timeout_s: float = Field(300.0, gt=0)
    max_concurrent_generations: int = Field(1, ge=1)
    max_queued_generations: int = Field(4, ge=0)
    rate_limit_per_minute: int = Field(60, ge=1)

    data_dir: Path = Path("~/.local/share/laop")

    @field_validator("data_dir")
    @classmethod
    def _expand(cls, v: Path) -> Path:
        return v.expanduser()

    @property
    def host_is_loopback(self) -> bool:
        if self.host == "localhost":
            return True
        try:
            return ipaddress.ip_address(self.host).is_loopback
        except ValueError:
            return False

    def check_startup(self) -> None:
        """Refuse configurations that would weaken the security model."""
        if len(self.api_token.get_secret_value()) < 16:
            raise ValueError(
                "LAOP_API_TOKEN must be set (at least 16 characters). Generate one with: "
                'python3 -c "import secrets;print(secrets.token_urlsafe(32))"'
            )
        if not self.host_is_loopback and not self.allow_non_loopback:
            raise ValueError(
                f"Refusing to bind to non-loopback host {self.host!r}. Remote access goes through "
                "Tailscale serve; set LAOP_ALLOW_NON_LOOPBACK=true only if you understand the exposure."
            )
        if self.default_max_tokens > self.max_tokens_cap:
            raise ValueError("LAOP_DEFAULT_MAX_TOKENS exceeds LAOP_MAX_TOKENS_CAP")


@lru_cache
def get_settings() -> Settings:
    return Settings()
