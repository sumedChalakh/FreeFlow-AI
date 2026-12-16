import os
from collections.abc import Mapping
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings

from backend.logger import logger

_PROVIDER_PREFIXES: tuple[str, ...] = (
    "OPENAI",
    "GROQ",
    "MISTRAL",
    "ANTHROPIC",
    "GEMINI",
    "GOOGLE",
    "OLLAMA",
    "DEEPSEEK",
    "OPENROUTER",
    "TOGETHER",
    "PERPLEXITY",
    "OPENAI_COMPAT",
)

KNOWN_FREEFLOW_ENV_VARS: frozenset[str] = frozenset(
    {
        "FREEFLOW_API_HOST",
        "FREEFLOW_API_PORT",
        "FREEFLOW_API_TOKEN",
        "FREEFLOW_DB_PATH",
        "FREEFLOW_LOG_LEVEL",
        "FREEFLOW_OLLAMA_BASE_URL",
        "FREEFLOW_ENABLE_CREDENTIAL_STORE",
        "FREEFLOW_OPENAI_ORGANIZATION",
        "FREEFLOW_OPENAI_PROJECT",
        "FREEFLOW_OPENAI_COMPAT_AUTH_HEADER",
        "FREEFLOW_OPENAI_COMPAT_DISPLAY_NAME",
        *(
            f"FREEFLOW_{prov}_{suffix}"
            for prov in _PROVIDER_PREFIXES
            for suffix in ("API_KEY", "BASE_URL", "ENABLED")
        ),
    }
)


def _read_dotenv_var_names(env_file: Path) -> list[str]:
    """Read only variable names from a dotenv file without retaining values."""
    if not env_file.is_file():
        return []
    names: list[str] = []
    for raw_line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        name = line.split("=", 1)[0].strip()
        if name:
            names.append(name)
    return names


def find_unknown_freeflow_env_vars(
    env: Mapping[str, str] | None = None,
    env_file: Path | str | None = ".env",
) -> list[str]:
    """Return sorted unknown FREEFLOW_* variable names (names only, never values)."""
    env_map = env if env is not None else os.environ
    seen_names: set[str] = set(env_map.keys())
    if env_file is not None:
        seen_names.update(_read_dotenv_var_names(Path(env_file)))

    unknown = {
        name
        for name in seen_names
        if name.upper().startswith("FREEFLOW_") and name.upper() not in KNOWN_FREEFLOW_ENV_VARS
    }
    return sorted(unknown)


def warn_unknown_freeflow_env_vars(
    env: Mapping[str, str] | None = None,
    env_file: Path | str | None = ".env",
) -> list[str]:
    """Log a startup warning listing unknown FREEFLOW_* variable names (never values)."""
    unknown = find_unknown_freeflow_env_vars(env=env, env_file=env_file)
    if unknown:
        logger.warning(
            "Unknown FREEFLOW_* environment variable(s) found and ignored",
            variable_names=unknown,
        )
    return unknown


class Settings(BaseSettings):
    """Application settings loaded from environment variables with FREEFLOW_ prefix."""

    api_host: str = Field("127.0.0.1", description="Bind address, loopback by default")
    api_port: int = Field(8000, ge=1, le=65535, description="Port to listen on")
    api_token: str = Field("", description="Secret token for authentication")
    db_path: str = Field("freeflow.db", description="Path to SQLite database file")
    log_level: str = Field("INFO", description="Logging level")
    ollama_base_url: str = Field(
        "http://127.0.0.1:11434", description="Default Ollama host base URL"
    )
    enable_credential_store: bool = Field(
        False,
        description="Enable optional OS keyring credential store (off by default per OQ-005)",
    )

    model_config = {
        "env_file": ".env",
        "env_prefix": "FREEFLOW_",
        "case_sensitive": False,
        "extra": "ignore",
    }


settings = Settings()
