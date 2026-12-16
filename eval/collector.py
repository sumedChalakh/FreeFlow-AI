"""Resumable, rate-limit-aware, cache-keyed evaluation collector (P13-T4).

Discovers target model IDs strictly from live provider model lists via
ModelCatalog / ProviderAdapter.list_models() — never from config/prices.json.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import subprocess
import time
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.catalog.models import CatalogEntry
from backend.catalog.service import ModelCatalog
from backend.config import settings
from backend.db.pricing import (
    DEFAULT_PRICES_PATH,
    PriceTable,
    compute_simulated_cost_usd,
    load_price_table,
)
from backend.providers.base import ChatCompletionRequest, ChatMessage
from backend.providers.credentials import create_credential_store
from backend.providers.errors import ProviderError, RateLimitError
from backend.providers.factory import ProviderFactory
from backend.providers.registry import ProviderRegistry

from .offline_seed import DEFAULT_OFFLINE_SEED_DIR
from .schema import EvalItem, SplitName, TaskFamily
from .splits import load_and_verify_split
from .verifiers import verify_item


class GenerationParams(BaseModel):
    """Canonical generation parameters shared equally across all models in a comparison."""

    model_config = ConfigDict(extra="forbid")

    temperature: float = 0.0
    max_tokens: int = Field(default=512, ge=1)
    top_p: float | None = None
    disable_thinking: bool = True

    @model_validator(mode="after")
    def _enforce_thinking_budget(self) -> GenerationParams:
        if not self.disable_thinking and self.max_tokens < 512:
            raise ValueError(
                "max_tokens must be >= 512 when disable_thinking=False so reasoning tokens "
                "do not truncate final answers"
            )
        return self


class LiveTarget(BaseModel):
    """Live-discovered provider model deployment target."""

    model_config = ConfigDict(extra="forbid")

    composite_id: str
    provider_id: str
    model_id: str
    is_local: bool


class CollectedSample(BaseModel):
    """One resumable cache-keyed collection result for (item, model, params)."""

    model_config = ConfigDict(extra="forbid")

    cache_key: str
    item_id: str
    split: SplitName | None
    task_family: TaskFamily
    prompt_sha256: str
    composite_id: str
    provider_id: str
    model_id: str
    is_local: bool
    thinking_mode_setting: str
    request_params: dict[str, Any]
    collected_at: str
    git_commit: str | None = None
    success: bool
    raw_answer: str | None = None
    latency_ms: float = Field(ge=0.0)
    input_tokens: int | None = None
    output_tokens: int | None = None
    simulated_cost_usd: float | None = None
    error_category: str | None = None
    error_message: str | None = None
    retries_used: int = Field(default=0, ge=0)
    verifier_passed: bool = False
    verifier_score: float = 0.0
    verifier_reason: str = ""


def resolve_thinking_mode_setting(
    provider_id: str, model_id: str, *, disable_thinking: bool
) -> str:
    """Record the actual thinking-mode setting applied for (provider, model)."""
    lower_id = model_id.lower()
    if provider_id == "ollama":
        return "disabled" if disable_thinking else "enabled"
    if provider_id == "gemini" and ("2.5" in lower_id or "thinking" in lower_id or "3" in lower_id):
        return "cannot_disable_adapter_omits_toggle"
    if any(tok in lower_id for tok in ("reasoner", "-r1", "thinking", "o1", "o3")):
        return "cannot_disable_model_architecture"
    return "not_applicable"


def make_cache_key(
    prompt_sha256: str,
    composite_id: str,
    params: GenerationParams,
) -> str:
    """Compute deterministic cache key over (prompt hash, model, params)."""
    payload = json.dumps(
        {
            "prompt_sha256": prompt_sha256,
            "composite_id": composite_id,
            "params": params.model_dump(mode="json", exclude_none=True),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def current_git_commit() -> str | None:
    """Return short current git commit hash if available, else None."""
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode == 0:
            val = proc.stdout.strip()
            return val or None
    except Exception:
        return None
    return None


async def discover_live_targets(
    catalog: ModelCatalog,
    *,
    providers: Sequence[str] | None = None,
    models: Sequence[str] | None = None,
) -> list[LiveTarget]:
    """Discover active targets live from each provider's model list (never prices.json)."""
    provider_filter = [p.strip() for p in providers if p.strip()] if providers else None
    if provider_filter:
        for pid in provider_filter:
            await catalog.refresh_provider(pid)
    else:
        await catalog.refresh_all()

    live_entries: list[CatalogEntry] = catalog.list_entries(include_stale=False)
    if provider_filter:
        allowed_pids = set(provider_filter)
        live_entries = [e for e in live_entries if e.provider_id in allowed_pids]

    by_composite = {e.composite_id: e for e in live_entries}
    if models:
        requested = [m.strip() for m in models if m.strip()]
        missing = [m for m in requested if m not in by_composite]
        if missing:
            available = sorted(by_composite.keys())
            raise ValueError(
                f"Requested model(s) not found in live provider discovery: {missing}. "
                f"Discovered live models: {available}"
            )
        selected = [by_composite[m] for m in requested]
    else:
        selected = sorted(live_entries, key=lambda e: e.composite_id)

    return [
        LiveTarget(
            composite_id=e.composite_id,
            provider_id=e.provider_id,
            model_id=e.model_id,
            is_local=e.is_local,
        )
        for e in selected
    ]


