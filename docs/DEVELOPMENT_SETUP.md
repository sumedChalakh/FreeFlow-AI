# Development setup

**Last updated:** 2026-12-16T18:20:54+05:30  
**Status:** Active local development setup using Python 3.12+ and `uv`. All commands below are verified on Windows.

---

## Supported environment

| Item | Reality |
|---|---|
| OS | Windows 10/11 (primary owner environment with WSL2); CI also tests `ubuntu-latest` and `windows-latest`. |
| Runtime | Python 3.12+ managed with `uv` (`pyproject.toml`, `uv.lock`). |
| Local models | Optional Ollama installation (`http://127.0.0.1:11434`). |
| Git | Initialized (`main` branch, `origin` remote configured). |

---

## Prerequisites

1. Python 3.12+ and `uv` on `PATH`.
2. Copy `.env.example` to `.env` and set `FREEFLOW_API_TOKEN`. Never commit `.env`.
3. Optional: Ollama for local inference (e.g. small models compatible with 6 GB VRAM such as `qwen3.5:0.8b`).

Do not put real API keys in `.env.example`.

---

## Installation

```powershell
uv sync --extra dev
```

---

## Database

SQLite file created on first backend start in WAL mode. Path configured via `FREEFLOW_DB_PATH` (default `freeflow.db`). Do not commit `*.db`.

---

## Running

- Backend + Dashboard: `uv run uvicorn backend.main:app --host 127.0.0.1 --port 8000`
- Dashboard URL: `http://127.0.0.1:8000/dashboard`

---

## Tests and quality

```powershell
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy backend
```

---

## Common errors (future)

| Symptom | Likely cause |
|---|---|
| Connection refused | Backend not running |
| 401 | Token mismatch |
| Empty model list | No providers / Ollama down |
| Catalog stale | Refresh failed; cache retained |

---

## Secrets

- `.env` is gitignored.
- If you paste a key into chat or a ticket, rotate it.
- Automated tests use hermetic mocks only and do not call external provider APIs.
