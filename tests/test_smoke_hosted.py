"""Hermetic unit tests for scripts/smoke_hosted.py.

Never calls real external APIs and never reads the repository's real .env file.
Verifies strict output format ('provider: OK/failed (error type)') and zero secret leakage.
"""

import io
from collections.abc import Mapping

import httpx
import pytest

from backend.providers.base import ProviderAdapter
from backend.providers.gemini import GeminiAdapter
from backend.providers.groq import GroqAdapter
from backend.providers.openrouter import OpenRouterAdapter
from scripts.smoke_hosted import build_parser, load_env_map, run_smoke


def test_load_env_map_merges_file_and_process_env(tmp_path):
    """Verify .env parsing and process-env precedence without leaking contents."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n"
        'FREEFLOW_GEMINI_API_KEY="file-gemini-key"\n'
        "GROQ_API_KEY='file-groq-key'\n"
        "export OPENROUTER_API_KEY=file-or-key\n",
        encoding="utf-8",
    )
    loaded = load_env_map(
        env_file=env_file,
        base_env={"GROQ_API_KEY": "process-groq-override"},
    )
    assert loaded["FREEFLOW_GEMINI_API_KEY"] == "file-gemini-key"
    assert loaded["GROQ_API_KEY"] == "process-groq-override"
    assert loaded["OPENROUTER_API_KEY"] == "file-or-key"


def test_default_cli_targets_gemini_and_groq_only():
    """Verify default targets are gemini and groq; openrouter is opt-in."""
    args = build_parser().parse_args([])
    assert args.providers == ["gemini", "groq"]
    assert args.include_openrouter is False


@pytest.mark.anyio
async def test_smoke_prints_ok_and_error_types_without_leaking_secrets():
    """Verify strict 'provider: OK/failed (error type)' output and zero secret leakage."""
    secret_gemini = "AIzaSy-SUPER-SECRET-GEMINI-KEY"
    secret_groq = "gsk_SUPER_SECRET_GROQ_KEY"

    def make_adapter(provider_id: str, env_map: Mapping[str, str]) -> ProviderAdapter:
        if provider_id == "gemini":

            def gemini_handler(request: httpx.Request) -> httpx.Response:
                assert request.headers.get("x-goog-api-key") == secret_gemini
                return httpx.Response(
                    200,
                    json={
                        "models": [
                            {
                                "name": "models/gemini-2.5-flash",
                                "supportedGenerationMethods": ["generateContent"],
                            }
                        ]
                    },
                )

            return GeminiAdapter(
                api_key=env_map.get("FREEFLOW_GEMINI_API_KEY"),
                http_client=httpx.AsyncClient(transport=httpx.MockTransport(gemini_handler)),
                owns_http_client=True,
            )

        if provider_id == "groq":

            def groq_handler(request: httpx.Request) -> httpx.Response:
                # Even if upstream echoes the secret in error body, smoke output must NOT print it
                return httpx.Response(
                    401,
                    json={
                        "error": {
                            "message": (
                                f"Invalid key {secret_groq} Authorization: Bearer {secret_groq}"
                            )
                        }
                    },
                )

            return GroqAdapter(
                api_key=env_map.get("GROQ_API_KEY"),
                http_client=httpx.AsyncClient(transport=httpx.MockTransport(groq_handler)),
                owns_http_client=True,
            )

        return OpenRouterAdapter(api_key=env_map.get("OPENROUTER_API_KEY"))

    out = io.StringIO()
    exit_code = await run_smoke(
        ["gemini", "groq", "openrouter"],
        {
            "FREEFLOW_GEMINI_API_KEY": secret_gemini,
            "GROQ_API_KEY": secret_groq,
        },
        run_chat=False,
        stream=out,
        adapter_factory=make_adapter,
    )

    rendered = out.getvalue()
    assert exit_code == 1
    assert rendered.splitlines() == [
        "gemini: OK",
        "groq: failed (AuthenticationError)",
        "openrouter: failed (MissingCredentials)",
    ]
    assert secret_gemini not in rendered
    assert secret_groq not in rendered
    assert "Authorization" not in rendered
    assert "x-goog-api-key" not in rendered


@pytest.mark.anyio
async def test_smoke_chat_mode_succeeds_with_mocked_adapters():
    """Verify --chat option runs discovery + minimal completion cleanly."""

    def make_adapter(provider_id: str, env_map: Mapping[str, str]) -> ProviderAdapter:
        if provider_id == "gemini":

            def handler(request: httpx.Request) -> httpx.Response:
                if request.method == "GET":
                    return httpx.Response(
                        200,
                        json={
                            "models": [
                                {
                                    "name": "models/gemini-2.5-flash",
                                    "supportedGenerationMethods": ["generateContent"],
                                }
                            ]
                        },
                    )
                return httpx.Response(
                    200,
                    json={
                        "candidates": [
                            {
                                "content": {"parts": [{"text": "OK"}]},
                                "finishReason": "STOP",
                            }
                        ]
                    },
                )

            return GeminiAdapter(
                api_key="gemini-secret",
                http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
                owns_http_client=True,
            )

        def groq_handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                return httpx.Response(200, json={"data": [{"id": "llama-3.1-8b-instant"}]})
            return httpx.Response(
                200,
                json={"choices": [{"message": {"role": "assistant", "content": "OK"}}]},
            )

        return GroqAdapter(
            api_key="groq-secret",
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(groq_handler)),
            owns_http_client=True,
        )

    out = io.StringIO()
    exit_code = await run_smoke(
        ["gemini", "groq"],
        {},
        run_chat=True,
        stream=out,
        adapter_factory=make_adapter,
    )
    assert exit_code == 0
    assert out.getvalue().splitlines() == ["gemini: OK", "groq: OK"]
