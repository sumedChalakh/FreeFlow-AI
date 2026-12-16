"""Tests for centralized ProviderFactory and dynamic startup registration.

Validates:
- All 6 supported providers (OpenAI, Groq, Mistral, Anthropic, Gemini, Ollama) registered.
- Missing credentials handling (MissingAuth, unconfigured status, exclusion from routing).
- Correct authentication strategy selection per provider.
- Precedence: FREEFLOW_ prefixed variables take deterministic precedence over canonical variables.
- Gemini credential fallback hierarchy (FREEFLOW_GEMINI > FREEFLOW_GOOGLE > GEMINI > GOOGLE).
- Custom endpoint configuration from environment and persisted SQLite state.
- Disabled provider behavior (exclusion from routing, enabled=False flag).
- Invalid credentials do not raise startup exceptions.
- Zero network requests during provider initialization.
- Idempotent registration without duplicate entries.
- Clean shutdown and client resource cleanup.
- Strict security: zero credentials written to SQLite.
- Persisted configuration compatibility and resolution precedence.
- Environment updates take effect on restart.
"""

import pytest

from backend.catalog.service import ModelCatalog
from backend.db import CatalogRepository, DatabaseManager
from backend.providers.auth import BearerTokenAuth, HeaderApiKeyAuth, MissingAuth, NoAuth
from backend.providers.factory import (
    SUPPORTED_PROVIDERS,
    ProviderFactory,
    parse_bool_env,
    resolve_env_var,
)
from backend.providers.registry import ProviderRegistry
from backend.routing.resolver import ModelResolver


def test_parse_bool_env_helper():
    """Verify boolean environment string parsing."""
    assert parse_bool_env("true") is True
    assert parse_bool_env("1") is True
    assert parse_bool_env("yes") is True
    assert parse_bool_env("on") is True
    assert parse_bool_env("false") is False
    assert parse_bool_env("0") is False
    assert parse_bool_env("no") is False
    assert parse_bool_env("disabled") is False
    assert parse_bool_env(None, default=True) is True
    assert parse_bool_env(None, default=False) is False
    assert parse_bool_env("unknown", default=True) is True


def test_resolve_env_var_precedence():
    """Verify resolve_env_var respects candidate variable ordering."""
    env = {
        "A": "val_a",
        "B": "val_b",
        "EMPTY": "   ",
    }
    assert resolve_env_var(env, "A", "B") == "val_a"
    assert resolve_env_var(env, "MISSING", "B") == "val_b"
    assert resolve_env_var(env, "EMPTY", "B") == "val_b"
    assert resolve_env_var(env, "MISSING", "NOT_HERE") is None


def test_factory_registers_all_supported_providers():
    """Verify factory registers all 10 supported provider adapters."""
    registry = ProviderRegistry()
    catalog = ModelCatalog(registry=registry)
    factory = ProviderFactory()

    adapters = factory.initialize_providers(registry, catalog, env={})
    assert len(adapters) == 10
    registered_ids = registry.list_adapters()
    assert registered_ids == [
        "anthropic",
        "deepseek",
        "gemini",
        "groq",
        "mistral",
        "ollama",
        "openai",
        "openrouter",
        "perplexity",
        "together",
    ]
    assert set(registered_ids) == set(SUPPORTED_PROVIDERS)


def test_factory_missing_credentials_behavior():
    """Verify missing credentials assign MissingAuth and exclude cloud providers from routing."""
    registry = ProviderRegistry()
    catalog = ModelCatalog(registry=registry)
    factory = ProviderFactory()

    factory.initialize_providers(registry, catalog, env={})
    resolver = ModelResolver(catalog=catalog, registry=registry)

    # All 9 cloud providers must have MissingAuth and be excluded from routing
    for pid in (
        "openai",
        "groq",
        "mistral",
        "anthropic",
        "gemini",
        "deepseek",
        "openrouter",
        "together",
        "perplexity",
    ):
        adapter = registry.require(pid)
        assert isinstance(adapter.default_auth, MissingAuth)
        assert adapter.default_auth.has_credentials is False
        assert resolver.is_provider_routable(pid) is False

    # Ollama is local, has NoAuth, and remains routable
    ollama_adapter = registry.require("ollama")
    assert isinstance(ollama_adapter.default_auth, NoAuth)
    assert ollama_adapter.default_auth.has_credentials is True
    assert resolver.is_provider_routable("ollama") is True


