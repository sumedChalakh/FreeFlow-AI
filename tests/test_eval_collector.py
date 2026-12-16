"""Hermetic tests for the resumable live-discovery evaluation collector (P13-T4)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.catalog.service import ModelCatalog
from backend.db.pricing import DEFAULT_PRICES_PATH, load_price_table
from backend.providers.base import (
    ChatChoice,
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatMessage,
    ConnectionHealth,
    ModelCapability,
    ProviderAdapter,
    ProviderContext,
    ProviderModel,
    UsageInfo,
)
from backend.providers.errors import RateLimitError
from backend.providers.registry import ProviderRegistry
from eval.collector import (
    GenerationParams,
    collect_split,
    discover_live_targets,
    load_existing_samples,
    summarize_samples,
)
from eval.offline_seed import DEFAULT_OFFLINE_SEED_DIR
from eval.splits import load_and_verify_split


class ScriptedCollectorMockAdapter(ProviderAdapter):
    """Mock adapter tracking list_models calls, chat calls, and simulated rate limits."""

    def __init__(
        self,
        *,
        provider_id: str,
        models: list[ProviderModel],
        rate_limit_failures: int = 0,
        omit_usage: bool = False,
    ) -> None:
        self._provider_id = provider_id
        self._models = list(models)
        self.rate_limit_failures = rate_limit_failures
        self.omit_usage = omit_usage
        self.list_models_calls = 0
        self.chat_calls = 0

    @property
    def adapter_id(self) -> str:
        return self._provider_id

    async def list_models(self, context: ProviderContext) -> list[ProviderModel]:
        self.list_models_calls += 1
        return list(self._models)

    async def test_connection(self, context: ProviderContext) -> ConnectionHealth:
        return ConnectionHealth(ok=True, latency_ms=1.0)

    async def complete_chat(
        self, context: ProviderContext, request: ChatCompletionRequest
    ) -> ChatCompletionResponse:
        self.chat_calls += 1
        if self.rate_limit_failures > 0:
            self.rate_limit_failures -= 1
            raise RateLimitError(
                "Simulated 429 rate limit",
                provider_id=self._provider_id,
                status_code=429,
            )
        usage = (
            None
            if self.omit_usage
            else UsageInfo(prompt_tokens=20, completion_tokens=5, total_tokens=25)
        )
        return ChatCompletionResponse(
            id=f"cmpl-{self.chat_calls}",
            model=request.model,
            provider_id=self._provider_id,
            choices=[
                ChatChoice(
                    index=0,
                    message=ChatMessage(role="assistant", content="8"),
                    finish_reason="stop",
                )
            ],
            usage=usage,
        )


def test_collector_discovers_models_live_never_from_prices_json() -> None:
    """Collector discovers model IDs strictly from provider.list_models(), not prices.json."""

    async def _run() -> None:
        reg = ProviderRegistry()
        # Notice "ollama:live-custom-unlisted" is NOT in config/prices.json!
        adapter = ScriptedCollectorMockAdapter(
            provider_id="ollama",
            models=[
                ProviderModel(
                    id="live-custom-unlisted",
                    provider_id="ollama",
                    display_name="Live Custom Local",
                    capabilities=ModelCapability(supports_streaming=True),
                    is_local=True,
                )
            ],
        )
        reg.register(adapter)
        cat = ModelCatalog(registry=reg)
        cat.set_provider_context("ollama", ProviderContext(base_url="http://127.0.0.1:11434"))

        targets = await discover_live_targets(cat, providers=["ollama"])
        assert adapter.list_models_calls == 1
        assert [t.composite_id for t in targets] == ["ollama:live-custom-unlisted"]

        # Requesting a model present in prices.json that wasn't discovered live must fail loudly
        with pytest.raises(ValueError, match="not found in live provider discovery"):
            await discover_live_targets(
                cat,
                providers=["ollama"],
                models=["ollama:qwen3.5:0.8b"],
            )

    asyncio.run(_run())


def test_collector_resumes_skips_completed_and_handles_rate_limits(
    tmp_path: Path,
) -> None:
    """Collector skips cached keys on restart, retries rate limits, and separates local cost."""

    async def _run() -> None:
        items = [
            item
            for item in load_and_verify_split(DEFAULT_OFFLINE_SEED_DIR, "dev")
            if item.task_family == "math"
        ]
        assert len(items) == 1

        reg = ProviderRegistry()
        local_adapter = ScriptedCollectorMockAdapter(
            provider_id="ollama",
            models=[
                ProviderModel(
                    id="qwen3.5:0.8b",
                    provider_id="ollama",
                    display_name="Qwen3.5 0.8B",
                    capabilities=ModelCapability(supports_streaming=True),
                    is_local=True,
                )
            ],
        )
        hosted_adapter = ScriptedCollectorMockAdapter(
            provider_id="groq",
            models=[
                ProviderModel(
                    id="llama-3.1-8b-instant",
                    provider_id="groq",
                    display_name="Llama 3.1 8B Instant",
                    capabilities=ModelCapability(supports_streaming=True),
                    is_local=False,
                )
            ],
            rate_limit_failures=1,
        )
        reg.register(local_adapter)
        reg.register(hosted_adapter)

        cat = ModelCatalog(registry=reg)
        cat.set_provider_context("ollama", ProviderContext(base_url="http://127.0.0.1:11434"))
        cat.set_provider_context("groq", ProviderContext(base_url="https://api.groq.com/openai/v1"))

        targets = await discover_live_targets(cat)
        out_file = tmp_path / "collected.jsonl"
        price_table = load_price_table(DEFAULT_PRICES_PATH)

        async def _no_sleep(_sec: float) -> None:
            return None

        samples1 = await collect_split(
            items,
            targets,
            reg,
            cat,
            out_file,
            params=GenerationParams(temperature=0.0, max_tokens=64),
            price_table=price_table,
            sleep_fn=_no_sleep,
        )
        assert len(samples1) == 2
        assert local_adapter.chat_calls == 1
        assert hosted_adapter.chat_calls == 2  # 1 rate-limit + 1 retry success

        by_provider = {s.provider_id: s for s in samples1}
        assert by_provider["groq"].retries_used == 1
        assert by_provider["ollama"].simulated_cost_usd == 0.0
        assert by_provider["groq"].simulated_cost_usd is not None
        assert by_provider["groq"].simulated_cost_usd > 0.0

        # Re-run on same output file -> 0 new calls (100% cache hit)
        samples2 = await collect_split(
            items,
            targets,
            reg,
            cat,
            out_file,
            params=GenerationParams(temperature=0.0, max_tokens=64),
            price_table=price_table,
            sleep_fn=_no_sleep,
        )
        assert len(samples2) == 2
        assert local_adapter.chat_calls == 1
        assert hosted_adapter.chat_calls == 2

        loaded_samples = list(load_existing_samples(out_file).values())
        assert len(loaded_samples) == 2
        summary = summarize_samples(loaded_samples)
        assert summary["local_calls_zero_api_cost"] == 1
        assert summary["hosted_simulated_cost_usd"] > 0.0

    asyncio.run(_run())


def test_collector_records_rate_limit_exhaustion_and_unknown_usage_honestly(
    tmp_path: Path,
) -> None:
    """Rate-limit exhaustion records failure honestly; omitted usage keeps cost None."""

    async def _run() -> None:
        items = load_and_verify_split(DEFAULT_OFFLINE_SEED_DIR, "dev")[:1]
        reg = ProviderRegistry()
        failing = ScriptedCollectorMockAdapter(
            provider_id="gemini",
            models=[
                ProviderModel(
                    id="gemini-2.5-flash-lite",
                    provider_id="gemini",
                    display_name="Gemini 2.5 Flash-Lite",
                    capabilities=ModelCapability(supports_streaming=True),
                    is_local=False,
                )
            ],
            rate_limit_failures=5,
        )
        unknown_usage = ScriptedCollectorMockAdapter(
            provider_id="mock",
            models=[
                ProviderModel(
                    id="mock-no-usage",
                    provider_id="mock",
                    display_name="No Usage",
                    capabilities=ModelCapability(supports_streaming=False),
                    is_local=False,
                )
            ],
            omit_usage=True,
        )
        reg.register(failing)
        reg.register(unknown_usage)

        cat = ModelCatalog(registry=reg)
        cat.set_provider_context("gemini", ProviderContext(base_url="https://mock.gemini"))
        cat.set_provider_context("mock", ProviderContext(base_url="http://mock.local"))
        targets = await discover_live_targets(cat)

        async def _no_sleep(_sec: float) -> None:
            return None

        samples = await collect_split(
            items,
            targets,
            reg,
            cat,
            tmp_path / "honest.jsonl",
            max_rate_limit_retries=1,
            sleep_fn=_no_sleep,
        )
        by_pid = {s.provider_id: s for s in samples}
        assert by_pid["gemini"].success is False
        assert by_pid["gemini"].raw_answer is None
        assert by_pid["gemini"].error_category == "rate_limit"
        assert by_pid["gemini"].retries_used == 1
        assert by_pid["mock"].success is True
        assert by_pid["mock"].input_tokens is None
        assert by_pid["mock"].simulated_cost_usd is None

    asyncio.run(_run())


def test_generation_params_enforces_thinking_token_floor() -> None:
    """Keeping thinking enabled requires max_tokens >= 512; disabling thinking sets hint."""
    with pytest.raises(ValueError, match="max_tokens must be >= 512"):
        GenerationParams(disable_thinking=False, max_tokens=128)

    ok_thinking = GenerationParams(disable_thinking=False, max_tokens=512)
    assert ok_thinking.disable_thinking is False
    ok_disabled = GenerationParams(disable_thinking=True, max_tokens=128)
    assert ok_disabled.disable_thinking is True


def test_collector_records_per_model_thinking_mode_setting(tmp_path: Path) -> None:
    """Each collected sample persists the actual thinking_mode_setting used per model."""
    from eval.collector import resolve_thinking_mode_setting

    assert (
        resolve_thinking_mode_setting("ollama", "qwen3.5:0.8b", disable_thinking=True) == "disabled"
    )
    assert (
        resolve_thinking_mode_setting("ollama", "qwen3.5:0.8b", disable_thinking=False) == "enabled"
    )
    assert (
        resolve_thinking_mode_setting("gemini", "gemini-2.5-flash", disable_thinking=True)
        == "cannot_disable_adapter_omits_toggle"
    )
    assert (
        resolve_thinking_mode_setting(
            "openrouter", "deepseek/deepseek-r1:free", disable_thinking=True
        )
        == "cannot_disable_model_architecture"
    )
    assert (
        resolve_thinking_mode_setting("groq", "llama-3.1-8b-instant", disable_thinking=True)
        == "not_applicable"
    )
