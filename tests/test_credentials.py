"""Hermetic tests for P11-T4 secure credential store abstraction (OQ-005).

Validates:
- Credential store is disabled by default (`FREEFLOW_ENABLE_CREDENTIAL_STORE=false`).
- Disabled store keeps env-only behavior and rejects mutations cleanly.
- Enabled KeyringCredentialStore persists, loads (as SecretStr), and deletes secrets via
  a fake keyring backend without calling any OS keychain or leaking secrets in repr/str/logs.
- Missing `keyring` package fails cleanly without falling back to plaintext SQLite.
- ProviderFactory honors env > credential store precedence and never writes secrets to SQLite.
- Management API GET /api/providers returns `has_credential` without exposing stored secrets.
"""

import pytest
from fastapi.testclient import TestClient

import backend.main as main_mod
from backend.catalog.service import ModelCatalog
from backend.config import Settings
from backend.db import CatalogRepository, DatabaseManager
from backend.providers.auth import BearerTokenAuth, HeaderApiKeyAuth, MissingAuth
from backend.providers.credentials import (
    CredentialStoreDisabledError,
    CredentialStoreUnavailableError,
    EnvOnlyCredentialStore,
    KeyringCredentialStore,
    create_credential_store,
)
from backend.providers.factory import ProviderFactory
from backend.providers.registry import ProviderRegistry


class FakeKeyringBackend:
    """In-memory fake matching keyring.get_password/set_password/delete_password."""

    def __init__(self) -> None:
        self.items: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.items.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.items[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.items.pop((service_name, username), None)


def test_credential_store_disabled_by_default():
    """Verify Settings and create_credential_store default to disabled (env-only)."""
    cfg = Settings(_env_file=None)
    assert cfg.enable_credential_store is False

    store = create_credential_store(enabled=cfg.enable_credential_store)
    assert isinstance(store, EnvOnlyCredentialStore)
    assert store.is_enabled is False
    assert store.get_secret("groq") is None
    assert store.has_secret("groq") is False

    with pytest.raises(CredentialStoreDisabledError):
        store.set_secret("groq", "gsk-never-stored")

    with pytest.raises(CredentialStoreDisabledError):
        store.delete_secret("groq")


def test_keyring_store_crud_and_secret_redaction():
    """Verify enabled KeyringCredentialStore CRUD and zero secret exposure in repr/str."""
    fake = FakeKeyringBackend()
    store = create_credential_store(enabled=True, backend=fake)
    assert isinstance(store, KeyringCredentialStore)
    assert store.is_enabled is True

    secret_val = "AIzaSy-super-secret-keyring-value"
    store.set_secret("gemini", secret_val)

    # Stored under non-plaintext account key
    assert fake.items[("freeflow-ai", "provider:gemini")] == secret_val
    assert store.has_secret("gemini") is True

    loaded = store.get_secret("gemini")
    assert loaded is not None
    assert loaded.get_secret_value() == secret_val
    assert secret_val not in repr(store)
    assert secret_val not in str(store)
    assert secret_val not in repr(loaded)

    # Empty secret rejected
    with pytest.raises(ValueError):
        store.set_secret("gemini", "   ")

    # Delete removes entry safely; deleting missing entry is a no-op
    store.delete_secret("gemini")
    assert store.get_secret("gemini") is None
    store.delete_secret("gemini")


def test_keyring_store_missing_package_raises_clean_error(monkeypatch):
    """Verify missing `keyring` module fails cleanly when store is enabled."""
    import importlib

    def fake_import(name: str):
        if name == "keyring":
            raise ImportError("No module named 'keyring'")
        return importlib.import_module(name)

    monkeypatch.setattr("backend.providers.credentials.importlib.import_module", fake_import)
    store = create_credential_store(enabled=True)
    with pytest.raises(CredentialStoreUnavailableError):
        store.get_secret("groq")


def test_factory_precedence_and_no_sqlite_or_api_secret_leakage(tmp_path, monkeypatch):
    """Verify env beats keyring, disabled store is ignored, and SQLite/API stay secret-free."""
    fake = FakeKeyringBackend()
    enabled_store = create_credential_store(enabled=True, backend=fake)
    gemini_store_secret = "AIzaSy-from-keyring-only"
    groq_store_secret = "gsk-from-keyring-overridden"
    groq_env_secret = "gsk-from-env-wins"
    enabled_store.set_secret("gemini", gemini_store_secret)
    enabled_store.set_secret("groq", groq_store_secret)

    # 1. When disabled (default), keyring secrets MUST be ignored
    disabled_factory = ProviderFactory(credential_store=EnvOnlyCredentialStore())
    cfg_disabled = disabled_factory.build_provider_config("gemini", env={})
    assert isinstance(cfg_disabled.auth, MissingAuth)

    # 2. When enabled, env overrides keyring and keyring fills missing env
    db_file = tmp_path / "cred_test.db"
    db_mgr = DatabaseManager(db_path=str(db_file))
    db_mgr.initialize()
    repo = CatalogRepository(db_mgr)
    reg = ProviderRegistry()
    cat = ModelCatalog(registry=reg, repository=repo)

    enabled_factory = ProviderFactory(credential_store=enabled_store)
    enabled_factory.initialize_providers(
        reg,
        cat,
        catalog_repo=repo,
        env={"FREEFLOW_GROQ_API_KEY": groq_env_secret},
    )

    gemini_auth = reg.require("gemini").default_auth
    groq_auth = reg.require("groq").default_auth
    assert isinstance(gemini_auth, HeaderApiKeyAuth)
    assert gemini_auth.api_key.get_secret_value() == gemini_store_secret
    assert isinstance(groq_auth, BearerTokenAuth)
    assert groq_auth.token.get_secret_value() == groq_env_secret

    # Verify zero secrets persisted in SQLite
    rows = db_mgr.get_connection().execute("SELECT * FROM providers").fetchall()
    row_dump = str([dict(r) for r in rows])
    assert gemini_store_secret not in row_dump
    assert groq_store_secret not in row_dump
    assert groq_env_secret not in row_dump

    # Verify GET /api/providers reports has_credential=True without leaking secrets
    monkeypatch.setattr(main_mod.settings, "api_token", "test-cred-token")
    main_mod.app.state.registry = reg
    main_mod.app.state.catalog = cat
    main_mod.app.state.db_manager = db_mgr
    main_mod.app.state.catalog_repo = repo
    client = TestClient(main_mod.app)
    try:
        res = client.get("/api/providers", headers={"Authorization": "Bearer test-cred-token"})
        assert res.status_code == 200
        assert gemini_store_secret not in res.text
        assert groq_env_secret not in res.text
        providers_map = {p["id"]: p for p in res.json()["data"]}
        assert providers_map["gemini"]["has_credential"] is True
        assert providers_map["groq"]["has_credential"] is True
    finally:
        main_mod.app.state.registry = None
        main_mod.app.state.catalog = None
        main_mod.app.state.db_manager = None
        main_mod.app.state.catalog_repo = None
        db_mgr.close()
