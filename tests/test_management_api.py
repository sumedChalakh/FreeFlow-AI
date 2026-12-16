"""Deterministic unit and integration tests for FreeFlow AI Management API (/api).

Tests all 6 management endpoints:
1. GET /api/providers
2. POST /api/providers/{provider_id}/test
3. GET /api/catalog
4. POST /api/catalog/refresh
5. GET /api/profiles
6. GET /api/diagnostics

Validates Bearer authentication, sanitized error reporting, stale-model tracking,
custom routing profile exposure, and zero secret leakage.
"""

from pathlib import Path

import pytest
from fastapi import status
from fastapi.testclient import TestClient

import backend.main as main_module
from backend.catalog.service import ModelCatalog
from backend.config import Settings
from backend.db.connection import DatabaseManager
from backend.db.repositories import CatalogRepository, RequestEventRecord, RequestEventRepository
from backend.main import app
from backend.management.routes import clear_provider_test_results
from backend.providers.base import (
    ChatCompletionRequest,
    ChatCompletionResponse,
    ConnectionHealth,
    ModelCapability,
    ProviderAdapter,
    ProviderContext,
    ProviderModel,
)
from backend.providers.registry import ProviderRegistry
from backend.routing.engine import RoutingEngine
from backend.routing.models import RoutingProfile

TEST_MANAGEMENT_TOKEN = "mgmt-token-super-secret-xyz987"


class ControllableMockAdapter(ProviderAdapter):
    """Controllable adapter for management API testing."""

    def __init__(
        self,
        provider_id: str,
        models: list[ProviderModel] | None = None,
        *,
        healthy: bool = True,
        latency_ms: float = 15.2,
        error_message: str | None = None,
        unsupported_discovery: bool = False,
    ) -> None:
        self._provider_id = provider_id
        self._models = models or []
        self._healthy = healthy
        self._latency_ms = latency_ms
        self._error_message = error_message
        self._unsupported_discovery = unsupported_discovery
        self.list_called = False
        self.test_called = False

    @property
    def adapter_id(self) -> str:
        return self._provider_id

    async def list_models(self, context: ProviderContext) -> list[ProviderModel]:
        self.list_called = True
        if self._unsupported_discovery:
            from backend.providers.errors import UnsupportedCapabilityError

            raise UnsupportedCapabilityError(
                "Model discovery not supported by provider",
                provider_id=self._provider_id,
            )
        if not self._healthy and self._error_message:
            raise RuntimeError(self._error_message)
        return self._models

    async def test_connection(self, context: ProviderContext) -> ConnectionHealth:
        self.test_called = True
        return ConnectionHealth(
            healthy=self._healthy,
            message=self._error_message or ("Connected" if self._healthy else "Failed"),
            latency_ms=self._latency_ms,
        )

    async def complete_chat(
        self,
        context: ProviderContext,
        request: ChatCompletionRequest,
    ) -> ChatCompletionResponse:
        raise NotImplementedError


@pytest.fixture
def mgmt_setup(tmp_path: Path, monkeypatch):
    """Configures isolated database, catalog, registry, engine, and authenticated client."""
    monkeypatch.setenv("FREEFLOW_API_TOKEN", TEST_MANAGEMENT_TOKEN)
    db_file = str(tmp_path / "mgmt_test.db")
    monkeypatch.setenv("FREEFLOW_DB_PATH", db_file)

    original_settings = main_module.settings
    main_module.settings = Settings()

    db_mgr = DatabaseManager(db_path=db_file)
    db_mgr.initialize()
    repo = CatalogRepository(db_mgr)

    reg = ProviderRegistry()
    mock_model = ProviderModel(
        id="mock-model-1",
        provider_id="mock",
        display_name="Mock Model 1",
        capabilities=ModelCapability(
            supports_streaming=True,
            supports_tools=True,
            supports_vision=False,
            context_window=8192,
        ),
        is_local=False,
    )
    multi_colon_model = ProviderModel(
        id="deepseek-r1:7b:q4_k_m",
        provider_id="ollama",
        display_name="DeepSeek R1 Quantized",
        capabilities=ModelCapability(
            supports_streaming=True,
            supports_tools=False,
            supports_vision=False,
            context_window=None,  # Unknown context window
        ),
        is_local=True,
    )

    mock_adapter = ControllableMockAdapter("mock", [mock_model], healthy=True, latency_ms=12.5)
    ollama_adapter = ControllableMockAdapter(
        "ollama", [multi_colon_model], healthy=True, latency_ms=8.0
    )
    failing_adapter = ControllableMockAdapter(
        "failing", [], healthy=False, latency_ms=50.0, error_message="Connect failed to server"
    )

    reg.register(mock_adapter)
    reg.register(ollama_adapter)
    reg.register(failing_adapter)

    cat = ModelCatalog(registry=reg, repository=repo)
    cat.set_provider_context(
        "mock",
        ProviderContext(base_url="https://api.mock.test", api_key="secret-key-1234"),
    )
    cat.set_provider_context(
        "ollama",
        ProviderContext(base_url="http://127.0.0.1:11434"),
    )

    engine = RoutingEngine(catalog=cat, registry=reg)
    engine.register_profile(
        RoutingProfile(
            name="coding_custom",
            description="Custom profile for coding",
            candidates=["ollama:deepseek-r1:7b:q4_k_m", "mock:mock-model-1"],
            max_retries=3,
            timeout_seconds=45.0,
        )
    )

    # Attach to app state
    app.state.db_manager = db_mgr
    app.state.catalog_repo = repo
    app.state.registry = reg
    app.state.catalog = cat
    app.state.routing_engine = engine

    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_MANAGEMENT_TOKEN}"}
    clear_provider_test_results()

    try:
        yield {
            "client": client,
            "headers": headers,
            "catalog": cat,
            "registry": reg,
            "engine": engine,
            "db_mgr": db_mgr,
            "mock_adapter": mock_adapter,
            "ollama_adapter": ollama_adapter,
            "failing_adapter": failing_adapter,
        }
    finally:
        clear_provider_test_results()
        main_module.settings = original_settings
        app.state.catalog = None
        app.state.routing_engine = None
        app.state.registry = None
        app.state.db_manager = None
        app.state.catalog_repo = None
        db_mgr.close()