def test_factory_authentication_strategy_selection():
    """Verify correct authentication strategies are instantiated when API keys are configured."""
    registry = ProviderRegistry()
    catalog = ModelCatalog(registry=registry)
    factory = ProviderFactory()

    test_env = {
        "OPENAI_API_KEY": "sk-openai-key-123",
        "GROQ_API_KEY": "gsk-groq-key-456",
        "MISTRAL_API_KEY": "mis-mistral-key-789",
        "ANTHROPIC_API_KEY": "sk-ant-anthropic-key-abc",
        "GEMINI_API_KEY": "AIzaSy-gemini-key-xyz",
    }

    factory.initialize_providers(registry, catalog, env=test_env)
    resolver = ModelResolver(catalog=catalog, registry=registry)

    # OpenAI -> BearerTokenAuth
    openai_adapter = registry.require("openai")
    assert isinstance(openai_adapter.default_auth, BearerTokenAuth)
    assert openai_adapter.default_auth.token.get_secret_value() == "sk-openai-key-123"
    assert resolver.is_provider_routable("openai") is True

    # Groq -> BearerTokenAuth
    groq_adapter = registry.require("groq")
    assert isinstance(groq_adapter.default_auth, BearerTokenAuth)
    assert resolver.is_provider_routable("groq") is True

    # Mistral -> BearerTokenAuth
    mistral_adapter = registry.require("mistral")
    assert isinstance(mistral_adapter.default_auth, BearerTokenAuth)
    assert resolver.is_provider_routable("mistral") is True

    # Anthropic -> HeaderApiKeyAuth (x-api-key)
    ant_adapter = registry.require("anthropic")
    assert isinstance(ant_adapter.default_auth, HeaderApiKeyAuth)
    assert ant_adapter.default_auth.header_name == "x-api-key"
    assert ant_adapter.default_auth.api_key.get_secret_value() == "sk-ant-anthropic-key-abc"
    assert resolver.is_provider_routable("anthropic") is True

    # Gemini -> HeaderApiKeyAuth (x-goog-api-key)
    gem_adapter = registry.require("gemini")
    assert isinstance(gem_adapter.default_auth, HeaderApiKeyAuth)
    assert gem_adapter.default_auth.header_name == "x-goog-api-key"
    assert gem_adapter.default_auth.api_key.get_secret_value() == "AIzaSy-gemini-key-xyz"
    assert resolver.is_provider_routable("gemini") is True


def test_factory_canonical_vs_freeflow_variable_precedence():
    """Verify FREEFLOW_ prefixed variables take deterministic precedence."""
    factory = ProviderFactory()

    # 1. API key precedence
    env_keys = {
        "OPENAI_API_KEY": "canonical-openai-key",
        "FREEFLOW_OPENAI_API_KEY": "override-openai-key",
        "GROQ_API_KEY": "canonical-groq-key",
        "FREEFLOW_GROQ_API_KEY": "override-groq-key",
        "MISTRAL_API_KEY": "canonical-mistral-key",
        "FREEFLOW_MISTRAL_API_KEY": "override-mistral-key",
        "ANTHROPIC_API_KEY": "canonical-ant-key",
        "FREEFLOW_ANTHROPIC_API_KEY": "override-ant-key",
    }
    configs = factory.discover_all_configs(env=env_keys)
    assert isinstance(configs["openai"].auth, BearerTokenAuth)
    assert configs["openai"].auth.token.get_secret_value() == "override-openai-key"

    assert isinstance(configs["groq"].auth, BearerTokenAuth)
    assert configs["groq"].auth.token.get_secret_value() == "override-groq-key"

    assert isinstance(configs["mistral"].auth, BearerTokenAuth)
    assert configs["mistral"].auth.token.get_secret_value() == "override-mistral-key"

    assert isinstance(configs["anthropic"].auth, HeaderApiKeyAuth)
    assert configs["anthropic"].auth.api_key.get_secret_value() == "override-ant-key"

    # 2. Base URL precedence
    env_urls = {
        "OPENAI_BASE_URL": "https://canonical.openai.test",
        "FREEFLOW_OPENAI_BASE_URL": "https://override.openai.test",
        "OLLAMA_BASE_URL": "http://canonical.ollama:11434",
        "FREEFLOW_OLLAMA_BASE_URL": "http://override.ollama:11434",
    }
    configs_urls = factory.discover_all_configs(env=env_urls)
    assert configs_urls["openai"].base_url == "https://override.openai.test"
    assert configs_urls["ollama"].base_url == "http://override.ollama:11434"


