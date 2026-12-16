"""Secure credential store abstraction for FreeFlow AI (OQ-005).

Feature-flagged OFF by default (`FREEFLOW_ENABLE_CREDENTIAL_STORE=false`), keeping
environment variables as the active default. When explicitly enabled, delegates to
the OS credential manager (e.g. Windows Credential Manager via `keyring`) without
ever storing plaintext secrets in SQLite, GET responses, or logs.
"""

from __future__ import annotations

import importlib
from abc import ABC, abstractmethod
from typing import Any, Protocol

from pydantic import SecretStr

DEFAULT_SERVICE_NAME = "freeflow-ai"


class CredentialStoreError(Exception):
    """Base error raised by credential store operations."""


class CredentialStoreDisabledError(CredentialStoreError):
    """Raised when a mutating operation is attempted while the store is disabled."""


class CredentialStoreUnavailableError(CredentialStoreError):
    """Raised when the configured OS credential backend (e.g. keyring) is unavailable."""


class KeyringBackend(Protocol):
    """Minimal protocol matching python-keyring's backend surface."""

    def get_password(self, service_name: str, username: str) -> str | None:
        """Retrieve a stored secret, or None if absent."""
        ...

    def set_password(self, service_name: str, username: str, password: str) -> None:
        """Persist a secret in the OS credential store."""
        ...

    def delete_password(self, service_name: str, username: str) -> None:
        """Remove a secret from the OS credential store."""
        ...


class CredentialStore(ABC):
    """Abstract interface for optional local credential persistence."""

    @property
    @abstractmethod
    def is_enabled(self) -> bool:
        """Whether credential store reads/writes are enabled."""
        ...

    @abstractmethod
    def get_secret(self, provider_id: str) -> SecretStr | None:
        """Retrieve provider secret as SecretStr if present and enabled."""
        ...

    @abstractmethod
    def set_secret(self, provider_id: str, secret: str | SecretStr) -> None:
        """Persist provider secret securely."""
        ...

    @abstractmethod
    def delete_secret(self, provider_id: str) -> None:
        """Delete provider secret if present."""
        ...

    def has_secret(self, provider_id: str) -> bool:
        """Return whether a non-empty secret exists without exposing its value."""
        secret = self.get_secret(provider_id)
        return secret is not None and bool(secret.get_secret_value().strip())


class EnvOnlyCredentialStore(CredentialStore):
    """Disabled-by-default credential store enforcing env-only configuration."""

    @property
    def is_enabled(self) -> bool:
        return False

    def get_secret(self, provider_id: str) -> SecretStr | None:
        return None

    def set_secret(self, provider_id: str, secret: str | SecretStr) -> None:
        raise CredentialStoreDisabledError(
            "Credential store is disabled (FREEFLOW_ENABLE_CREDENTIAL_STORE=false); "
            "configure API keys via environment variables."
        )

    def delete_secret(self, provider_id: str) -> None:
        raise CredentialStoreDisabledError(
            "Credential store is disabled (FREEFLOW_ENABLE_CREDENTIAL_STORE=false)."
        )

    def __repr__(self) -> str:
        return "EnvOnlyCredentialStore(enabled=False)"

    def __str__(self) -> str:
        return self.__repr__()


class KeyringCredentialStore(CredentialStore):
    """OS credential-manager store backed by `keyring` (Windows Credential Manager)."""

    def __init__(
        self,
        *,
        service_name: str = DEFAULT_SERVICE_NAME,
        backend: KeyringBackend | None = None,
    ) -> None:
        self._service_name = service_name
        self._backend = backend

    @property
    def is_enabled(self) -> bool:
        return True

    def _resolve_backend(self) -> KeyringBackend:
        if self._backend is not None:
            return self._backend
        try:
            mod: Any = importlib.import_module("keyring")
        except ImportError as exc:
            raise CredentialStoreUnavailableError(
                "OS keyring backend requested but 'keyring' package is not installed."
            ) from exc
        self._backend = mod
        return mod  # type: ignore[no-any-return]

    @staticmethod
    def _account_name(provider_id: str) -> str:
        clean = provider_id.strip().lower()
        if not clean:
            raise ValueError("provider_id must not be empty")
        return f"provider:{clean}"

    def get_secret(self, provider_id: str) -> SecretStr | None:
        backend = self._resolve_backend()
        raw = backend.get_password(self._service_name, self._account_name(provider_id))
        if raw is None or not raw.strip():
            return None
        return SecretStr(raw.strip())

    def set_secret(self, provider_id: str, secret: str | SecretStr) -> None:
        raw = secret.get_secret_value() if isinstance(secret, SecretStr) else secret
        if not raw or not raw.strip():
            raise ValueError("Credential secret must not be empty")
        backend = self._resolve_backend()
        backend.set_password(self._service_name, self._account_name(provider_id), raw.strip())

    def delete_secret(self, provider_id: str) -> None:
        backend = self._resolve_backend()
        account = self._account_name(provider_id)
        if backend.get_password(self._service_name, account) is None:
            return
        backend.delete_password(self._service_name, account)

    def __repr__(self) -> str:
        return f"KeyringCredentialStore(service_name={self._service_name!r}, enabled=True)"

    def __str__(self) -> str:
        return self.__repr__()


def create_credential_store(
    enabled: bool = False,
    *,
    service_name: str = DEFAULT_SERVICE_NAME,
    backend: KeyringBackend | None = None,
) -> CredentialStore:
    """Construct the configured CredentialStore (disabled / env-only by default)."""
    if not enabled:
        return EnvOnlyCredentialStore()
    return KeyringCredentialStore(service_name=service_name, backend=backend)