# ============================================================================
# 1. Authentication Tests for Management Routes
# ============================================================================


@pytest.mark.parametrize(
    "method,endpoint,payload",
    [
        ("GET", "/api/providers", None),
        ("POST", "/api/providers/mock/test", None),
        ("GET", "/api/catalog", None),
        ("POST", "/api/catalog/refresh", {}),
        ("GET", "/api/profiles", None),
        ("GET", "/api/diagnostics", None),
    ],
)
def test_management_routes_reject_unauthenticated(mgmt_setup, method, endpoint, payload):
    """All 6 management endpoints must reject missing or invalid tokens with HTTP 401."""
    client: TestClient = mgmt_setup["client"]

    # 1. Missing Authorization header
    if payload is not None:
        res1 = client.request(method, endpoint, json=payload)
    else:
        res1 = client.request(method, endpoint)
    assert res1.status_code == status.HTTP_401_UNAUTHORIZED
    assert "error" in res1.json()

    # 2. Invalid Bearer token
    invalid_headers = {"Authorization": "Bearer wrong-token-value"}
    if payload is not None:
        res2 = client.request(method, endpoint, headers=invalid_headers, json=payload)
    else:
        res2 = client.request(method, endpoint, headers=invalid_headers)
    assert res2.status_code == status.HTTP_401_UNAUTHORIZED

    # 3. Non-Bearer authorization scheme
    basic_headers = {"Authorization": "Basic dXNlcjpwYXNz"}
    if payload is not None:
        res3 = client.request(method, endpoint, headers=basic_headers, json=payload)
    else:
        res3 = client.request(method, endpoint, headers=basic_headers)
    assert res3.status_code == status.HTTP_401_UNAUTHORIZED


def test_management_routes_never_echo_token_or_secret(mgmt_setup):
    """Secret tokens must never appear in response payloads or logs."""
    client: TestClient = mgmt_setup["client"]
    bad_token = "VERY_CONFIDENTIAL_TOKEN_LEAK_CHECK"
    res = client.get("/api/providers", headers={"Authorization": f"Bearer {bad_token}"})
    assert res.status_code == status.HTTP_401_UNAUTHORIZED
    assert bad_token not in res.text


# ============================================================================
# 2. Provider Endpoints Tests
# ============================================================================