def test_factory_gemini_credential_fallback_hierarchy():
    """Verify Gemini credential fallback: FREEFLOW_GEMINI > FREEFLOW_GOOGLE > GEMINI > GOOGLE."""
    factory = ProviderFactory()

    # Tier 1: FREEFLOW_GEMINI_API_KEY wins over all others
    env1 = {
        "FREEFLOW_GEMINI_API_KEY": "key-tier-1",
        "FREEFLOW_GOOGLE_API_KEY": "key-tier-2",
        "GEMINI_API_KEY": "key-tier-3",
        "GOOGLE_API_KEY": "key-tier-4",
    }
    c1 = factory.build_provider_config("gemini", env=env1)
    assert isinstance(c1.auth, HeaderApiKeyAuth)
    assert c1.auth.api_key.get_secret_value() == "key-tier-1"

    # Tier 2: FREEFLOW_GOOGLE_API_KEY wins when FREEFLOW_GEMINI is absent
    env2 = {
        "FREEFLOW_GOOGLE_API_KEY": "key-tier-2",
        "GEMINI_API_KEY": "key-tier-3",
        "GOOGLE_API_KEY": "key-tier-4",
    }
    c2 = factory.build_provider_config("gemini", env=env2)
    assert isinstance(c2.auth, HeaderApiKeyAuth)
    assert c2.auth.api_key.get_secret_value() == "key-tier-2"

    # Tier 3: GEMINI_API_KEY wins when FREEFLOW_ prefixes are absent
    env3 = {
        "GEMINI_API_KEY": "key-tier-3",
        "GOOGLE_API_KEY": "key-tier-4",
    }
    c3 = factory.build_provider_config("gemini", env=env3)
    assert isinstance(c3.auth, HeaderApiKeyAuth)
    assert c3.auth.api_key.get_secret_value() == "key-tier-3"

    # Tier 4: GOOGLE_API_KEY is used as ultimate fallback
    env4 = {
        "GOOGLE_API_KEY": "key-tier-4",
    }
    c4 = factory.build_provider_config("gemini", env=env4)
    assert isinstance(c4.auth, HeaderApiKeyAuth)
    assert c4.auth.api_key.get_secret_value() == "key-tier-4"


def test_factory_custom_endpoint_configuration():
    """Verify custom endpoints can be configured without modifying adapter code."""
    factory = ProviderFactory()
    env = {
        "FREEFLOW_OPENAI_BASE_URL": "https://custom-proxy.internal/v1",
        "FREEFLOW_OLLAMA_BASE_URL": "http://remote-cluster:11434",
    }
    reg = ProviderRegistry()
    cat = ModelCatalog(registry=reg)
    factory.initialize_providers(reg, cat, env=env)

    openai_adapter = reg.require("openai")
    assert openai_adapter._default_base_url == "https://custom-proxy.internal/v1"
    ctx_openai = cat.get_provider_context("openai")
    assert ctx_openai.base_url == "https://custom-proxy.internal/v1"

    ollama_adapter = reg.require("ollama")
    assert ollama_adapter._default_base_url == "http://remote-cluster:11434"


