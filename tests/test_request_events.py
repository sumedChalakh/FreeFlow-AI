"""Hermetic integration tests for metadata-only request_events (P12-T4).

Enforces privacy guarantees (fails if any prompt, response, or secret reaches
SQLite or /api/events), pagination/filtering, and honest null handling for
unknown token counts and unknown model prices.
"""

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from pydantic import SecretStr

import backend.main as main_module
from backend.catalog.service import ModelCatalog
from backend.config import Settings
from backend.db.connection import DatabaseManager
from backend.db.pricing import DEFAULT_PRICES_PATH, load_price_table
from backend.db.repositories import RequestEventRecord, RequestEventRepository
from backend.main import app
from backend.providers.base import (
    ModelCapability,
    ProviderContext,
    ProviderModel,
)
from backend.providers.mock import MockProviderAdapter
from backend.providers.registry import ProviderRegistry
from backend.routing.engine import RoutingEngine

TEST_TOKEN = "p12-t4-secret-bearer-token-do-not-leak"
UPSTREAM_SECRET = "sk-upstream-secret-credential-999999"


def _dump_entire_sqlite_text(db_mgr: DatabaseManager) -> str:
    """Read every cell from every SQLite table to verify zero prompt/secret persistence."""
    conn = db_mgr.get_connection()
    tables = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;"
        ).fetchall()
    ]
    parts: list[str] = []
    for table in tables:
        rows = conn.execute(f"SELECT * FROM {table};").fetchall()  # noqa: S608
        for row in rows:
            parts.append(" | ".join(str(cell) for cell in row))
    return "\n".join(parts)


@pytest.fixture
def isolated_events_env(tmp_path: Path) -> Iterator[dict[str, Any]]:
    """Wire isolated mock providers, catalog, engine, SQLite DB, and PriceTable onto app.state."""
    db_mgr = DatabaseManager(db_path=str(tmp_path / "p12_t4_events.db"))
    db_mgr.initialize()
    event_repo = RequestEventRepository(db_mgr)
    price_table = load_price_table(DEFAULT_PRICES_PATH)

    reg = ProviderRegistry()
    mock_adapter = MockProviderAdapter(
        adapter_id="mock",
        default_reply="SENTINEL_ASSISTANT_REPLY_NEVER_PERSIST",
    )
    gemini_mock = MockProviderAdapter(
        adapter_id="gemini",
        models=[
            ProviderModel(
                id="gemini-2.5-flash-lite",
                provider_id="gemini",
                display_name="Gemini 2.5 Flash-Lite (Mock)",
                capabilities=ModelCapability(
                    supports_streaming=True,
                    supports_tools=True,
                    supports_vision=True,
                    context_window=1_048_576,
                ),
                is_local=False,
            )
        ],
        default_reply="SENTINEL_GEMINI_REPLY_NEVER_PERSIST",
    )
    reg.register(mock_adapter)
    reg.register(gemini_mock)

    cat = ModelCatalog(registry=reg)
    cat.set_provider_context(
        "mock",
        ProviderContext(base_url="http://mock.local"),
    )
    cat.set_provider_context(
        "gemini",
        ProviderContext(
            base_url="https://mock.gemini.local",
            api_key=SecretStr(UPSTREAM_SECRET),
        ),
    )
    asyncio.run(cat.refresh_all())

    engine = RoutingEngine(catalog=cat, registry=reg)

    orig_state = {
        "registry": getattr(app.state, "registry", None),
        "catalog": getattr(app.state, "catalog", None),
        "routing_engine": getattr(app.state, "routing_engine", None),
        "db_manager": getattr(app.state, "db_manager", None),
        "event_repo": getattr(app.state, "event_repo", None),
        "price_table": getattr(app.state, "price_table", None),
        "settings": main_module.settings,
    }

    main_module.settings = Settings(api_token=TEST_TOKEN)
    app.state.registry = reg
    app.state.catalog = cat
    app.state.routing_engine = engine
    app.state.db_manager = db_mgr
    app.state.event_repo = event_repo
    app.state.price_table = price_table

    try:
        yield {
            "client": TestClient(app),
            "db_mgr": db_mgr,
            "event_repo": event_repo,
            "headers": {"Authorization": f"Bearer {TEST_TOKEN}"},
        }
    finally:
        app.state.registry = orig_state["registry"]
        app.state.catalog = orig_state["catalog"]
        app.state.routing_engine = orig_state["routing_engine"]
        app.state.db_manager = orig_state["db_manager"]
        app.state.event_repo = orig_state["event_repo"]
        app.state.price_table = orig_state["price_table"]
        main_module.settings = orig_state["settings"]
        db_mgr.close()