def test_list_providers_success(mgmt_setup):
    """GET /api/providers accurately lists registered adapters with zero secret leakage."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]
    mock_adapter: ControllableMockAdapter = mgmt_setup["mock_adapter"]

    res = client.get("/api/providers", headers=headers)
    assert res.status_code == status.HTTP_200_OK

    data = res.json()["data"]
    provider_ids = [p["id"] for p in data]
    assert provider_ids == ["failing", "mock", "ollama"]

    # Check mock provider
    mock_info = next(p for p in data if p["id"] == "mock")
    assert mock_info["base_url"] == "https://api.mock.test"
    assert mock_info["has_credential"] is True
    assert mock_info["local"] is False
    # Ensure raw secret key is NOT present
    assert "secret-key-1234" not in res.text

    # Check ollama provider
    ollama_info = next(p for p in data if p["id"] == "ollama")
    assert ollama_info["base_url"] == "http://127.0.0.1:11434"
    assert ollama_info["has_credential"] is False
    assert ollama_info["local"] is True

    # Ensure list_models was NOT called as a side effect
    assert mock_adapter.list_called is False


def test_test_provider_connection_healthy(mgmt_setup):
    """POST /api/providers/{provider_id}/test returns healthy status and latency."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]

    res = client.post("/api/providers/mock/test", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["provider_id"] == "mock"
    assert body["status"] == "healthy"
    assert body["latency_ms"] == 12.5
    assert body["error"] is None


def test_test_provider_connection_unhealthy(mgmt_setup):
    """POST /api/providers/{provider_id}/test returns unhealthy status and sanitized error."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]

    res = client.post("/api/providers/failing/test", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["provider_id"] == "failing"
    assert body["status"] == "unhealthy"
    assert body["error"] == "Connect failed to server"


def test_test_provider_connection_unknown_provider_returns_404(mgmt_setup):
    """POST /api/providers/{provider_id}/test returns 404 for unregistered provider."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]

    res = client.post("/api/providers/non_existent_provider/test", headers=headers)
    assert res.status_code == status.HTTP_404_NOT_FOUND
    assert "not registered" in res.json()["error"]["message"]


# ============================================================================
# 3. Model Catalog Endpoints Tests
# ============================================================================


@pytest.mark.anyio
async def test_get_catalog_and_refresh_workflow(mgmt_setup):
    """GET /api/catalog and POST /api/catalog/refresh handle active, stale, and colon tags."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]

    # 1. Trigger initial refresh
    refresh_res = client.post("/api/catalog/refresh", headers=headers, json={})
    assert refresh_res.status_code == status.HTTP_200_OK
    refresh_data = refresh_res.json()
    assert refresh_data["total_refreshed"] == 3
    assert refresh_data["successful_refreshes"] == 2
    assert refresh_data["failed_refreshes"] == 1

    # 2. Query catalog models
    cat_res = client.get("/api/catalog", headers=headers)
    assert cat_res.status_code == status.HTTP_200_OK
    models = cat_res.json()["data"]
    assert len(models) == 2

    comp_ids = [m["composite_id"] for m in models]
    assert "mock:mock-model-1" in comp_ids
    assert "ollama:deepseek-r1:7b:q4_k_m" in comp_ids

    # Verify multi-colon model details
    multi_col = next(m for m in models if m["composite_id"] == "ollama:deepseek-r1:7b:q4_k_m")
    assert multi_col["model_id"] == "deepseek-r1:7b:q4_k_m"
    assert multi_col["provider_id"] == "ollama"
    assert multi_col["is_local"] is True
    # Unknown context window remains None / null
    assert multi_col["capabilities"]["context_window"] is None
    assert multi_col["is_stale"] is False

    # 3. Test provider filtering query parameter
    filter_res = client.get("/api/catalog?provider_id=mock", headers=headers)
    assert filter_res.status_code == status.HTTP_200_OK
    filtered_models = filter_res.json()["data"]
    assert len(filtered_models) == 1
    assert filtered_models[0]["composite_id"] == "mock:mock-model-1"

    # 4. Refresh single provider
    single_res = client.post("/api/catalog/refresh", headers=headers, json={"provider_id": "mock"})
    assert single_res.status_code == status.HTTP_200_OK
    single_data = single_res.json()
    assert single_data["total_refreshed"] == 1
    assert single_data["successful_refreshes"] == 1

    # 5. Refresh unknown provider returns 404
    unknown_res = client.post(
        "/api/catalog/refresh", headers=headers, json={"provider_id": "ghost"}
    )
    assert unknown_res.status_code == status.HTTP_404_NOT_FOUND


# ============================================================================
# 4. Routing Profiles Endpoint Tests
# ============================================================================


def test_list_profiles_includes_builtin_and_custom(mgmt_setup):
    """GET /api/profiles returns all built-in profiles and custom registered profiles."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]

    res = client.get("/api/profiles", headers=headers)
    assert res.status_code == status.HTTP_200_OK

    data = res.json()["data"]
    profile_names = [p["name"] for p in data]

    # Built-in profiles
    assert "default" in profile_names
    assert "coding" in profile_names
    assert "fast" in profile_names
    assert "reasoning" in profile_names

    # Custom profile
    assert "coding_custom" in profile_names
    custom = next(p for p in data if p["name"] == "coding_custom")
    assert custom["candidates"] == ["ollama:deepseek-r1:7b:q4_k_m", "mock:mock-model-1"]
    assert custom["max_retries"] == 3
    assert custom["timeout_seconds"] == 45.0


# ============================================================================
# 5. Diagnostics Endpoint Tests
# ============================================================================


def test_get_diagnostics_normal_mode(mgmt_setup):
    """GET /api/diagnostics provides sanitized gateway and SQLite WAL metrics."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]

    res = client.get("/api/diagnostics", headers=headers)
    assert res.status_code == status.HTTP_200_OK

    body = res.json()
    assert body["status"] == "ok"
    assert body["database"]["available"] is True
    assert body["database"]["degraded"] is False
    assert body["database"]["mode"] == "wal"
    assert body["database"]["journal_mode"] == "wal"
    assert body["registered_providers_count"] == 3
    assert body["routing_profiles_count"] == 5  # 4 built-in + 1 custom
    assert "token" not in res.text
    assert "secret" not in res.text


def test_get_diagnostics_degraded_mode(mgmt_setup):
    """GET /api/diagnostics accurately and safely reports degraded in-memory mode."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]
    db_mgr: DatabaseManager = mgmt_setup["db_mgr"]

    # Force degraded mode on DatabaseManager
    db_mgr.is_degraded = True
    db_mgr.degraded_reason = "Disk full writing to C:\\FreeFlow\\data.db with token=xyz"

    res = client.get("/api/diagnostics", headers=headers)
    assert res.status_code == status.HTTP_200_OK

    body = res.json()
    assert body["database"]["degraded"] is True
    assert body["database"]["mode"] == "in_memory_fallback"
    # Ensure error reason is sanitized (paths and tokens redacted)
    assert "xyz" not in body["database"]["reason"]
    assert "[REDACTED]" in body["database"]["reason"]
    assert "[PATH]" in body["database"]["reason"]


# ============================================================================
# 6. Operational State Model & Extended Verification Tests
# ============================================================================


def test_list_providers_operational_state_model(mgmt_setup):
    """GET /api/providers accurately reports configuration and independent operational states."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]

    res = client.get("/api/providers", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    data = res.json()["data"]

    for provider in data:
        # Configuration state
        assert provider["configuration_state"] in ("configured", "unconfigured")
        # Connection state defaults to not_tested prior to explicit check
        assert provider["connection_health"] == "not_tested"
        assert provider["last_tested_at"] is None
        assert provider["last_test_result"] is None
        # Discovery state defaults to not_attempted
        assert provider["discovery_state"] == "not_attempted"
        assert isinstance(provider["discovered_models_count"], int)
        assert isinstance(provider["curated_models_count"], int)
        assert isinstance(provider["required_env_vars"], list)

    # Check mock vs ollama configuration state
    mock_item = next(p for p in data if p["id"] == "mock")
    assert mock_item["configuration_state"] == "configured"
    assert mock_item["enabled"] is True

    ollama_item = next(p for p in data if p["id"] == "ollama")
    assert ollama_item["configuration_state"] == "configured"
    assert ollama_item["local"] is True
    assert ollama_item["required_env_vars"] == []


def test_test_provider_disabled_skips_probe_and_preserves_connection_state(mgmt_setup):
    """POST /api/providers/{id}/test on disabled adapter skips probe without fabricating error."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]
    mock_adapter: ControllableMockAdapter = mgmt_setup["mock_adapter"]

    # Explicitly disable adapter
    mock_adapter.enabled = False

    res = client.post("/api/providers/mock/test", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["provider_id"] == "mock"
    assert body["status"] == "disabled"
    assert body["latency_ms"] is None
    assert "disabled" in body["error"].lower()
    # Verify adapter test_connection was never called
    assert mock_adapter.test_called is False

    # Verify connection health remains not_tested and last_tested_at is None
    prov_res = client.get("/api/providers", headers=headers)
    assert prov_res.status_code == status.HTTP_200_OK
    mock_item = next(p for p in prov_res.json()["data"] if p["id"] == "mock")
    assert mock_item["enabled"] is False
    assert mock_item["connection_health"] == "not_tested"
    assert mock_item["last_tested_at"] is None
    assert mock_item["last_test_result"] is None


def test_disabled_provider_test_preserves_previous_genuine_result(mgmt_setup):
    """Testing a disabled provider does not overwrite prior genuine test results."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]
    mock_adapter: ControllableMockAdapter = mgmt_setup["mock_adapter"]

    # 1. Genuine test while enabled
    mock_adapter.enabled = True
    test_1 = client.post("/api/providers/mock/test", headers=headers)
    assert test_1.status_code == status.HTTP_200_OK
    assert test_1.json()["status"] == "healthy"

    prov_1 = client.get("/api/providers", headers=headers)
    mock_1 = next(p for p in prov_1.json()["data"] if p["id"] == "mock")
    assert mock_1["connection_health"] == "healthy"
    orig_tested_at = mock_1["last_tested_at"]
    assert orig_tested_at is not None

    # 2. Disable provider and test again
    mock_adapter.enabled = False
    mock_adapter.test_called = False
    test_2 = client.post("/api/providers/mock/test", headers=headers)
    assert test_2.status_code == status.HTTP_200_OK
    assert test_2.json()["status"] == "disabled"
    assert mock_adapter.test_called is False

    # 3. Verify previous historical result is retained and not overwritten
    prov_2 = client.get("/api/providers", headers=headers)
    mock_2 = next(p for p in prov_2.json()["data"] if p["id"] == "mock")
    assert mock_2["enabled"] is False
    assert mock_2["connection_health"] == "healthy"
    assert mock_2["last_tested_at"] == orig_tested_at


def test_configuration_state_cloud_missing_and_noauth(mgmt_setup):
    """Cloud providers requiring credentials are unconfigured with MissingAuth or NoAuth."""
    from backend.providers.auth import MissingAuth, NoAuth

    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]
    catalog: ModelCatalog = mgmt_setup["catalog"]
    registry: ProviderRegistry = mgmt_setup["registry"]

    # 1. Cloud provider with MissingAuth -> unconfigured
    cloud_missing = ControllableMockAdapter("cloud_missing", healthy=True)
    cloud_missing.is_local = False
    registry.register(cloud_missing)
    catalog.set_provider_context(
        "cloud_missing",
        ProviderContext(
            base_url="https://api.cloud.test",
            auth=MissingAuth(provider_id="cloud_missing"),
        ),
    )

    # 2. Cloud provider with explicit NoAuth -> unconfigured (since cloud requires auth)
    cloud_noauth = ControllableMockAdapter("cloud_noauth", healthy=True)
    cloud_noauth.is_local = False
    registry.register(cloud_noauth)
    catalog.set_provider_context(
        "cloud_noauth",
        ProviderContext(base_url="https://api.cloud2.test", auth=NoAuth()),
    )

    # 3. Disabled but configured provider (separate dimensions)
    disabled_configured = ControllableMockAdapter("dis_conf", healthy=True)
    disabled_configured.is_local = False
    disabled_configured.enabled = False
    registry.register(disabled_configured)
    catalog.set_provider_context(
        "dis_conf",
        ProviderContext(base_url="https://api.cloud3.test", api_key="secret-key-abc"),
    )

    res = client.get("/api/providers", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    providers = {p["id"]: p for p in res.json()["data"]}

    # Cloud with MissingAuth is unconfigured
    assert providers["cloud_missing"]["configuration_state"] == "unconfigured"
    assert providers["cloud_missing"]["has_credential"] is False

    # Cloud with NoAuth is unconfigured because it requires credentials
    assert providers["cloud_noauth"]["configuration_state"] == "unconfigured"
    assert providers["cloud_noauth"]["has_credential"] is False

    # Ollama with NoAuth remains configured
    assert providers["ollama"]["configuration_state"] == "configured"
    assert providers["ollama"]["local"] is True

    # Disabled but configured provider maintains both independent states
    assert providers["dis_conf"]["enabled"] is False
    assert providers["dis_conf"]["configuration_state"] == "configured"
    assert providers["dis_conf"]["has_credential"] is True


def test_discovery_failure_preserves_stored_models_and_marks_stale(mgmt_setup):
    """Failed discovery preserves prior models marked stale without silently succeeding."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]
    catalog: ModelCatalog = mgmt_setup["catalog"]
    registry: ProviderRegistry = mgmt_setup["registry"]

    m1 = ProviderModel(id="temp-m1", provider_id="flaky_prov", display_name="Temp Model 1")
    flaky_adapter = ControllableMockAdapter("flaky_prov", models=[m1], healthy=True)
    registry.register(flaky_adapter)
    catalog.set_provider_context("flaky_prov", ProviderContext(base_url="http://flaky.test"))

    # 1. Initial successful discovery
    res_1 = client.post("/api/catalog/refresh", headers=headers, json={"provider_id": "flaky_prov"})
    assert res_1.status_code == status.HTTP_200_OK
    assert res_1.json()["results"][0]["discovery_state"] == "success"

    cat_1 = client.get("/api/catalog?provider_id=flaky_prov", headers=headers)
    assert len(cat_1.json()["data"]) == 1
    assert cat_1.json()["data"][0]["is_stale"] is False

    # 2. Subsequent discovery fails with network error
    flaky_adapter._healthy = False
    flaky_adapter._error_message = "Connection refused to upstream daemon"

    res_2 = client.post("/api/catalog/refresh", headers=headers, json={"provider_id": "flaky_prov"})
    assert res_2.status_code == status.HTTP_200_OK
    summary_2 = res_2.json()["results"][0]
    assert summary_2["success"] is False
    assert summary_2["discovery_state"] == "failed"

    # 3. Model preserved in catalog and marked stale
    cat_2 = client.get("/api/catalog?provider_id=flaky_prov", headers=headers)
    models_2 = cat_2.json()["data"]
    assert len(models_2) == 1
    assert models_2[0]["is_stale"] is True

    # 4. In GET /api/providers, discovery_state reflects failed and counts do not double-count
    prov_res = client.get("/api/providers", headers=headers)
    flaky_info = next(p for p in prov_res.json()["data"] if p["id"] == "flaky_prov")
    assert flaky_info["discovery_state"] == "failed"
    assert flaky_info["discovered_models_count"] == 1
    assert flaky_info["curated_models_count"] == 0


def test_connection_test_updates_provider_operational_state(mgmt_setup):
    """Connection tests update gateway in-memory state and reflect on subsequent listings."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]

    # 1. Initially not_tested
    res_before = client.get("/api/providers", headers=headers)
    mock_before = next(p for p in res_before.json()["data"] if p["id"] == "mock")
    assert mock_before["connection_health"] == "not_tested"

    # 2. Test healthy provider
    test_res = client.post("/api/providers/mock/test", headers=headers)
    assert test_res.status_code == status.HTTP_200_OK

    # 3. Verify state updated on GET /api/providers
    res_after = client.get("/api/providers", headers=headers)
    mock_item = next(p for p in res_after.json()["data"] if p["id"] == "mock")
    assert mock_item["connection_health"] == "healthy"
    assert mock_item["last_test_result"] == "healthy"
    assert mock_item["last_tested_at"] is not None
    assert mock_item["last_test_error"] is None

    # 4. Test failing provider
    test_fail = client.post("/api/providers/failing/test", headers=headers)
    assert test_fail.status_code == status.HTTP_200_OK

    res_fail = client.get("/api/providers", headers=headers)
    failing_item = next(p for p in res_fail.json()["data"] if p["id"] == "failing")
    assert failing_item["connection_health"] == "unhealthy"
    assert failing_item["last_test_result"] == "unhealthy"
    assert "Connect failed" in failing_item["last_test_error"]


def test_catalog_refresh_operational_discovery_states(mgmt_setup):
    """Catalog refresh records success, empty_success, failed, and unsupported states."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]
    registry: ProviderRegistry = mgmt_setup["registry"]

    # Add an empty provider and an unsupported provider to registry
    empty_adapter = ControllableMockAdapter("empty_prov", models=[], healthy=True)
    unsupported_adapter = ControllableMockAdapter(
        "unsupp_prov", healthy=True, unsupported_discovery=True
    )
    registry.register(empty_adapter)
    registry.register(unsupported_adapter)

    # 1. Refresh mock provider (success with models)
    res_mock = client.post("/api/catalog/refresh", headers=headers, json={"provider_id": "mock"})
    assert res_mock.status_code == status.HTTP_200_OK
    summary_mock = res_mock.json()["results"][0]
    assert summary_mock["discovery_state"] == "success"
    assert summary_mock["models_count"] == 1
    assert summary_mock["discovered_count"] == 1
    assert summary_mock["curated_count"] == 0

    # 2. Refresh empty provider (empty_success)
    res_empty = client.post(
        "/api/catalog/refresh", headers=headers, json={"provider_id": "empty_prov"}
    )
    assert res_empty.status_code == status.HTTP_200_OK
    summary_empty = res_empty.json()["results"][0]
    assert summary_empty["discovery_state"] == "empty_success"
    assert summary_empty["models_count"] == 0

    # 3. Refresh failing provider (failed)
    res_fail = client.post("/api/catalog/refresh", headers=headers, json={"provider_id": "failing"})
    assert res_fail.status_code == status.HTTP_200_OK
    summary_fail = res_fail.json()["results"][0]
    assert summary_fail["discovery_state"] == "failed"
    assert summary_fail["success"] is False

    # 4. Refresh unsupported provider (unsupported)
    res_unsupp = client.post(
        "/api/catalog/refresh", headers=headers, json={"provider_id": "unsupp_prov"}
    )
    assert res_unsupp.status_code == status.HTTP_200_OK
    summary_unsupp = res_unsupp.json()["results"][0]
    assert summary_unsupp["discovery_state"] == "unsupported"


def test_catalog_models_is_curated_flag_exposure(mgmt_setup):
    """GET /api/catalog distinguishes live-discovered models from curated models."""
    client: TestClient = mgmt_setup["client"]
    headers = mgmt_setup["headers"]
    registry: ProviderRegistry = mgmt_setup["registry"]

    # Register provider with both curated and dynamic models
    curated_model = ProviderModel(
        id="curated-m1",
        provider_id="mixed_prov",
        display_name="Curated Model 1",
        is_curated=True,
    )
    live_model = ProviderModel(
        id="live-m2",
        provider_id="mixed_prov",
        display_name="Live Model 2",
        is_curated=False,
    )
    mixed_adapter = ControllableMockAdapter(
        "mixed_prov", models=[curated_model, live_model], healthy=True
    )
    registry.register(mixed_adapter)

    # Refresh provider
    refresh_res = client.post(
        "/api/catalog/refresh", headers=headers, json={"provider_id": "mixed_prov"}
    )
    assert refresh_res.status_code == status.HTTP_200_OK

    # Inspect catalog models
    cat_res = client.get("/api/catalog?provider_id=mixed_prov", headers=headers)
    assert cat_res.status_code == status.HTTP_200_OK
    models = cat_res.json()["data"]
    assert len(models) == 2

    m_curated = next(m for m in models if m["model_id"] == "curated-m1")
    assert m_curated["is_curated"] is True

    m_live = next(m for m in models if m["model_id"] == "live-m2")
    assert m_live["is_curated"] is False

    # Inspect provider counts in GET /api/providers
    prov_res = client.get("/api/providers", headers=headers)
    mixed_info = next(p for p in prov_res.json()["data"] if p["id"] == "mixed_prov")
    assert mixed_info["discovered_models_count"] == 1
    assert mixed_info["curated_models_count"] == 1


def test_all_six_providers_operational_metadata_with_factory(tmp_path, monkeypatch):
    """Factory initialized application lists all 6 providers with safe operational guidance."""
    from backend.catalog.service import ModelCatalog as NewCatalog
    from backend.db.connection import DatabaseManager as NewDbMgr
    from backend.db.repositories import CatalogRepository as NewRepo
    from backend.providers.factory import ProviderFactory
    from backend.providers.registry import ProviderRegistry as NewReg

    token = "all-six-test-token"
    monkeypatch.setenv("FREEFLOW_API_TOKEN", token)
    orig_settings = main_module.settings
    main_module.settings = Settings()

    db_file = str(tmp_path / "all_six.db")
    db_mgr = NewDbMgr(db_path=db_file)
    db_mgr.initialize()
    repo = NewRepo(db_mgr)

    test_reg = NewReg()
    test_cat = NewCatalog(registry=test_reg, repository=repo)

    # Initialize all 6 providers with fresh factory (no cloud keys configured)
    factory = ProviderFactory()
    factory.initialize_providers(test_reg, test_cat, catalog_repo=repo, env={})

    orig_reg = getattr(app.state, "registry", None)
    orig_cat = getattr(app.state, "catalog", None)
    orig_db = getattr(app.state, "db_manager", None)
    orig_repo = getattr(app.state, "catalog_repo", None)

    app.state.registry = test_reg
    app.state.catalog = test_cat
    app.state.db_manager = db_mgr
    app.state.catalog_repo = repo
    clear_provider_test_results()

    try:
        with TestClient(app) as test_client:
            res = test_client.get("/api/providers", headers={"Authorization": f"Bearer {token}"})
            assert res.status_code == status.HTTP_200_OK
            data = res.json()["data"]

            provider_ids = [p["id"] for p in data]
            assert sorted(provider_ids) == [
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

            # Verify cloud providers report unconfigured with guidance
            cloud_ids = [
                "anthropic",
                "deepseek",
                "gemini",
                "groq",
                "mistral",
                "openai",
                "openrouter",
                "perplexity",
                "together",
            ]
            for cloud_id in cloud_ids:
                cp = next(p for p in data if p["id"] == cloud_id)
                assert cp["local"] is False
                assert cp["configuration_state"] == "unconfigured"
                assert cp["has_credential"] is False
                assert cp["connection_health"] == "not_tested"
                assert len(cp["required_env_vars"]) > 0
                # Ensure FREEFLOW_ prefixed variable is suggested
                assert any("FREEFLOW_" in v for v in cp["required_env_vars"])

            # Verify Ollama reports configured local provider with no missing cloud credentials
            ollama = next(p for p in data if p["id"] == "ollama")
            assert ollama["local"] is True
            assert ollama["configuration_state"] == "configured"
            assert ollama["required_env_vars"] == []
    finally:
        app.state.registry = orig_reg
        app.state.catalog = orig_cat
        app.state.db_manager = orig_db
        app.state.catalog_repo = orig_repo
        main_module.settings = orig_settings
        clear_provider_test_results()
        db_mgr.close()


def test_get_events_auth_filtering_pagination_and_unknown_cost(tmp_path: Path) -> None:
    """Verify GET /api/events enforces auth, filters, paginates, and stays metadata-only."""
    unauth = TestClient(app)
    assert unauth.get("/api/events").status_code == status.HTTP_401_UNAUTHORIZED

    db_mgr = DatabaseManager(db_path=str(tmp_path / "events_mgmt.db"))
    db_mgr.initialize()
    repo = RequestEventRepository(db_mgr)
    repo.save_event(
        RequestEventRecord(
            id="e1",
            timestamp="2026-12-16T19:00:01+05:30",
            request_id="r1",
            chosen_model="gemini:gemini-2.5-flash-lite",
            chosen_provider="gemini",
            candidate_list=["gemini:gemini-2.5-flash-lite"],
            routing_strategy="default",
            latency_ms=42.0,
            input_tokens=1000,
            output_tokens=500,
            outcome_category="success",
            retry_count=0,
            simulated_cost_usd=0.0003,
        )
    )
    repo.save_event(
        RequestEventRecord(
            id="e2",
            timestamp="2026-12-16T19:00:02+05:30",
            request_id="r2",
            chosen_model="groq:llama-3.1-8b-instant",
            chosen_provider="groq",
            candidate_list=["groq:llama-3.1-8b-instant"],
            routing_strategy="explicit",
            latency_ms=15.0,
            input_tokens=None,
            output_tokens=None,
            outcome_category="rate_limit",
            retry_count=1,
            simulated_cost_usd=None,
        )
    )
    repo.save_event(
        RequestEventRecord(
            id="e3",
            timestamp="2026-12-16T19:00:03+05:30",
            request_id="r3",
            chosen_model="gemini:gemini-2.5-flash-lite",
            chosen_provider="gemini",
            candidate_list=["gemini:gemini-2.5-flash-lite"],
            routing_strategy="default",
            latency_ms=30.0,
            input_tokens=2000,
            output_tokens=1000,
            outcome_category="success",
            retry_count=0,
            simulated_cost_usd=0.0006,
        )
    )

    orig_event_repo = getattr(app.state, "event_repo", None)
    orig_settings = main_module.settings
    main_module.settings = Settings(api_token=TEST_MANAGEMENT_TOKEN)
    app.state.event_repo = repo

    try:
        headers = {"Authorization": f"Bearer {TEST_MANAGEMENT_TOKEN}"}
        client = TestClient(app)

        res = client.get("/api/events?limit=2&offset=0", headers=headers)
        assert res.status_code == status.HTTP_200_OK
        body = res.json()
        assert body["total"] == 3
        assert body["limit"] == 2
        assert body["offset"] == 0
        assert [row["id"] for row in body["data"]] == ["e3", "e2"]
        assert body["summary"]["total_events"] == 3
        assert body["summary"]["success_count"] == 2
        assert body["summary"]["unknown_cost_count"] == 1
        assert body["summary"]["known_simulated_cost_usd"] == pytest.approx(0.0009)
        assert body["summary"]["cost_label"] == "Simulated cost at published prices"

        for row in body["data"]:
            assert "prompt" not in row
            assert "response" not in row
            assert "messages" not in row

        # Filter by outcome_category
        res_rl = client.get("/api/events?outcome_category=rate_limit", headers=headers)
        assert res_rl.status_code == status.HTTP_200_OK
        rl_body = res_rl.json()
        assert rl_body["total"] == 1
        assert rl_body["data"][0]["id"] == "e2"
        assert rl_body["data"][0]["input_tokens"] is None
        assert rl_body["data"][0]["simulated_cost_usd"] is None

        # Filter by model + pagination offset=1
        res_mod = client.get(
            "/api/events?model=gemini:gemini-2.5-flash-lite&limit=1&offset=1",
            headers=headers,
        )
        assert res_mod.status_code == status.HTTP_200_OK
        mod_body = res_mod.json()
        assert mod_body["total"] == 2
        assert [row["id"] for row in mod_body["data"]] == ["e1"]
    finally:
        app.state.event_repo = orig_event_repo
        main_module.settings = orig_settings
        db_mgr.close()