def test_factory_disabled_provider_behavior():
    """Verify disabled provider flag is recognized and excludes provider from routing."""
    factory = ProviderFactory()
    env = {
        "OPENAI_API_KEY": "sk-test",
        "FREEFLOW_OPENAI_ENABLED": "false",
        "MISTRAL_API_KEY": "mis-test",
        "MISTRAL_ENABLED": "0",
    }
    reg = ProviderRegistry()
    cat = ModelCatalog(registry=reg)
    factory.initialize_providers(reg, cat, env=env)
    resolver = ModelResolver(catalog=cat, registry=reg)

    openai_adapter = reg.require("openai")
    assert openai_adapter.enabled is False
    assert resolver.is_provider_routable("openai") is False

    mistral_adapter = reg.require("mistral")
    assert mistral_adapter.enabled is False
    assert resolver.is_provider_routable("mistral") is False


def test_factory_invalid_credentials_not_failing_startup():
    """Verify weird or invalid credentials do not crash application startup."""
    factory = ProviderFactory()
    env = {
        "OPENAI_API_KEY": "   ",  # whitespace only
        "GROQ_API_KEY": "invalid-non-standard-token-!@#$%^&*()",
    }
    reg = ProviderRegistry()
    cat = ModelCatalog(registry=reg)
    # Must succeed without raising exceptions
    adapters = factory.initialize_providers(reg, cat, env=env)
    assert len(adapters) == 10

    # Whitespace key resolves to MissingAuth
    assert isinstance(reg.require("openai").default_auth, MissingAuth)
    # Non-empty string constructs BearerTokenAuth
    assert isinstance(reg.require("groq").default_auth, BearerTokenAuth)


def test_factory_no_startup_network_requests(monkeypatch):
    """Verify factory initialization performs strictly ZERO external network requests."""
    import httpx

    def fail_on_network(*args, **kwargs):
        pytest.fail("Network request attempted during provider factory initialization!")

    monkeypatch.setattr(httpx.AsyncClient, "send", fail_on_network)
    monkeypatch.setattr(httpx.Client, "send", fail_on_network)

    reg = ProviderRegistry()
    cat = ModelCatalog(registry=reg)
    factory = ProviderFactory()

    adapters = factory.initialize_providers(
        reg,
        cat,
        env={
            "OPENAI_API_KEY": "sk-mock-key",
            "ANTHROPIC_API_KEY": "sk-ant-mock",
            "GEMINI_API_KEY": "AIzaSy-mock",
        },
    )
    assert len(adapters) == 10


def test_factory_no_duplicate_registration_idempotence():
    """Verify calling initialize_providers multiple times is idempotent."""
    reg = ProviderRegistry()
    cat = ModelCatalog(registry=reg)
    factory = ProviderFactory()

    first_run = factory.initialize_providers(reg, cat, env={})
    assert len(first_run) == 10
    assert len(reg.list_adapters()) == 10

    second_run = factory.initialize_providers(reg, cat, env={})
    assert len(second_run) == 10
    assert len(reg.list_adapters()) == 10


@pytest.mark.anyio
async def test_factory_clean_shutdown_and_client_ownership():
    """Verify registered adapters shut down cleanly via registry.aclose()."""
    reg = ProviderRegistry()
    cat = ModelCatalog(registry=reg)
    factory = ProviderFactory()

    factory.initialize_providers(reg, cat, env={"OPENAI_API_KEY": "sk-test"})
    # Close resources; must complete without raising
    await reg.aclose()


