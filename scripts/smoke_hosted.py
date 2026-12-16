"""Manual opt-in smoke test for hosted providers (owner-run only).

Reads credentials from environment variables and an optional local .env file
without ever printing, logging, or exposing keys, headers, or payloads.
Outputs strictly one line per provider:
  <provider>: OK
  <provider>: failed (<ErrorType>)
"""

from __future__ import annotations

import argparse
import asyncio
import os
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TextIO

from backend.providers.base import (
    ChatCompletionRequest,
    ChatMessage,
    ProviderAdapter,
    ProviderContext,
)
from backend.providers.errors import ProviderError
from backend.providers.factory import ProviderFactory

DEFAULT_PRIMARY_PROVIDERS: tuple[str, ...] = ("gemini", "groq")
_FALLBACK_CHAT_MODELS: dict[str, str] = {
    "gemini": "gemini-2.5-flash",
    "groq": "llama-3.1-8b-instant",
    "openrouter": "openrouter/free",
}


def load_env_map(
    env_file: Path | None = Path(".env"),
    base_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Load env vars from .env (if present) merged with process environment.

    Process environment variables take precedence over .env values.
    """
    merged: dict[str, str] = {}
    if env_file is not None and env_file.is_file():
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
                val = val[1:-1]
            if key:
                merged[key] = val

    source_env = base_env if base_env is not None else os.environ
    merged.update(source_env)
    return merged


async def check_provider(
    provider_id: str,
    env_map: Mapping[str, str],
    *,
    run_chat: bool = False,
    model_override: str | None = None,
    timeout_seconds: float = 15.0,
    adapter_factory: Callable[[str, Mapping[str, str]], ProviderAdapter] | None = None,
) -> tuple[bool, str | None]:
    """Run a single provider smoke check, returning (ok, error_type_name)."""
    adapter: ProviderAdapter | None = None
    try:
        if adapter_factory is not None:
            adapter = adapter_factory(provider_id, env_map)
            auth = getattr(adapter, "default_auth", None)
            if auth is not None and not getattr(auth, "has_credentials", True):
                return False, "MissingCredentials"
        else:
            factory = ProviderFactory()
            cfg = factory.build_provider_config(provider_id, env=env_map)
            if not cfg.auth.has_credentials:
                return False, "MissingCredentials"
            adapter = factory.create_adapter(cfg)

        ctx = ProviderContext(timeout_seconds=timeout_seconds)
        models = await adapter.list_models(ctx)

        if run_chat:
            target_model = (
                model_override
                or (models[0].id if models else None)
                or _FALLBACK_CHAT_MODELS.get(provider_id)
            )
            if not target_model:
                return False, "NoModelsAvailable"
            await adapter.complete_chat(
                ctx,
                ChatCompletionRequest(
                    model=target_model,
                    messages=[ChatMessage(role="user", content="Reply with OK.")],
                    max_tokens=16,
                ),
            )
        return True, None
    except ProviderError as exc:
        return False, type(exc).__name__
    except Exception as exc:
        return False, type(exc).__name__
    finally:
        if adapter is not None:
            close_fn = getattr(adapter, "aclose", None)
            if close_fn is not None:
                await close_fn()


async def run_smoke(
    providers: Sequence[str],
    env_map: Mapping[str, str],
    *,
    run_chat: bool = False,
    model_override: str | None = None,
    timeout_seconds: float = 15.0,
    stream: TextIO | None = None,
    adapter_factory: Callable[[str, Mapping[str, str]], ProviderAdapter] | None = None,
) -> int:
    """Execute smoke checks and print strictly 'provider: OK/failed (error type)'."""
    all_ok = True
    for provider_id in providers:
        ok, err_type = await check_provider(
            provider_id,
            env_map,
            run_chat=run_chat,
            model_override=model_override,
            timeout_seconds=timeout_seconds,
            adapter_factory=adapter_factory,
        )
        if ok:
            print(f"{provider_id}: OK", file=stream)
        else:
            all_ok = False
            print(f"{provider_id}: failed ({err_type})", file=stream)
    return 0 if all_ok else 1


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for manual hosted provider smoke checks."""
    parser = argparse.ArgumentParser(
        description="Manual opt-in smoke check for hosted providers (no secrets printed).",
    )
    parser.add_argument(
        "--providers",
        nargs="+",
        default=list(DEFAULT_PRIMARY_PROVIDERS),
        help="Providers to check (default: gemini groq).",
    )
    parser.add_argument(
        "--include-openrouter",
        action="store_true",
        help="Also check optional OpenRouter adapter (~50 free requests/day limit).",
    )
    parser.add_argument(
        "--chat",
        action="store_true",
        help="Also send a minimal 1-message completion request after model discovery.",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Optional model ID override when --chat is enabled.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="Per-request timeout in seconds (default: 15.0).",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=Path(".env"),
        help="Path to local .env file (default: .env).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint."""
    args = build_parser().parse_args(argv)
    targets: list[str] = []
    for p in args.providers:
        norm = p.strip().lower()
        if norm and norm not in targets:
            targets.append(norm)
    if args.include_openrouter and "openrouter" not in targets:
        targets.append("openrouter")

    env_map = load_env_map(env_file=args.env_file)
    return asyncio.run(
        run_smoke(
            targets,
            env_map,
            run_chat=args.chat,
            model_override=args.model,
            timeout_seconds=args.timeout,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
