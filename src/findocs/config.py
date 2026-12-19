"""App configuration, loaded from environment variables / .env.

Security choices:
- Secrets are `SecretStr`: they print as '**********' in logs, tracebacks and
  repr(). Call `.get_secret_value()` only at the exact point of use.
- The placeholder password from .env.example is rejected, so nobody runs a
  database with a known password by accident.
- No model IDs are hard-coded in code paths; they come from env (CLAUDE.md rule 8).
"""

from functools import lru_cache
from urllib.parse import quote

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PLACEHOLDER_PASSWORDS = {"change-me", "changeme", "password", "postgres", ""}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # .env also holds values only docker-compose uses
        # Pydantic echoes the raw input in validation errors by default, which
        # would print secrets into crash logs. Found by test_config.py.
        hide_input_in_errors=True,
    )

    # Postgres
    postgres_user: str = "findocs"
    postgres_password: SecretStr
    postgres_db: str = "findocs"
    postgres_host: str = "localhost"
    postgres_port: int = Field(default=5433, ge=1, le=65535)

    # LLM — key is optional until Phase 5; model has no default on purpose.
    anthropic_api_key: SecretStr | None = None
    llm_model: str

    # Local open-source models (names, not secrets)
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    reranker_model: str = "BAAI/bge-reranker-base"

    @field_validator("postgres_password")
    @classmethod
    def _reject_placeholder_password(cls, v: SecretStr) -> SecretStr:
        if v.get_secret_value().strip().lower() in PLACEHOLDER_PASSWORDS:
            raise ValueError(
                "POSTGRES_PASSWORD is a placeholder. Generate one: openssl rand -base64 24"
            )
        return v

    @field_validator("anthropic_api_key")
    @classmethod
    def _empty_key_means_none(cls, v: SecretStr | None) -> SecretStr | None:
        # `ANTHROPIC_API_KEY=` (empty) in .env should mean "not set", not "".
        if v is not None and not v.get_secret_value().strip():
            return None
        return v

    def database_dsn(self) -> str:
        """Connection string containing the password. Never log this."""
        # URL-encode: generated passwords contain '/', '+', '=' which break URLs.
        pw = quote(self.postgres_password.get_secret_value(), safe="")
        return (
            f"postgresql://{quote(self.postgres_user, safe='')}:{pw}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache
def get_settings() -> Settings:
    """Load settings once, lazily — importing this module never needs a .env."""
    return Settings()  # type: ignore[call-arg]  # values come from env
