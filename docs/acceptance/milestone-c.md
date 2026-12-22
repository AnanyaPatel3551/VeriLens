# Milestone C — FastAPI Backend, Postgres Persistence, SSE & Editorial Frontend

Status: **LIVE RUNNING & TESTED (AWAITING USER VISUAL & FUNCTIONAL ACCEPTANCE)**.

## What Was Built

- **Postgres + in-memory persistence** ([storage.py](../../src/verilens/storage.py)): `research_runs` and sequential `research_events` (`BIGSERIAL event_id`) enabling idempotent run storage, history, and resumable SSE replay (`Last-Event-ID`).
- **FastAPI backend** ([api.py](../../src/verilens/api.py)):
  - `GET /api/health` — real Postgres, LiteLLM, and Langfuse health checks.
  - `POST /api/research`, `GET /api/research`, `GET /api/research/{run_id}`, `GET /api/research/{run_id}/report`.
  - `GET /api/research/{run_id}/events` — ordered `text/event-stream` SSE with `id:` and `Last-Event-ID` replay.
  - `GET /api/documents`, `POST /api/documents/upload` (`.md`/`.txt` ≤ 2 MB, embedded via LiteLLM into pgvector).
  - `GET /api/evaluations` (reads real `evals/datasets/` and `evals/results/`, zero fake metrics).
  - `GET /api/snapshots/{filename}` (blocks path traversal).
- **Editorial Next.js workspace** ([frontend/](../../frontend/)): original VeriLens palette (warm paper `#fcfcfa`, slate chrome `#f1f3f6`, cobalt `#1d4ed8`, `Source Serif 4` + `Inter` + `JetBrains Mono`), solid/wavy/dotted claim underlines + icons/labels (never color alone):
  - `/` — New research form with real doc count, configurable limits, verdict legend, and recent runs.
  - `/runs/[id]` — Live SSE timeline + completed Report reader (right-hand Claim Evidence Inspector), filterable/searchable Claims Ledger, Sources & Snapshot modal, and Trace & Cost tab with real Langfuse link.
  - `/runs` — Run history table.
  - `/library` — Real pgvector documents + working `.md`/`.txt` upload.
  - `/evaluations` — Real dataset splits and latest evaluation run (honest empty state until Milestone D).

## Verified Checks

- Python: `ruff format --check` (`32 files`), `ruff check`, `ty --error-on-warning`, **`89 passed, 13 subtests passed`** (includes [test_api.py](../../tests/test_api.py)).
- Frontend: `npm run typecheck` (`tsc --noEmit`) + `npm run build` (`Next.js 15.5.31`, zero errors, `103 kB` shared JS).
- Live probes:
  - `GET http://127.0.0.1:8000/api/health` → `postgres`, `ai_gateway`, `langfuse` all **`healthy`**.
  - `GET http://127.0.0.1:8000/api/documents` → **4 real indexed pgvector docs**.
  - `GET http://127.0.0.1:8000/api/evaluations` → real `development` draft (`2` cases, `0` labelled, `latest_run: null`).
  - `POST /api/research` (fixture) → persisted in Postgres: `6b888e04-4532-4b94-bf0a-8ff48919697e`.
  - `GET http://localhost:3001/` → HTTP `200`, `VeriLens` rendered.

## Live Walkthrough (Both Servers Running!)

1. Open **`http://localhost:3001`** (desktop & resize to mobile width to verify collapsible sidebar).
2. Click the seeded fixture preview run (**`http://localhost:3001/runs/6b888e04-4532-4b94-bf0a-8ff48919697e`**) → test **Report** (click the underlined claim to inspect breakdown & snapshot), **Claims** (expand row, filter/search), **Sources** (inspect snapshot), and **Trace & cost**.
3. Open **Document library** (`http://localhost:3001/library`) → confirm 4 real pgvector documents appear.
4. Open **Evaluations** (`http://localhost:3001/evaluations`) → confirm honest unscored state.
5. Try starting a live research question on **`/`** (e.g. `What does Python 3.13 tomllib support?`) and watch live SSE events stream in!