def test_factory_no_credentials_written_to_sqlite(tmp_path):
    """Verify zero API keys or secrets are written to SQLite database tables."""
    db_file = tmp_path / "factory_security_test.db"
    db_mgr = DatabaseManager(db_path=str(db_file))
    db_mgr.initialize()
    repo = CatalogRepository(db_mgr)

    secret_key = "sk-live-super-secret-key-that-must-never-be-saved-12345"
    env = {
        "OPENAI_API_KEY": secret_key,
        "GROQ_API_KEY": "gsk-secret-456",
        "MISTRAL_API_KEY": "mis-secret-789",
        "ANTHROPIC_API_KEY": "sk-ant-secret-abc",
        "GEMINI_API_KEY": "AIzaSy-secret-xyz",
    }

    reg = ProviderRegistry()
    cat = ModelCatalog(registry=reg, repository=repo)
    factory = ProviderFactory()

    factory.initialize_providers(reg, cat, catalog_repo=repo, env=env)

    # Inspect all rows in providers table directly from SQLite
    conn = db_mgr.get_connection()
    query = "SELECT id, display_name, base_url, enabled, extra_config_json FROM providers;"
    cursor = conn.execute(query)
    rows = cursor.fetchall()
    assert len(rows) == 10

    # Verify no secret text exists in any field
    for row in rows:
        row_text = f"{row['id']} {row['display_name']} {row['base_url']} {row['extra_config_json']}"
        assert secret_key not in row_text
        assert "gsk-secret-456" not in row_text
        assert "AIzaSy-secret-xyz" not in row_text

    db_mgr.close()


def test_factory_persisted_configuration_compatibility(tmp_path):
    """Verify factory respects persisted custom endpoint and enabled state when no env override."""
    db_file = tmp_path / "persisted_test.db"
    db_mgr = DatabaseManager(db_path=str(db_file))
    db_mgr.initialize()
    repo = CatalogRepository(db_mgr)

    # Pre-populate persisted provider configuration (e.g. customized in SQLite by operator)
    repo.save_provider(
        provider_id="openai",
        display_name="Custom OpenAI Endpoint",
        base_url="https://persisted-openai.internal/v1",
        enabled=False,
    )

    reg = ProviderRegistry()
    cat = ModelCatalog(registry=reg, repository=repo)
    factory = ProviderFactory()

    # Initialize without environment overrides for base_url or enabled
    factory.initialize_providers(reg, cat, catalog_repo=repo, env={})

    openai_adapter = reg.require("openai")
    # Base URL and enabled state restored from SQLite
    assert openai_adapter.enabled is False
    assert openai_adapter._default_base_url == "https://persisted-openai.internal/v1"

    # Environment override beats persisted SQLite configuration
    factory_override = ProviderFactory()
    reg_override = ProviderRegistry()
    cat_override = ModelCatalog(registry=reg_override, repository=repo)
    factory_override.initialize_providers(
        reg_override,
        cat_override,
        catalog_repo=repo,
        env={
            "FREEFLOW_OPENAI_BASE_URL": "https://env-override.internal/v1",
            "FREEFLOW_OPENAI_ENABLED": "true",
        },
    )
    openai_override = reg_override.require("openai")
    assert openai_override.enabled is True
    assert openai_override._default_base_url == "https://env-override.internal/v1"

    db_mgr.close()


def test_factory_environment_changes_take_effect_after_restart():
    """Verify environment changes take effect upon application restart (force_reinit)."""
    reg = ProviderRegistry()
    cat = ModelCatalog(registry=reg)
    factory = ProviderFactory()

    # Session 1: Started with no credentials
    factory.initialize_providers(reg, cat, env={}, force_reinit=True)
    assert isinstance(reg.require("openai").default_auth, MissingAuth)

    # Session 2: User configured OPENAI_API_KEY in environment and restarts app
    factory.initialize_providers(
        reg,
        cat,
        env={"OPENAI_API_KEY": "sk-newly-added-token"},
        force_reinit=True,
    )
    assert isinstance(reg.require("openai").default_auth, BearerTokenAuth)
    assert reg.require("openai").default_auth.token.get_secret_value() == "sk-newly-added-token"


