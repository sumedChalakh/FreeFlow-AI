"""SQLite repositories for providers, catalog models, and routing profiles.

Ensures atomic transactions per provider, honest stale restoration on startup,
and zero persistence of sensitive credentials or prompt contents.
"""

import json
import secrets
import time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.catalog.models import CatalogEntry
from backend.logger import logger
from backend.providers.base import ModelCapability, ProviderModel
from backend.routing.models import RoutingProfile

from .connection import DatabaseManager


class RequestEventRecord(BaseModel):
    """Metadata-only request event stored in SQLite (no prompt or response text)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: secrets.token_hex(8))
    timestamp: str = Field(
        default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    )
    request_id: str | None = None
    chosen_model: str | None = None
    chosen_provider: str | None = None
    candidate_list: list[str] = Field(default_factory=list)
    routing_strategy: str = Field(..., min_length=1)
    latency_ms: float = Field(default=0.0, ge=0.0)
    input_tokens: int | None = None
    output_tokens: int | None = None
    outcome_category: str = Field(..., min_length=1)
    retry_count: int = Field(default=0, ge=0)
    simulated_cost_usd: float | None = None


class CatalogRepository:
    """Manages transactional SQLite storage for provider configuration and catalog models."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self.db = db_manager

    def save_provider(
        self,
        provider_id: str,
        display_name: str,
        base_url: str | None = None,
        enabled: bool = True,
        extra_config: dict[str, Any] | None = None,
    ) -> None:
        """Upsert a non-secret provider record."""
        now_str = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        extra_json = json.dumps(extra_config or {})

        sql = """
        INSERT INTO providers (
            id, display_name, base_url, enabled, extra_config_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            display_name=excluded.display_name,
            base_url=excluded.base_url,
            enabled=excluded.enabled,
            extra_config_json=excluded.extra_config_json,
            updated_at=excluded.updated_at;
        """
        with self.db.write_lock:
            conn = self.db.get_connection()
            with conn:
                conn.execute(
                    sql,
                    (
                        provider_id,
                        display_name,
                        base_url,
                        1 if enabled else 0,
                        extra_json,
                        now_str,
                        now_str,
                    ),
                )

    def save_provider_refresh(
        self,
        provider_id: str,
        unique_models: list[ProviderModel],
        omitted_ids: set[str],
        now: float,
    ) -> None:
        """Atomically persist a provider's discovered models and mark omitted models stale.

        Executes inside an atomic transaction. If any error occurs, the transaction rolls
        back completely, preserving the previous committed state in SQLite.
        """
        now_str = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))

        with self.db.write_lock:
            conn = self.db.get_connection()
            with conn:
                # Ensure parent provider record exists to satisfy foreign key constraint
                conn.execute(
                    """
                    INSERT INTO providers (id, display_name, created_at, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(id) DO NOTHING;
                    """,
                    (provider_id, provider_id.capitalize(), now_str, now_str),
                )

                # 1. Mark omitted models stale
                if omitted_ids:
                    placeholders = ",".join("?" for _ in omitted_ids)
                    stale_sql = f"""
                    UPDATE catalog_models
                    SET is_stale = 1, last_checked_at = ?, updated_at = ?
                    WHERE provider_id = ? AND model_id IN ({placeholders});
                    """
                    conn.execute(stale_sql, [now, now_str, provider_id, *list(omitted_ids)])

                # 2. Upsert discovered models
                upsert_sql = """
                INSERT INTO catalog_models (
                    composite_id, provider_id, model_id, display_name, is_local,
                    supports_streaming, supports_tools, supports_vision, context_window,
                    is_stale, last_seen_at, last_checked_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(composite_id) DO UPDATE SET
                    display_name=excluded.display_name,
                    is_local=excluded.is_local,
                    supports_streaming=excluded.supports_streaming,
                    supports_tools=excluded.supports_tools,
                    supports_vision=excluded.supports_vision,
                    context_window=excluded.context_window,
                    is_stale=excluded.is_stale,
                    last_seen_at=excluded.last_seen_at,
                    last_checked_at=excluded.last_checked_at,
                    updated_at=excluded.updated_at;
                """

                for model in unique_models:
                    composite_id = f"{provider_id}:{model.id}"
                    conn.execute(
                        upsert_sql,
                        (
                            composite_id,
                            provider_id,
                            model.id,
                            model.display_name,
                            1 if model.is_local else 0,
                            1 if model.capabilities.supports_streaming else 0,
                            1 if model.capabilities.supports_tools else 0,
                            1 if model.capabilities.supports_vision else 0,
                            model.capabilities.context_window,
                            0,  # is_stale = False
                            now,
                            now,
                            now_str,
                            now_str,
                        ),
                    )

    def mark_provider_stale(self, provider_id: str, now: float) -> None:
        """Mark all models for a provider stale when discovery fails."""
        now_str = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
        with self.db.write_lock:
            conn = self.db.get_connection()
            with conn:
                conn.execute(
                    """
                    UPDATE catalog_models
                    SET is_stale = 1, last_checked_at = ?, updated_at = ?
                    WHERE provider_id = ?;
                    """,
                    (now, now_str, provider_id),
                )

    def load_all_entries(self) -> list[CatalogEntry]:
        """Restore catalog entries from SQLite.

        Safeguard: Restores all persisted entries as STALE (is_stale=True)
        until active discovery runs to confirm current backend availability.
        """
        with self.db.write_lock:
            conn = self.db.get_connection()
            cursor = conn.execute(
                """
                SELECT composite_id, provider_id, model_id, display_name, is_local,
                       supports_streaming, supports_tools, supports_vision, context_window,
                       last_seen_at, last_checked_at
                FROM catalog_models;
                """
            )
            entries: list[CatalogEntry] = []
            for row in cursor.fetchall():
                caps = ModelCapability(
                    supports_streaming=bool(row["supports_streaming"]),
                    supports_tools=bool(row["supports_tools"]),
                    supports_vision=bool(row["supports_vision"]),
                    context_window=row["context_window"],
                )
                entry = CatalogEntry(
                    composite_id=row["composite_id"],
                    provider_id=row["provider_id"],
                    model_id=row["model_id"],
                    display_name=row["display_name"],
                    capabilities=caps,
                    is_local=bool(row["is_local"]),
                    is_stale=True,  # restored as stale on startup until discovery runs
                    last_seen_at=row["last_seen_at"],
                    last_checked_at=row["last_checked_at"],
                )
                entries.append(entry)

        logger.info("Restored catalog entries from SQLite", count=len(entries))
        return entries

    def load_all_providers(self) -> list[dict[str, Any]]:
        """Restore non-secret provider configurations from SQLite."""
        with self.db.write_lock:
            conn = self.db.get_connection()
            cursor = conn.execute(
                """
                SELECT id, display_name, base_url, enabled, extra_config_json
                FROM providers;
                """
            )
            providers: list[dict[str, Any]] = []
            for row in cursor.fetchall():
                extra = {}
                if row["extra_config_json"]:
                    try:
                        extra = json.loads(row["extra_config_json"])
                    except Exception:
                        extra = {}

                providers.append(
                    {
                        "id": row["id"],
                        "display_name": row["display_name"],
                        "base_url": row["base_url"],
                        "enabled": bool(row["enabled"]),
                        "extra_config": extra,
                    }
                )
        return providers

    def save_profile(self, profile: RoutingProfile) -> None:
        """Persist a customized routing profile."""
        now_str = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        candidates_json = json.dumps(profile.candidates)
        req_caps_json = json.dumps(profile.required_capabilities.model_dump())

        sql = """
        INSERT INTO routing_profiles (
            name, description, candidates_json, max_retries, timeout_seconds,
            required_capabilities_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET
            description=excluded.description,
            candidates_json=excluded.candidates_json,
            max_retries=excluded.max_retries,
            timeout_seconds=excluded.timeout_seconds,
            required_capabilities_json=excluded.required_capabilities_json,
            updated_at=excluded.updated_at;
        """
        with self.db.write_lock:
            conn = self.db.get_connection()
            with conn:
                conn.execute(
                    sql,
                    (
                        profile.name,
                        profile.description,
                        candidates_json,
                        profile.max_retries,
                        profile.timeout_seconds,
                        req_caps_json,
                        now_str,
                        now_str,
                    ),
                )

    def load_all_profiles(self) -> list[RoutingProfile]:
        """Restore routing profiles from SQLite."""
        with self.db.write_lock:
            conn = self.db.get_connection()
            cursor = conn.execute(
                """
                SELECT name, description, candidates_json, max_retries,
                       timeout_seconds, required_capabilities_json
                FROM routing_profiles;
                """
            )
            profiles: list[RoutingProfile] = []
            for row in cursor.fetchall():
                candidates = []
                if row["candidates_json"]:
                    try:
                        candidates = json.loads(row["candidates_json"])
                    except Exception:
                        candidates = []

                caps = ModelCapability()
                if row["required_capabilities_json"]:
                    try:
                        caps_data = json.loads(row["required_capabilities_json"])
                        caps = ModelCapability(**caps_data)
                    except Exception:
                        pass

                profiles.append(
                    RoutingProfile(
                        name=row["name"],
                        description=row["description"] or "",
                        candidates=candidates,
                        max_retries=row["max_retries"],
                        timeout_seconds=row["timeout_seconds"],
                        required_capabilities=caps,
                    )
                )

        return profiles


