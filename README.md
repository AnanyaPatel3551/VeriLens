# VeriLens

**Team Alpha — Multi-Agent Research & Fact-Checking Pipeline** (AI FDE Fellowship, Week 5).

Ask a research question and get a cited, editorial research report where every atomic claim is labelled **Supported** (solid underline, `>= 2` independent origins), **Disputed** (wavy underline, credible conflict), or **Unverified** (dotted underline, insufficient/single-origin evidence) — alongside confidence breakdowns, token usage, cost status (`Unavailable` when unreported, never fabricated as `$0.00`), per-agent latency, and live **Langfuse** traces.

## Architecture (Zero-Cost Local Stack)

- **Orchestration:** LangGraph `StateGraph` with reducer-merged parallel `[Web Searcher, Document Searcher]` fan-out/fan-in and bounded conditional re-search loops.
- **Agents:** Planner (`planner_v1`), Fact-Checker (atomic claims, strict verbatim quote & ID checks, conservative domain/DOI/shingle origin independence clustering, deterministic verdict rules), and deterministic Synthesizer (`S1..Sn` citation validation + full claim ledger).
- **Retrieval (`Retriever` protocol — STAIR deferred):**
  - Web: Tavily when `TAVILY_API_KEY` is configured; otherwise free Wikipedia + OpenAlex APIs with SSRF validation and sanitized snapshot storage.
  - Documents: **PostgreSQL 16 + pgvector (`VECTOR(768)`)** via gateway embeddings (`nomic-embed-text:latest`).
- **AI Gateway & Observability (Mandatory):** Every model and embedding request passes through **LiteLLM Proxy** (virtual key, budget & RPM limits, gateway-level + app-level fallback) → host **Ollama** (`llama3:latest`, `llama3.2:3b`, `nomic-embed-text:latest`). Full session → trace → span → generation/event/score hierarchy exported to self-hosted **Langfuse v2.95.11** with secret & PII redaction.
- **App:** **FastAPI** + Postgres run/event persistence + ordered **SSE** (`Last-Event-ID`) + responsive editorial **Next.js 15** workspace.

## Quick Start (Windows PowerShell, \$0 API Spend)

```powershell
# 1. Start local infrastructure (Postgres+pgvector :5433, Redis :6380, LiteLLM :4000, Langfuse :3000)
docker compose up -d

# 2. Validate local environment (never commit .env!)
.venv\Scripts\python.exe -m verilens.config

# 3. Start FastAPI backend (:8000)
.venv\Scripts\python.exe -m uvicorn verilens.api:app --host 127.0.0.1 --port 8000

# 4. Start Next.js frontend (:3001) in a second terminal
cd frontend
npm run start
```

Open **`http://localhost:3001`** (app), **`http://localhost:3000`** (Langfuse), and **`http://127.0.0.1:8000/api/health`** (API health).

### CLI & Evaluation Commands

```powershell
# Offline fixture E2E pipeline
.venv\Scripts\python.exe -m verilens.cli "How many bytes are in one MiB compared to one MB?" --fixture

# Quality checks + full regression suite
.venv\Scripts\python.exe -m ruff format --check --no-cache src tests scripts
.venv\Scripts\python.exe -m ruff check --no-cache src tests scripts
.venv\Scripts\ty.exe check --error-on-warning src tests scripts
.venv\Scripts\python.exe scripts/run_tests.py -q -W error

# 32-case golden evaluation gate (development + held_out splits)
.venv\Scripts\python.exe -m verilens.eval_runner --mode frozen --split all --gate 0.90
```

## Documentation & Evidence

- [Implementation progress](docs/implementation-progress.md)
- [Evaluation rubric tracker](docs/evaluation-rubric.md)
- [Demo playbook & failure recovery](docs/demo-playbook.md)
- [Architecture notes](docs/architecture.md)
- Acceptance reports: [0.2](docs/acceptance/0.2.md) · [0.3](docs/acceptance/0.3.md) · [1.1](docs/acceptance/1.1.md) · [1.2](docs/acceptance/1.2.md) · [Milestone A](docs/acceptance/milestone-a.md) · [Milestone B](docs/acceptance/milestone-b.md) · [Milestone C](docs/acceptance/milestone-c.md) · [Milestone D](docs/acceptance/milestone-d.md)

## Security & Ignored Local Files

`.env`, `AGENTS.md`, `docs/references/`, `*.pdf`, `data/`, `snapshots/`, `traces/`, `.venv/`, `node_modules/`, and `.next/` are git-ignored. Never commit credentials or real PII.