def load_existing_samples(output_path: Path) -> dict[str, CollectedSample]:
    """Load previously saved samples keyed by cache_key for resume."""
    if not output_path.exists():
        return {}
    loaded: dict[str, CollectedSample] = {}
    for line in output_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        sample = CollectedSample.model_validate(json.loads(line))
        loaded[sample.cache_key] = sample
    return loaded


def summarize_samples(samples: Sequence[CollectedSample]) -> dict[str, Any]:
    """Summarize collected accuracy, latency, and separate local vs hosted simulated cost."""
    total = len(samples)
    success_count = sum(1 for s in samples if s.success)
    passed_count = sum(1 for s in samples if s.verifier_passed)
    hosted_known_cost = sum(
        s.simulated_cost_usd for s in samples if not s.is_local and s.simulated_cost_usd is not None
    )
    hosted_unknown_cost = sum(1 for s in samples if not s.is_local and s.simulated_cost_usd is None)
    local_calls = sum(1 for s in samples if s.is_local)
    return {
        "total_calls": total,
        "success_calls": success_count,
        "failed_calls": total - success_count,
        "verified_passed": passed_count,
        "hosted_simulated_cost_usd": round(hosted_known_cost, 10),
        "hosted_unknown_cost_calls": hosted_unknown_cost,
        "local_calls_zero_api_cost": local_calls,
    }