class RequestEventRepository:
    """Manages metadata-only persistence and querying for request_events."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self.db = db_manager

    def save_event(self, event: RequestEventRecord) -> None:
        """Persist a single metadata-only request event."""
        sql = """
        INSERT INTO request_events (
            id, timestamp, request_id, chosen_model, chosen_provider,
            candidate_list_json, routing_strategy, latency_ms,
            input_tokens, output_tokens, outcome_category,
            retry_count, simulated_cost_usd
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """
        candidates_json = json.dumps(event.candidate_list)
        with self.db.write_lock:
            conn = self.db.get_connection()
            with conn:
                conn.execute(
                    sql,
                    (
                        event.id,
                        event.timestamp,
                        event.request_id,
                        event.chosen_model,
                        event.chosen_provider,
                        candidates_json,
                        event.routing_strategy,
                        event.latency_ms,
                        event.input_tokens,
                        event.output_tokens,
                        event.outcome_category,
                        event.retry_count,
                        event.simulated_cost_usd,
                    ),
                )

    def list_events(
        self,
        *,
        chosen_model: str | None = None,
        outcome_category: str | None = None,
        routing_strategy: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[RequestEventRecord], int]:
        """List request events newest-first with optional filters and pagination."""
        clauses: list[str] = []
        params: list[Any] = []
        if chosen_model:
            clauses.append("chosen_model = ?")
            params.append(chosen_model)
        if outcome_category:
            clauses.append("outcome_category = ?")
            params.append(outcome_category)
        if routing_strategy:
            clauses.append("routing_strategy = ?")
            params.append(routing_strategy)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        count_sql = f"SELECT COUNT(*) AS cnt FROM request_events {where_sql};"
        data_sql = f"""
        SELECT id, timestamp, request_id, chosen_model, chosen_provider,
               candidate_list_json, routing_strategy, latency_ms,
               input_tokens, output_tokens, outcome_category,
               retry_count, simulated_cost_usd
        FROM request_events
        {where_sql}
        ORDER BY timestamp DESC, rowid DESC
        LIMIT ? OFFSET ?;
        """

        with self.db.write_lock:
            conn = self.db.get_connection()
            total_row = conn.execute(count_sql, params).fetchone()
            total = int(total_row["cnt"]) if total_row is not None else 0
            cursor = conn.execute(data_sql, [*params, limit, offset])
            items: list[RequestEventRecord] = []
            for row in cursor.fetchall():
                try:
                    cand_list = json.loads(row["candidate_list_json"])
                    if not isinstance(cand_list, list):
                        cand_list = []
                except Exception:
                    cand_list = []
                items.append(
                    RequestEventRecord(
                        id=row["id"],
                        timestamp=row["timestamp"],
                        request_id=row["request_id"],
                        chosen_model=row["chosen_model"],
                        chosen_provider=row["chosen_provider"],
                        candidate_list=[str(c) for c in cand_list],
                        routing_strategy=row["routing_strategy"],
                        latency_ms=float(row["latency_ms"]),
                        input_tokens=row["input_tokens"],
                        output_tokens=row["output_tokens"],
                        outcome_category=row["outcome_category"],
                        retry_count=int(row["retry_count"]),
                        simulated_cost_usd=row["simulated_cost_usd"],
                    )
                )
        return items, total

    def get_summary(self) -> dict[str, Any]:
        """Compute aggregate metadata-only counts and simulated cost summary."""
        sql = """
        SELECT
            COUNT(*) AS total_events,
            SUM(CASE WHEN outcome_category = 'success' THEN 1 ELSE 0 END) AS success_count,
            SUM(CASE WHEN simulated_cost_usd IS NOT NULL THEN simulated_cost_usd ELSE 0.0 END)
                AS known_simulated_cost_usd,
            SUM(CASE WHEN simulated_cost_usd IS NULL THEN 1 ELSE 0 END) AS unknown_cost_count
        FROM request_events;
        """
        with self.db.write_lock:
            conn = self.db.get_connection()
            row = conn.execute(sql).fetchone()
            if row is None:
                return {
                    "total_events": 0,
                    "success_count": 0,
                    "known_simulated_cost_usd": 0.0,
                    "unknown_cost_count": 0,
                }
            return {
                "total_events": int(row["total_events"] or 0),
                "success_count": int(row["success_count"] or 0),
                "known_simulated_cost_usd": float(row["known_simulated_cost_usd"] or 0.0),
                "unknown_cost_count": int(row["unknown_cost_count"] or 0),
            }