def test_no_prompt_response_or_secret_reaches_db_or_events_api(
    isolated_events_env: dict[str, Any],
) -> None:
    """Fail if any prompt, response, or credential text reaches SQLite or GET /api/events."""
    client: TestClient = isolated_events_env["client"]
    db_mgr: DatabaseManager = isolated_events_env["db_mgr"]
    headers: dict[str, str] = isolated_events_env["headers"]

    user_prompt = "SENTINEL_USER_PROMPT_NEVER_PERSIST_12345"
    system_prompt = "SENTINEL_SYSTEM_PROMPT_NEVER_PERSIST_67890"
    stream_prompt = "SENTINEL_STREAM_PROMPT_NEVER_PERSIST_54321"

    # 1. Non-streaming completion against a priced model
    res_sync = client.post(
        "/v1/chat/completions",
        headers=headers,
        json={
            "model": "gemini:gemini-2.5-flash-lite",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        },
    )
    assert res_sync.status_code == status.HTTP_200_OK

    # 2. Streaming SSE completion
    res_stream = client.post(
        "/v1/chat/completions",
        headers=headers,
        json={
            "model": "mock:mock-chat-v1",
            "stream": True,
            "messages": [{"role": "user", "content": stream_prompt}],
        },
    )
    assert res_stream.status_code == status.HTTP_200_OK
    assert "data: [DONE]" in res_stream.text

    # Inspect EVERY cell in EVERY SQLite table
    db_dump = _dump_entire_sqlite_text(db_mgr)
    forbidden_sentinels = [
        user_prompt,
        system_prompt,
        stream_prompt,
        "SENTINEL_ASSISTANT_REPLY_NEVER_PERSIST",
        "SENTINEL_GEMINI_REPLY_NEVER_PERSIST",
        UPSTREAM_SECRET,
        TEST_TOKEN,
    ]
    for sentinel in forbidden_sentinels:
        assert sentinel not in db_dump, f"Forbidden text leaked to SQLite: {sentinel}"

    # Inspect GET /api/events JSON payload
    ev_res = client.get("/api/events", headers=headers)
    assert ev_res.status_code == status.HTTP_200_OK
    ev_text = ev_res.text
    for sentinel in forbidden_sentinels:
        assert sentinel not in ev_text, f"Forbidden text leaked to /api/events: {sentinel}"

    body = ev_res.json()
    assert body["total"] == 2
    priced_row = next(
        row for row in body["data"] if row["chosen_model"] == "gemini:gemini-2.5-flash-lite"
    )
    assert priced_row["input_tokens"] > 0
    assert priced_row["output_tokens"] > 0
    assert priced_row["simulated_cost_usd"] is not None
    assert priced_row["simulated_cost_usd"] > 0.0
    assert priced_row["outcome_category"] == "success"


