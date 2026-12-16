"""Centralized provider factory and dynamic startup registration for FreeFlow AI.

Discovers configuration across environment variables, persisted database records,
and adapter defaults; resolves secret-safe authentication strategies; constructs
supported provider adapters; and registers them with the ProviderRegistry.
Never stores credentials in SQLite or logs credential values.
"""

import os
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from backend.logger import logger

from .anthropic import AnthropicAdapter
from .auth import BearerTokenAuth, HeaderApiKeyAuth, MissingAuth, NoAuth, ProviderAuth
from .base import ProviderAdapter, ProviderContext
from .credentials import CredentialStore, EnvOnlyCredentialStore
from .deepseek import DeepSeekAdapter
from .gemini import GeminiAdapter
from .groq import GroqAdapter
from .mistral import MistralAdapter
from .ollama import OllamaAdapter
from .openai import OpenAIAdapter
from .openai_compatible import OpenAICompatibleAdapter
from .openrouter import OpenRouterAdapter
from .perplexity import PerplexityAdapter
from .registry import ProviderRegistry
from .together import TogetherAdapter

SUPPORTED_PROVIDERS: tuple[str, ...] = (
    "openai",
    "groq",
    "mistral",
    "anthropic",
    "gemini",
    "ollama",
    "deepseek",
    "openrouter",
    "together",
    "perplexity",
)

_DEFAULT_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "mistral": "https://api.mistral.ai/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "ollama": "http://127.0.0.1:11434",
    "deepseek": "https://api.deepseek.com",
    "openrouter": "https://openrouter.ai/api/v1",
    "together": "https://api.together.ai/v1",
    "perplexity": "https://api.perplexity.ai",
}

_DISPLAY_NAMES: dict[str, str] = {
    "openai": "OpenAI",
    "groq": "Groq",
    "mistral": "Mistral",
    "anthropic": "Anthropic",
    "gemini": "Google Gemini",
    "ollama": "Ollama",
    "deepseek": "DeepSeek",
    "openrouter": "OpenRouter",
    "together": "Together AI",
    "perplexity": "Perplexity",
}


def parse_bool_env(value: str | None, default: bool = True) -> bool:
    """Parse a boolean environment string (e.g. 'true', '1', 'false', '0')."""
    if value is None:
        return default
    clean = value.strip().lower()
    if clean in ("1", "true", "t", "yes", "y", "on", "enabled"):
        return True
    if clean in ("0", "false", "f", "no", "n", "off", "disabled"):
        return False
    return default


def resolve_env_var(env: Mapping[str, str], *var_names: str) -> str | None:
    """Resolve the first non-empty variable value from ordered candidate variable names."""
    for name in var_names:
        val = env.get(name)
        if val is not None and val.strip():
            return val.strip()
    return None