async def collect_split(
    items: Sequence[EvalItem],
    targets: Sequence[LiveTarget],
    registry: ProviderRegistry,
    catalog: ModelCatalog,
    output_path: Path,
    *,
    params: GenerationParams | None = None,
    price_table: PriceTable | None = None,
    max_rate_limit_retries: int = 2,
    base_backoff_seconds: float = 1.0,
    retry_failed: bool = True,
    sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> list[CollectedSample]:
    """Collect responses for (items x live targets), resuming via cache_key."""
    active_params = params or GenerationParams()
    existing = load_existing_samples(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    commit_sha = current_git_commit()

    results: dict[str, CollectedSample] = dict(existing)

    with output_path.open("a", encoding="utf-8") as handle:
        for item in items:
            p_hash = item.prompt_sha256()
            messages: list[ChatMessage] = []
            if item.system_prompt:
                messages.append(ChatMessage(role="system", content=item.system_prompt))
            messages.append(ChatMessage(role="user", content=item.prompt))

            for target in targets:
                ckey = make_cache_key(p_hash, target.composite_id, active_params)
                prev = results.get(ckey)
                if prev is not None and (prev.success or not retry_failed):
                    continue

                thinking_setting = resolve_thinking_mode_setting(
                    target.provider_id,
                    target.model_id,
                    disable_thinking=active_params.disable_thinking,
                )
                adapter = registry.get(target.provider_id)
                ctx = catalog.get_provider_context(target.provider_id)
                if adapter is None or ctx is None:
                    sample = CollectedSample(
                        cache_key=ckey,
                        item_id=item.item_id,
                        split=item.split,
                        task_family=item.task_family,
                        prompt_sha256=p_hash,
                        composite_id=target.composite_id,
                        provider_id=target.provider_id,
                        model_id=target.model_id,
                        is_local=target.is_local,
                        thinking_mode_setting=thinking_setting,
                        request_params=active_params.model_dump(mode="json", exclude_none=True),
                        collected_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        git_commit=commit_sha,
                        success=False,
                        latency_ms=0.0,
                        error_category="unavailable",
                        error_message="Provider adapter or context missing",
                        verifier_passed=False,
                        verifier_score=0.0,
                        verifier_reason="collection_error",
                    )
                    handle.write(sample.model_dump_json() + "\n")
                    handle.flush()
                    results[ckey] = sample
                    continue

                req = ChatCompletionRequest(
                    model=target.model_id,
                    messages=messages,
                    temperature=active_params.temperature,
                    max_tokens=active_params.max_tokens,
                    top_p=active_params.top_p,
                    stream=False,
                    disable_thinking=True if active_params.disable_thinking else None,
                )

                retries_used = 0
                started = time.perf_counter()
                sample_out: CollectedSample | None = None

                while True:
                    try:
                        resp = await adapter.complete_chat(ctx, req)
                        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
                        raw_answer = resp.choices[0].message.content if resp.choices else ""
                        in_tok = resp.usage.prompt_tokens if resp.usage is not None else None
                        out_tok = resp.usage.completion_tokens if resp.usage is not None else None
                        sim_cost = compute_simulated_cost_usd(
                            price_table,
                            chosen_model=target.composite_id,
                            chosen_provider=target.provider_id,
                            input_tokens=in_tok,
                            output_tokens=out_tok,
                        )
                        v_res = verify_item(item, raw_answer)
                        sample_out = CollectedSample(
                            cache_key=ckey,
                            item_id=item.item_id,
                            split=item.split,
                            task_family=item.task_family,
                            prompt_sha256=p_hash,
                            composite_id=target.composite_id,
                            provider_id=target.provider_id,
                            model_id=target.model_id,
                            is_local=target.is_local,
                            thinking_mode_setting=thinking_setting,
                            request_params=active_params.model_dump(mode="json", exclude_none=True),
                            collected_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            git_commit=commit_sha,
                            success=True,
                            raw_answer=raw_answer,
                            latency_ms=latency_ms,
                            input_tokens=in_tok,
                            output_tokens=out_tok,
                            simulated_cost_usd=sim_cost,
                            retries_used=retries_used,
                            verifier_passed=v_res.passed,
                            verifier_score=v_res.score,
                            verifier_reason=v_res.reason,
                        )
                        break
                    except RateLimitError as exc:
                        if retries_used < max_rate_limit_retries:
                            retries_used += 1
                            delay = base_backoff_seconds * (2 ** (retries_used - 1))
                            await sleep_fn(delay)
                            continue
                        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
                        sample_out = CollectedSample(
                            cache_key=ckey,
                            item_id=item.item_id,
                            split=item.split,
                            task_family=item.task_family,
                            prompt_sha256=p_hash,
                            composite_id=target.composite_id,
                            provider_id=target.provider_id,
                            model_id=target.model_id,
                            is_local=target.is_local,
                            thinking_mode_setting=thinking_setting,
                            request_params=active_params.model_dump(mode="json", exclude_none=True),
                            collected_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            git_commit=commit_sha,
                            success=False,
                            latency_ms=latency_ms,
                            error_category=exc.category.value,
                            error_message=exc.message,
                            retries_used=retries_used,
                            verifier_passed=False,
                            verifier_score=0.0,
                            verifier_reason="collection_error",
                        )
                        break
                    except ProviderError as exc:
                        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
                        sample_out = CollectedSample(
                            cache_key=ckey,
                            item_id=item.item_id,
                            split=item.split,
                            task_family=item.task_family,
                            prompt_sha256=p_hash,
                            composite_id=target.composite_id,
                            provider_id=target.provider_id,
                            model_id=target.model_id,
                            is_local=target.is_local,
                            thinking_mode_setting=thinking_setting,
                            request_params=active_params.model_dump(mode="json", exclude_none=True),
                            collected_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            git_commit=commit_sha,
                            success=False,
                            latency_ms=latency_ms,
                            error_category=exc.category.value,
                            error_message=exc.message,
                            retries_used=retries_used,
                            verifier_passed=False,
                            verifier_score=0.0,
                            verifier_reason="collection_error",
                        )
                        break

                handle.write(sample_out.model_dump_json() + "\n")
                handle.flush()
                results[ckey] = sample_out

    return list(results.values())


async def _run_cli(args: argparse.Namespace) -> int:
    split_dir = Path(args.split_dir)
    items = load_and_verify_split(split_dir, args.split)
    if args.limit is not None:
        items = items[: args.limit]

    registry = ProviderRegistry()
    catalog = ModelCatalog(registry=registry)
    ProviderFactory().initialize_providers(
        registry=registry,
        catalog=catalog,
        credential_store=create_credential_store(enabled=settings.enable_credential_store),
    )
    price_table = load_price_table(DEFAULT_PRICES_PATH)

    try:
        provider_list = (
            [p.strip() for p in args.providers.split(",") if p.strip()] if args.providers else None
        )
        model_list = (
            [m.strip() for m in args.models.split(",") if m.strip()] if args.models else None
        )
        targets = await discover_live_targets(
            catalog,
            providers=provider_list,
            models=model_list,
        )
        params = GenerationParams(
            temperature=args.temperature,
            max_tokens=args.max_tokens,
            disable_thinking=not args.allow_thinking,
        )
        samples = await collect_split(
            items,
            targets,
            registry,
            catalog,
            Path(args.output),
            params=params,
            price_table=price_table,
        )
        summary = summarize_samples(samples)
        print(
            json.dumps(
                {
                    "targets_discovered": [t.composite_id for t in targets],
                    "summary": summary,
                },
                indent=2,
            )
        )
        return 0
    finally:
        await registry.aclose()


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for resumable live-discovery evaluation collection."""
    parser = argparse.ArgumentParser(description="FreeFlow AI resumable evaluation collector")
    parser.add_argument("--split-dir", default=str(DEFAULT_OFFLINE_SEED_DIR))
    parser.add_argument("--split", choices=["train", "dev", "test"], default="train")
    parser.add_argument("--output", default="results/collected_samples.jsonl")
    parser.add_argument("--providers", default=None, help="Comma-separated provider IDs")
    parser.add_argument("--models", default=None, help="Comma-separated composite model IDs")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--max-tokens", type=int, default=512)
    parser.add_argument(
        "--allow-thinking",
        action="store_true",
        help="Keep reasoning/thinking mode enabled (requires --max-tokens >= 512)",
    )
    args = parser.parse_args(argv)
    return asyncio.run(_run_cli(args))


if __name__ == "__main__":
    raise SystemExit(main())