def test_unknown_tokens_and_unknown_price_persist_null_never_zero(
    isolated_events_env: dict[str, Any],
) -> None:
    """Unknown token counts and unlisted model prices store SQL NULL / JSON null, never 0."""
    client: TestClient = isolated_events_env["client"]
    db_mgr: DatabaseManager = isolated_events_env["db_mgr"]
    headers: dict[str, str] = isolated_events_env["headers"]

    # 1. Provider omits token usage (mock-no-usage)
    res_no_usage = client.post(
        "/v1/chat/completions",
        headers=headers,
        json={
            "model": "mock:mock-no-usage",
            "messages": [{"role": "user", "content": "No usage test prompt"}],
        },
    )
    assert res_no_usage.status_code == status.HTTP_200_OK

    # 2. Provider supplies token usage, but model has no published price entry (mock-chat-v1)
    res_unpriced = client.post(
        "/v1/chat/completions",
        headers=headers,
        json={
            "model": "mock:mock-chat-v1",
            "messages": [{"role": "user", "content": "Unpriced model test prompt"}],
        },
    )
    assert res_unpriced.status_code == status.HTTP_200_OK

    rows = (
        db_mgr.get_connection()
        .execute(
            "SELECT chosen_model, input_tokens, output_tokens, simulated_cost_usd "
            "FROM request_events ORDER BY rowid ASC;"
        )
        .fetchall()
    )
    assert len(rows) == 2
    assert rows[0][0] == "mock:mock-no-usage"
    assert rows[0][1] is None
    assert rows[0][2] is None
    assert rows[0][3] is None

    assert rows[1][0] == "mock:mock-chat-v1"
    assert rows[1][1] is not None and rows[1][1] > 0
    assert rows[1][2] is not None and rows[1][2] > 0
    assert rows[1][3] is None

    api_res = client.get("/api/events", headers=headers).json()
    assert api_res["summary"]["unknown_cost_count"] == 2
    assert api_res["summary"]["known_simulated_cost_usd"] == 0.0
    for item in api_res["data"]:
        assert item["simulated_cost_usd"] is None


def test_events_pagination_combined_filters_and_error_redaction(
    isolated_events_env: dict[str, Any],
) -> None:
    """Verify combined query filters, pagination boundaries, and failed request persistence."""
    client: TestClient = isolated_events_env["client"]
    repo: RequestEventRepository = isolated_events_env["event_repo"]
    headers: dict[str, str] = isolated_events_env["headers"]

    for i in range(1, 6):
        repo.save_event(
            RequestEventRecord(
                id=f"pg-{i}",
                timestamp=f"2026-12-16T19:10:0{i}+05:30",
                request_id=f"req-{i}",
                chosen_model=(
                    "gemini:gemini-2.5-flash" if i % 2 == 0 else "groq:llama-3.1-8b-instant"
                ),
                chosen_provider="gemini" if i % 2 == 0 else "groq",
                candidate_list=["gemini:gemini-2.5-flash"],
                routing_strategy="default" if i <= 3 else "explicit",
                latency_ms=10.0 * i,
                input_tokens=100 * i,
                output_tokens=50 * i,
                outcome_category="success" if i != 3 else "rate_limit",
                retry_count=1 if i == 3 else 0,
                simulated_cost_usd=0.0001 * i if i != 3 else None,
            )
        )

    # Also trigger a failing routing request with sensitive prompt text
    fail_prompt = "SENTINEL_FAIL_PROMPT_SHOULD_NOT_BE_STORED"
    fail_res = client.post(
        "/v1/chat/completions",
        headers=headers,
        json={
            "model": "nonexistent:model-xyz",
            "messages": [{"role": "user", "content": fail_prompt}],
        },
    )
    assert fail_res.status_code == status.HTTP_404_NOT_FOUND

    page1 = client.get("/api/events?limit=2&offset=0", headers=headers).json()
    page2 = client.get("/api/events?limit=2&offset=2", headers=headers).json()
    page3 = client.get("/api/events?limit=2&offset=4", headers=headers).json()
    assert page1["total"] == 6
    assert len(page1["data"]) == 2
    assert len(page2["data"]) == 2
    assert len(page3["data"]) == 2

    combined = client.get(
        "/api/events?model=groq:llama-3.1-8b-instant&outcome_category=rate_limit&routing_strategy=default",
        headers=headers,
    ).json()
    assert combined["total"] == 1
    assert combined["data"][0]["id"] == "pg-3"

    all_events_text = client.get("/api/events?limit=20", headers=headers).text
    assert fail_prompt not in all_events_text
    assert TEST_TOKEN not in all_events_text
    assert UPSTREAM_SECRET not in all_events_text