class ProviderConfig(BaseModel):
    """Normalized, typed configuration for a single provider adapter."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    provider_id: str = Field(..., description="Provider identifier (e.g. 'openai')")
    display_name: str = Field(..., description="Human-friendly provider label")
    is_local: bool = Field(default=False, description="Whether provider is local inference runtime")
    enabled: bool = Field(default=True, description="Whether provider is enabled")
    base_url: str | None = Field(default=None, description="Resolved base URL endpoint")
    auth: ProviderAuth = Field(
        default_factory=NoAuth, description="Resolved authentication strategy"
    )
    extra_headers: dict[str, str] = Field(default_factory=dict, description="Additional headers")
    extra_options: dict[str, Any] = Field(
        default_factory=dict, description="Provider-specific options"
    )


class ProviderFactory:
    """Centralized factory for discovering, constructing, and registering provider adapters."""

    def __init__(self, credential_store: CredentialStore | None = None) -> None:
        self._initialized: bool = False
        self._credential_store: CredentialStore = credential_store or EnvOnlyCredentialStore()

    def build_provider_config(
        self,
        provider_id: str,
        env: Mapping[str, str] | None = None,
        persisted: dict[str, Any] | None = None,
        credential_store: CredentialStore | None = None,
    ) -> ProviderConfig:
        """Resolve typed configuration for a single provider honoring strict precedence.

        Precedence rules:
        - API key: Environment (`FREEFLOW_` > canonical) > enabled CredentialStore.
        - Base URL: Environment override > Persisted custom endpoint > Adapter default.
        - Enabled: Environment override > Persisted enabled state > Default True.
        """
        env_map = env if env is not None else os.environ
        persisted_map = persisted or {}

        display_name = (
            persisted_map.get("display_name")
            or _DISPLAY_NAMES.get(provider_id)
            or provider_id.capitalize()
        )
        is_local = provider_id == "ollama"

        # 1. Base URL resolution
        env_base_url: str | None = None
        if provider_id == "openai":
            env_base_url = resolve_env_var(env_map, "FREEFLOW_OPENAI_BASE_URL", "OPENAI_BASE_URL")
        elif provider_id == "groq":
            env_base_url = resolve_env_var(env_map, "FREEFLOW_GROQ_BASE_URL", "GROQ_BASE_URL")
        elif provider_id == "mistral":
            env_base_url = resolve_env_var(env_map, "FREEFLOW_MISTRAL_BASE_URL", "MISTRAL_BASE_URL")
        elif provider_id == "anthropic":
            env_base_url = resolve_env_var(
                env_map, "FREEFLOW_ANTHROPIC_BASE_URL", "ANTHROPIC_BASE_URL"
            )
        elif provider_id == "gemini":
            env_base_url = resolve_env_var(
                env_map,
                "FREEFLOW_GEMINI_BASE_URL",
                "FREEFLOW_GOOGLE_BASE_URL",
                "GEMINI_BASE_URL",
                "GOOGLE_BASE_URL",
            )
        elif provider_id == "ollama":
            env_base_url = resolve_env_var(env_map, "FREEFLOW_OLLAMA_BASE_URL", "OLLAMA_BASE_URL")
        elif provider_id == "deepseek":
            env_base_url = resolve_env_var(
                env_map, "FREEFLOW_DEEPSEEK_BASE_URL", "DEEPSEEK_BASE_URL"
            )
        elif provider_id == "openrouter":
            env_base_url = resolve_env_var(
                env_map, "FREEFLOW_OPENROUTER_BASE_URL", "OPENROUTER_BASE_URL"
            )
        elif provider_id == "together":
            env_base_url = resolve_env_var(
                env_map, "FREEFLOW_TOGETHER_BASE_URL", "TOGETHER_BASE_URL"
            )
        elif provider_id == "perplexity":
            env_base_url = resolve_env_var(
                env_map, "FREEFLOW_PERPLEXITY_BASE_URL", "PERPLEXITY_BASE_URL"
            )
        elif provider_id == "openai_compat":
            env_base_url = resolve_env_var(
                env_map, "FREEFLOW_OPENAI_COMPAT_BASE_URL", "OPENAI_COMPAT_BASE_URL"
            )

        base_url = (
            env_base_url or persisted_map.get("base_url") or _DEFAULT_BASE_URLS.get(provider_id)
        )

        # 2. Enabled status resolution
        env_enabled_str: str | None = None
        if provider_id == "openai":
            env_enabled_str = resolve_env_var(env_map, "FREEFLOW_OPENAI_ENABLED", "OPENAI_ENABLED")
        elif provider_id == "groq":
            env_enabled_str = resolve_env_var(env_map, "FREEFLOW_GROQ_ENABLED", "GROQ_ENABLED")
        elif provider_id == "mistral":
            env_enabled_str = resolve_env_var(
                env_map, "FREEFLOW_MISTRAL_ENABLED", "MISTRAL_ENABLED"
            )
        elif provider_id == "anthropic":
            env_enabled_str = resolve_env_var(
                env_map, "FREEFLOW_ANTHROPIC_ENABLED", "ANTHROPIC_ENABLED"
            )
        elif provider_id == "gemini":
            env_enabled_str = resolve_env_var(
                env_map,
                "FREEFLOW_GEMINI_ENABLED",
                "FREEFLOW_GOOGLE_ENABLED",
                "GEMINI_ENABLED",
                "GOOGLE_ENABLED",
            )
        elif provider_id == "ollama":
            env_enabled_str = resolve_env_var(env_map, "FREEFLOW_OLLAMA_ENABLED", "OLLAMA_ENABLED")
        elif provider_id == "deepseek":
            env_enabled_str = resolve_env_var(
                env_map, "FREEFLOW_DEEPSEEK_ENABLED", "DEEPSEEK_ENABLED"
            )
        elif provider_id == "openrouter":
            env_enabled_str = resolve_env_var(
                env_map, "FREEFLOW_OPENROUTER_ENABLED", "OPENROUTER_ENABLED"
            )
        elif provider_id == "together":
            env_enabled_str = resolve_env_var(
                env_map, "FREEFLOW_TOGETHER_ENABLED", "TOGETHER_ENABLED"
            )
        elif provider_id == "perplexity":
            env_enabled_str = resolve_env_var(
                env_map, "FREEFLOW_PERPLEXITY_ENABLED", "PERPLEXITY_ENABLED"
            )
        elif provider_id == "openai_compat":
            env_enabled_str = resolve_env_var(
                env_map, "FREEFLOW_OPENAI_COMPAT_ENABLED", "OPENAI_COMPAT_ENABLED"
            )

        if env_enabled_str is not None:
            enabled = parse_bool_env(env_enabled_str, default=True)
        elif "enabled" in persisted_map:
            enabled = bool(persisted_map["enabled"])
        else:
            enabled = True

        # 3. Credential and Authentication Strategy resolution (Environment only)
        api_key_str: str | None = None
        extra_options: dict[str, Any] = {}

        if provider_id == "openai":
            api_key_str = resolve_env_var(env_map, "FREEFLOW_OPENAI_API_KEY", "OPENAI_API_KEY")
            org = resolve_env_var(env_map, "FREEFLOW_OPENAI_ORGANIZATION", "OPENAI_ORGANIZATION")
            proj = resolve_env_var(env_map, "FREEFLOW_OPENAI_PROJECT", "OPENAI_PROJECT")
            if org:
                extra_options["organization"] = org
            if proj:
                extra_options["project"] = proj
        elif provider_id == "groq":
            api_key_str = resolve_env_var(env_map, "FREEFLOW_GROQ_API_KEY", "GROQ_API_KEY")
        elif provider_id == "mistral":
            api_key_str = resolve_env_var(env_map, "FREEFLOW_MISTRAL_API_KEY", "MISTRAL_API_KEY")
        elif provider_id == "anthropic":
            api_key_str = resolve_env_var(
                env_map, "FREEFLOW_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY"
            )
        elif provider_id == "gemini":
            # Deterministic precedence:
            # FREEFLOW_GEMINI > FREEFLOW_GOOGLE > GEMINI > GOOGLE
            api_key_str = resolve_env_var(
                env_map,
                "FREEFLOW_GEMINI_API_KEY",
                "FREEFLOW_GOOGLE_API_KEY",
                "GEMINI_API_KEY",
                "GOOGLE_API_KEY",
            )
        elif provider_id == "ollama":
            api_key_str = resolve_env_var(env_map, "FREEFLOW_OLLAMA_API_KEY", "OLLAMA_API_KEY")
        elif provider_id == "deepseek":
            api_key_str = resolve_env_var(env_map, "FREEFLOW_DEEPSEEK_API_KEY", "DEEPSEEK_API_KEY")
        elif provider_id == "openrouter":
            api_key_str = resolve_env_var(
                env_map, "FREEFLOW_OPENROUTER_API_KEY", "OPENROUTER_API_KEY"
            )
        elif provider_id == "together":
            api_key_str = resolve_env_var(env_map, "FREEFLOW_TOGETHER_API_KEY", "TOGETHER_API_KEY")
        elif provider_id == "perplexity":
            api_key_str = resolve_env_var(
                env_map, "FREEFLOW_PERPLEXITY_API_KEY", "PERPLEXITY_API_KEY"
            )
        elif provider_id == "openai_compat":
            api_key_str = resolve_env_var(
                env_map, "FREEFLOW_OPENAI_COMPAT_API_KEY", "OPENAI_COMPAT_API_KEY"
            )
            custom_header = resolve_env_var(
                env_map, "FREEFLOW_OPENAI_COMPAT_AUTH_HEADER", "OPENAI_COMPAT_AUTH_HEADER"
            )
            if custom_header:
                extra_options["auth_header"] = custom_header
            custom_name = resolve_env_var(
                env_map, "FREEFLOW_OPENAI_COMPAT_DISPLAY_NAME", "OPENAI_COMPAT_DISPLAY_NAME"
            )
            if custom_name:
                display_name = custom_name
            elif display_name == "Openai_compat":
                display_name = "OpenAI-Compatible"

        # Fall back to optional CredentialStore only when explicitly enabled and env is unset
        active_store = credential_store if credential_store is not None else self._credential_store
        secret_from_store: SecretStr | None = None
        if api_key_str is None and not is_local and active_store.is_enabled:
            secret_from_store = active_store.get_secret(provider_id)

        # Construct specific authentication strategy
        auth: ProviderAuth
        effective_secret: SecretStr | None = (
            SecretStr(api_key_str) if api_key_str else secret_from_store
        )
        if provider_id == "openai_compat":
            if effective_secret is not None:
                auth_header = extra_options.get("auth_header")
                if auth_header and auth_header.lower() != "authorization":
                    auth = HeaderApiKeyAuth(header_name=auth_header, api_key=effective_secret)
                else:
                    auth = BearerTokenAuth(token=effective_secret)
            else:
                auth = NoAuth()
        elif is_local:
            auth = BearerTokenAuth(token=SecretStr(api_key_str)) if api_key_str else NoAuth()
        elif effective_secret is not None:
            if provider_id == "anthropic":
                auth = HeaderApiKeyAuth(header_name="x-api-key", api_key=effective_secret)
            elif provider_id == "gemini":
                auth = HeaderApiKeyAuth(header_name="x-goog-api-key", api_key=effective_secret)
            else:
                # OpenAI, Groq, Mistral, etc. use Bearer authentication
                auth = BearerTokenAuth(token=effective_secret)
        else:
            auth = MissingAuth(
                provider_id=provider_id,
                message=f"{display_name} API key not configured",
            )

        return ProviderConfig(
            provider_id=provider_id,
            display_name=display_name,
            is_local=is_local,
            enabled=enabled,
            base_url=base_url,
            auth=auth,
            extra_options=extra_options,
        )

    def create_adapter(self, config: ProviderConfig) -> ProviderAdapter:
        """Construct the concrete ProviderAdapter instance corresponding to config."""
        adapter: ProviderAdapter
        base_url = config.base_url or _DEFAULT_BASE_URLS.get(config.provider_id, "")

        if config.provider_id == "openai":
            adapter = OpenAIAdapter(
                default_base_url=base_url,
                default_auth=config.auth,
                organization=config.extra_options.get("organization"),
                project=config.extra_options.get("project"),
            )
        elif config.provider_id == "groq":
            adapter = GroqAdapter(
                default_base_url=base_url,
                default_auth=config.auth,
            )
        elif config.provider_id == "mistral":
            adapter = MistralAdapter(
                default_base_url=base_url,
                default_auth=config.auth,
            )
        elif config.provider_id == "anthropic":
            adapter = AnthropicAdapter(
                default_base_url=base_url,
                default_auth=config.auth,
            )
        elif config.provider_id == "gemini":
            adapter = GeminiAdapter(
                default_base_url=base_url,
                default_auth=config.auth,
            )
        elif config.provider_id == "ollama":
            adapter = OllamaAdapter(
                adapter_id="ollama",
                default_base_url=base_url,
            )
        elif config.provider_id == "deepseek":
            adapter = DeepSeekAdapter(
                default_base_url=base_url,
                default_auth=config.auth,
            )
        elif config.provider_id == "openrouter":
            adapter = OpenRouterAdapter(
                default_base_url=base_url,
                default_auth=config.auth,
            )
        elif config.provider_id == "together":
            adapter = TogetherAdapter(
                default_base_url=base_url,
                default_auth=config.auth,
            )
        elif config.provider_id == "perplexity":
            adapter = PerplexityAdapter(
                default_base_url=base_url,
                default_auth=config.auth,
            )
        elif config.provider_id == "openai_compat":
            adapter = OpenAICompatibleAdapter(
                adapter_id="openai_compat",
                default_base_url=base_url,
                default_auth=config.auth,
                auth_header=config.extra_options.get("auth_header"),
            )
        else:
            raise ValueError(f"Unsupported provider ID {config.provider_id!r}")

        adapter.enabled = config.enabled
        adapter.is_local = config.is_local
        return adapter

    def discover_all_configs(
        self,
        env: Mapping[str, str] | None = None,
        persisted_providers: list[dict[str, Any]] | None = None,
        credential_store: CredentialStore | None = None,
    ) -> dict[str, ProviderConfig]:
        """Discover and return normalized configurations for all supported providers."""
        persisted_lookup = {p["id"]: p for p in (persisted_providers or []) if "id" in p}
        configs: dict[str, ProviderConfig] = {}

        for pid in SUPPORTED_PROVIDERS:
            configs[pid] = self.build_provider_config(
                pid,
                env=env,
                persisted=persisted_lookup.get(pid),
                credential_store=credential_store,
            )

        # Include generic openai_compat provider only when explicitly configured
        env_map = env if env is not None else os.environ
        compat_base = resolve_env_var(
            env_map, "FREEFLOW_OPENAI_COMPAT_BASE_URL", "OPENAI_COMPAT_BASE_URL"
        )
        compat_persisted = persisted_lookup.get("openai_compat")
        if compat_base or (compat_persisted and compat_persisted.get("base_url")):
            configs["openai_compat"] = self.build_provider_config(
                "openai_compat",
                env=env,
                persisted=compat_persisted,
                credential_store=credential_store,
            )
        return configs

    def initialize_providers(
        self,
        registry: ProviderRegistry,
        catalog: Any,
        catalog_repo: Any = None,
        env: Mapping[str, str] | None = None,
        force_reinit: bool = False,
        credential_store: CredentialStore | None = None,
    ) -> list[ProviderAdapter]:
        """Discover configuration, construct adapters, register them, and update contexts.

        Zero external provider network requests are performed during initialization.
        Credentials are never saved to SQLite.
        """
        if self._initialized and not force_reinit:
            logger.debug("ProviderFactory already initialized; skipping duplicate initialization")
            return [registry.require(pid) for pid in registry.list_adapters()]

        persisted_providers: list[dict[str, Any]] = []
        if catalog_repo is not None:
            try:
                persisted_providers = catalog_repo.load_all_providers()
            except Exception as exc:
                logger.warning(
                    "Could not read persisted provider configs from SQLite", error=str(exc)
                )

        configs = self.discover_all_configs(
            env=env,
            persisted_providers=persisted_providers,
            credential_store=credential_store,
        )
        created_adapters: list[ProviderAdapter] = []

        for pid, conf in configs.items():
            adapter = self.create_adapter(conf)
            registry.register(adapter)
            created_adapters.append(adapter)

            # Set provider runtime context in ModelCatalog
            ctx = ProviderContext(
                base_url=conf.base_url,
                auth=conf.auth,
                extra_headers=conf.extra_headers,
            )
            catalog.set_provider_context(pid, ctx)

            # Synchronize non-secret provider record in SQLite if repository is available
            if catalog_repo is not None:
                try:
                    catalog_repo.save_provider(
                        provider_id=pid,
                        display_name=conf.display_name,
                        base_url=conf.base_url,
                        enabled=conf.enabled,
                    )
                except Exception as db_exc:
                    logger.warning(
                        "Failed to persist non-secret provider record to SQLite",
                        provider_id=pid,
                        error=str(db_exc),
                    )

        self._initialized = True
        logger.info(
            "ProviderFactory successfully initialized providers",
            count=len(created_adapters),
            providers=[a.adapter_id for a in created_adapters],
        )
        return created_adapters


default_factory = ProviderFactory()


def initialize_providers(
    registry: ProviderRegistry,
    catalog: Any,
    catalog_repo: Any = None,
    env: Mapping[str, str] | None = None,
    force_reinit: bool = False,
    credential_store: CredentialStore | None = None,
) -> list[ProviderAdapter]:
    """Convenience module function for standard application startup registration."""
    return default_factory.initialize_providers(
        registry=registry,
        catalog=catalog,
        catalog_repo=catalog_repo,
        env=env,
        force_reinit=force_reinit,
        credential_store=credential_store,
    )