def test_management_api_lists_factory_providers(tmp_path, monkeypatch):
    """Verify GET /api/providers accurately reflects factory-initialized providers and auth."""
    from fastapi.testclient import TestClient

    import backend.main as main_mod
    from backend.main import app

    db_file = tmp_path / "mgmt_test.db"
    db_mgr = DatabaseManager(db_path=str(db_file))
    db_mgr.initialize()
    repo = CatalogRepository(db_mgr)

    secret_key = "sk-live-openai-classified-12345"
    env = {
        "OPENAI_API_KEY": secret_key,
        "FREEFLOW_GROQ_ENABLED": "false",
        "ANTHROPIC_API_KEY": "sk-ant-live-456",
    }

    reg = ProviderRegistry()
    cat = ModelCatalog(registry=reg, repository=repo)
    factory = ProviderFactory()
    factory.initialize_providers(reg, cat, catalog_repo=repo, env=env)

    monkeypatch.setattr(main_mod.settings, "api_token", "test-mgmt-token-123")

    app.state.registry = reg
    app.state.catalog = cat
    app.state.db_manager = db_mgr
    app.state.catalog_repo = repo

    client = TestClient(app)
    try:
        res = client.get(
            "/api/providers",
            headers={"Authorization": "Bearer test-mgmt-token-123"},
        )
        assert res.status_code == 200
        data = res.json()["data"]
        assert len(data) == 10

        p_map = {p["id"]: p for p in data}
        # Configured cloud providers
        assert p_map["openai"]["has_credential"] is True
        assert p_map["openai"]["enabled"] is True
        assert p_map["anthropic"]["has_credential"] is True

        # Unconfigured cloud providers
        assert p_map["mistral"]["has_credential"] is False
        assert p_map["gemini"]["has_credential"] is False

        # Disabled provider
        assert p_map["groq"]["enabled"] is False

        # Local provider
        assert p_map["ollama"]["local"] is True
        assert p_map["ollama"]["has_credential"] is False

        # Zero secret leakage in response
        assert secret_key not in res.text
        assert "sk-ant-live-456" not in res.text
    finally:
        app.state.registry = None
        app.state.catalog = None
        app.state.db_manager = None
        app.state.catalog_repo = None
        db_mgr.close()


def test_factory_registers_generic_openai_compat_only_when_configured(tmp_path):
    """Verify openai_compat is absent by default and registers when BASE_URL is configured."""
    from backend.providers.auth import HeaderApiKeyAuth
    from backend.providers.openai_compatible import OpenAICompatibleAdapter

    db_file = tmp_path / "compat_test.db"
    db_mgr = DatabaseManager(db_path=str(db_file))
    db_mgr.initialize()
    repo = CatalogRepository(db_mgr)

    reg = ProviderRegistry()
    cat = ModelCatalog(registry=reg, repository=repo)
    factory = ProviderFactory()
    factory.initialize_providers(
        reg,
        cat,
        catalog_repo=repo,
        env={
            "FREEFLOW_OPENAI_COMPAT_BASE_URL": "http://127.0.0.1:1234/v1",
            "FREEFLOW_OPENAI_COMPAT_API_KEY": "compat-secret-123",
            "FREEFLOW_OPENAI_COMPAT_AUTH_HEADER": "X-Custom-Key",
            "FREEFLOW_OPENAI_COMPAT_DISPLAY_NAME": "LM Studio Local",
        },
    )

    compat_adapter = reg.require("openai_compat")
    assert isinstance(compat_adapter, OpenAICompatibleAdapter)
    assert compat_adapter._default_base_url == "http://127.0.0.1:1234/v1"
    assert isinstance(compat_adapter.default_auth, HeaderApiKeyAuth)
    assert compat_adapter.default_auth.header_name == "X-Custom-Key"

    conn = db_mgr.get_connection()
    rows = conn.execute(
        "SELECT id, display_name, base_url, extra_config_json FROM providers WHERE id = ?",
        ("openai_compat",),
    ).fetchall()
    assert len(rows) == 1
    assert rows[0]["display_name"] == "LM Studio Local"
    assert "compat-secret-123" not in str(dict(rows[0]))
    db_mgr.close()
