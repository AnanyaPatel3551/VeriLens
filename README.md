# VeriLens

**Multi-Agent Research and Fact-Checking Pipeline**  
Team Alpha · Build Fast with AI — AI FDE Fellowship (Week 5)

Ask a research question and receive a cited report where every atomic claim is labelled **`supported`**, **`disputed`**, or **`unverified`** alongside verbatim evidence excerpts, independent-origin counts, a heuristic evidence score, token consumption, per-agent latency, and a live **Langfuse** trace — running locally with **`$0.00` external API spend**.

[![CI](https://github.com/AnanyaPatel3551/VeriLens/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/AnanyaPatel3551/VeriLens/actions/workflows/ci.yml)
![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/Orchestration-LangGraph-1C3C3C)
![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)
![Next.js 15](https://img.shields.io/badge/Frontend-Next.js%2015-000000?logo=nextdotjs&logoColor=white)
![PostgreSQL + pgvector](https://img.shields.io/badge/Vector%20DB-PostgreSQL%20%2B%20pgvector-336791?logo=postgresql&logoColor=white)
![LiteLLM](https://img.shields.io/badge/Gateway-LiteLLM-4F46E5)
![Langfuse](https://img.shields.io/badge/Observability-Langfuse%20v2-111827)

**Quick Links:** [Quick Start](#installation-options) · [Architecture](#system-architecture) · [Fact-Checking Rules](#fact-checking-methodology) · [API Reference](#api-documentation) · [Evaluations](#testing-and-evaluation) · [Troubleshooting](#troubleshooting) · [Roadmap](docs/improvement-roadmap.md)

---

## Table of Contents

- [Project Overview](#project-overview)
- [Problem Statement & Audience](#problem-statement-and-who-it-is-for)
- [Key Features](#key-features)
- [Example Workflow](#example-workflow)
- [System Architecture](#system-architecture)
- [How the Multi-Agent Pipeline Works](#how-the-multi-agent-pipeline-works)
- [Fact-Checking Methodology](#fact-checking-methodology)
- [Technology Stack](#technology-stack)
- [Repository Structure](#repository-structure)
- [Prerequisites and System Requirements](#prerequisites-and-system-requirements)
- [Installation Options](#installation-options)
- [Complete Step-by-Step Local Installation](#complete-step-by-step-local-installation)
- [Environment Variable Reference](#environment-variable-reference)
- [Local Model Configuration](#local-model-configuration)
- [Ports and Service URLs](#ports-and-service-urls)
- [How to Use the Application](#how-to-use-the-application)
- [API Documentation](#api-documentation)
- [Observability and AI Gateway](#observability-and-ai-gateway)
- [Testing and Evaluation](#testing-and-evaluation)
- [Failure Recovery Demonstration](#failure-recovery-demonstration)
- [Security and Guardrails](#security-and-guardrails)
- [Troubleshooting](#troubleshooting)
- [Stopping and Restarting](#stopping-and-restarting)
- [Current Limitations](#current-limitations)
- [Future Roadmap](#future-roadmap)
- [Additional Documentation](#additional-documentation)

---

## Project Overview

VeriLens is a multi-agent research and verification workspace built to make AI-assisted research inspectable instead of opaque. Rather than returning an unverified paragraph, VeriLens decomposes a question into sub-questions, retrieves evidence in parallel from public web sources and a local **PostgreSQL + pgvector** document library, extracts atomic claims, verifies verbatim quotations against stored snapshots, clusters duplicate or syndicated sources to count genuinely independent origins, and retains every **`disputed`** and **`unverified`** claim inside the report ledger.

Multiple URLs do **not** automatically mean multiple independent sources. Syndicated copies, mirrored domains, shared DOIs, and high-overlap text collapse into a single origin cluster so that consensus cannot be inflated by repetition.

---

## Problem Statement and Who It Is For

**Problems VeriLens addresses:**
- **Hallucinated statements** presented with confident prose.
- **Misleading or mismatched citations** where a linked page does not state the claim.
- **Duplicate and syndicated evidence** counted as independent corroboration.
- **Contradictory evidence** silently dropped during summarization.
- **Hidden uncertainty**, where unverified claims disappear from final output.
- **Unobservable pipelines** lacking per-agent latency, token, retry, and fallback traces.

**Intended users:** students conducting evidence-based study, research analysts, developers checking technical specifications, technical writers, and engineering teams exploring observable multi-agent systems. *(Measured user productivity gains are not claimed until a formal human study is completed — see [Roadmap P6](docs/improvement-roadmap.md#p6--user-studies--measurable-impact).)*

---

## Key Features

- **LangGraph orchestration** with explicit typed state, parallel web/document fan-out/fan-in, and bounded conditional follow-up loops.
- **Research planning** (`planner_v2`) generating scoped sub-questions and separate web/document search queries.
- **Parallel retrieval** through a shared `Retriever` protocol (local **pgvector** semantic search with query-aware chunk ranking + zero-cost public web providers: Wikipedia + authoritative `extlinks`, MDN Search API, IETF Datatracker RFC API, OpenAlex, and Crossref fallback — or Tavily when configured).
- **Safe source snapshots** with URL validation, SSRF protection, injection heuristics, and content hashing.
- **Atomic claim extraction & verification** (`claim_extractor_v4`, `claim_assessor_v5`) with sentence-level verbatim evidence windows, self-unit dimensional consistency checks, and substring quote validation.
- **Order-invariant independent-origin clustering** using connected components across base domain, DOI, content hash, and 5-word shingle Jaccard similarity (`>= 0.60`).
- **Deterministic verdict assignment** (`supported`, `disputed`, `unverified`) and **fail-closed citation synthesis** (`synthesizer_deterministic_v2`) with question-relevance sorting and context-only warnings.
- **Live FastAPI + SSE progress streaming** (`Last-Event-ID` cursor replay) backed by PostgreSQL run/event persistence.
- **Editorial Next.js 15 UI** featuring New Research, Live Progress, Report & Claim Evidence Inspector, Sources & Snapshot viewer, Research History, Document Library (`.md`/`.txt` uploads up to 2 MB), Trace & Cost tab, and Evaluations breakdown.
- **Mandatory LiteLLM AI Gateway** (virtual key, configured budget & RPM limits, gateway-level + app-level fallback) and **self-hosted Langfuse v2** tracing with credential redaction.
- **Cost honesty:** unreported local model inference cost is displayed as **`Unavailable`**, never fabricated as `$0.00` (separate from `$0.00` external API cash spend).
- **Zero-cost setup helpers:** stdlib-only [`scripts/setup_local.py`](scripts/setup_local.py) and [`scripts/check_setup.py`](scripts/check_setup.py).

---

## Example Workflow

> **Illustrative example** — exact live excerpts, source selection, and token counts vary across network state and local 3B model sampling. No fabricated citations, confidence scores, or trace IDs are listed below.

- **User question:** `"How many bits are in one byte?"`
- **Planner:** emits sub-question `"What is the size of a byte in bits?"` plus web and document queries.
- **Parallel retrieval:** queries local `corpus/` in PostgreSQL/pgvector and free public web sources concurrently; saves sanitized snapshots with SHA-256 content hashes.
- **Claim extraction:** extracts atomic claim `"One byte contains 8 bits."` linked to candidate passage IDs (while rejecting malformed self-unit identities such as `"One byte equals 1,000,000 bytes."`).
- **Verification:** checks exact verbatim substrings against stored passages and clusters supporting sources into connected independent-origin components.
- **Verdict:**
  - If `>= 2` independent origins support with no contradiction → **`supported`**.
  - If credible evidence conflicts or refutes → **`disputed`**.
  - If only `1` origin (or none) supports → **`unverified`** (kept visible in the ledger).
- **Report:** renders verified findings (ordered by question relevance), *Where evidence is thin* ledger, `S1..Sn` citations, snapshot drawer, heuristic score breakdown, tokens, latency, and a direct link to the Langfuse trace.

---

## System Architecture

### A. High-Level Application Architecture

```mermaid
flowchart LR
    U["User / Reviewer Browser"] --> FE["Next.js 15 Frontend (:3001)"]
    FE -->|"REST + SSE (Last-Event-ID)"| API["FastAPI Backend (:8000)"]
    API --> PG["PostgreSQL 16 + pgvector (:5433)"]
    API --> LG["LangGraph Pipeline"]
    LG --> GW["LiteLLM Proxy (:4000)"]
    GW --> OL["Host Ollama (:11434)"]
    LG --> LF["Langfuse v2 (:3000)"]
    GW -.->|"Model metadata"| PG
    LF -.->|"Trace storage"| PG
    R["Redis (:6380, provisioned for future queue)"] -.-> API
```

### B. Multi-Agent Research Execution Flow

```mermaid
flowchart TD
    Q["Research Question"] --> P["Planner Agent (planner_v2)"]
    P --> W["Web Searcher (Wikipedia/MDN/IETF/OpenAlex/Crossref or Tavily)"]
    P --> D["Document Searcher (pgvector)"]
    W --> M["Merge, Deduplicate & Bound Bundle"]
    D --> M
    M --> FC["Fact-Checker (claim_extractor_v4 + claim_assessor_v5)"]
    FC --> C{"Unresolved claims AND<br/>budget/rounds remaining?"}
    C -->|"Yes (bounded follow-up)"| FU["Targeted Follow-up Queries"]
    FU --> W
    FU --> D
    C -->|"No"| SY["Deterministic Synthesizer (synthesizer_deterministic_v2)"]
    SY --> CV{"Fail-Closed Citation &<br/>Origin Validation"}
    CV -->|"PASS"| REP["Report + Full Claim Ledger + Citations"]
    CV -->|"FAIL"| FAIL["Findings Withheld + Diagnostic Issues"]
```

| Component | Module / Service | Responsibility |
| --- | --- | --- |
| Frontend | `frontend/` (Next.js 15) | Research input, SSE progress, report, claim/snapshot inspector, library, evals |
| API Server | `src/verilens/api.py` (FastAPI) | Request validation, background execution, SSE replay, document upload, evals API |
| Orchestrator | `src/verilens/graph.py` (LangGraph) | Parallel fan-out/fan-in, state reducers, Round-2 retention, bounded stop rules |
| Planner | `src/verilens/agents/planner.py` | LLM-assisted sub-questions and web/doc search queries |
| Retrievers | `src/verilens/retrieval/` | `Retriever` protocol, pgvector store, public web providers, safe snapshot storage |
| Fact-Checker | `src/verilens/agents/fact_checker.py` | Atomic claims, dimensional guard, verbatim checks, origin clustering, verdicts |
| Synthesizer | `src/verilens/agents/synthesizer.py` | `S1..Sn` citations, relevance ordering, context-only warnings, fail-closed validation |
| AI Gateway | `infra/litellm/config.yaml` + `gateway_resilience.py` | Virtual key, retries, backoff, budgets, gateway- and app-level fallbacks |
| Observability | `src/verilens/tracing.py` + Langfuse v2 | Redacted session → trace → span → generation/event/score exports |
| Storage | `src/verilens/storage.py` + PostgreSQL 16 | Run records, ordered SSE events, reports, document chunks & 768-dim vectors |

---

## How the Multi-Agent Pipeline Works

1. **Question submission & validation:** FastAPI validates the question (`5–1000` chars), source toggles (at least Web or Document library), and limits via Pydantic.
2. **Research planning (`planner_v2`, LLM):** decomposes the question into sub-questions and distinct web/document queries.
3. **Parallel retrieval (deterministic + embeddings):** Web Searcher and Document Searcher run concurrently inside LangGraph; outputs merge safely via reducer functions.
4. **Evidence bounding & deduplication:** `_bound_bundle()` enforces `max_sources` and deduplicates repeated URLs/hashes while preserving independent sources.
5. **Claim extraction (`claim_extractor_v4`, LLM + deterministic guards):** extracts up to `max_claims` atomic declarative assertions; filters questions, bare labels, and impossible self-unit identities (`has_impossible_self_unit_identity()`).
6. **Stance assessment (`claim_assessor_v5`, LLM):** evaluates each candidate passage using verbatim sentence windows (`extract_evidence_window()`).
7. **Deterministic verification & clustering:** verifies every quoted excerpt is a whitespace-normalized substring of the stored passage, then groups supporting sources into connected components.
8. **Bounded recovery loop (deterministic):** if claims remain unresolved and `iteration < max_iterations` within wall-time/request/token budgets, generates targeted follow-up queries and re-searches. Round 2 preserves prior `source_passage_ids` and never discards Round-1 verified evidence when Round 2 returns zero excerpts.
9. **Synthesis & fail-closed validation (deterministic):** builds `S1..Sn` citations, orders `verified_findings` by question-relevance overlap (`ratio >= 0.65`), flags context-only findings, and withholds findings if any citation/excerpt/origin invariant fails.
10. **Persistence, SSE & tracing:** saves report and events in PostgreSQL, streams events over SSE with `Last-Event-ID`, and exports redacted spans to Langfuse.

*Why LangGraph?* Explicit typed state, parallel branches, and deterministic conditional termination prevent runaway recursive agent-to-agent loops.

---

## Fact-Checking Methodology

- **Atomic claims:** declarative factual statements retaining numbers, units, and qualifiers.
- **Verbatim quote validation:** `validate_excerpt_against_passage()` rejects any quote that is not a normalized substring of the stored passage text.
- **Dimensional consistency guard:** `has_impossible_self_unit_identity()` rejects mathematically impossible claims such as `1 byte = 1,000,000 bytes`, `1 meter = 1,000 meters`, or `1 MB = 1,048,576 MB` while allowing valid cross-unit facts (`1 byte = 8 bits`, `1 MB = 1,000,000 bytes`).
- **Connected-component origin independence:** `cluster_independent_origins()` links two sources if they share a registered base domain/publisher, DOI, SHA-256 content hash, or 5-word shingle Jaccard similarity `>= 0.60`. Because union-find / BFS operates over connected components, independence counts are **order-invariant** — 5 URLs sharing a bridge source still collapse appropriately.

### Verdict Rules (Exact Implemented Policy)

| Verdict | Condition in `determine_verdict()` | UI Cue |
| --- | --- | --- |
| **`supported`** | `supporting` non-empty, `contradicting` empty, **and** `independent_origins >= 2` | Solid green underline + icon |
| **`disputed`** | Any verified `contradicting` passage exists (with or without `supporting`) | Wavy amber underline + icon |
| **`unverified`** | `0` supporting origins, **or** only `1` independent supporting origin (no contradiction) | Dotted slate underline + icon |

### Heuristic Evidence Score (Exact Formula)

The score in `compute_confidence()` is an **explainable heuristic**, **not a statistically calibrated probability of truth**:

```text
score = clamp(0, 1,
    0.25 * relevance
  + 0.20 * credibility
  + 0.30 * min(1.0, independent_origins / 2.0)
  + 0.15 * agreement
  + 0.10 * qualifier_coverage          # 0.85 if qualifiers present, else 0.70
  - 0.30 * contradiction_penalty
)
```

---

## Technology Stack

| Layer | Technology | Status in Current Baseline |
| --- | --- | --- |
| Orchestration | Python 3.13, LangGraph `1.3.5` | **Active** |
| Validation & HTTP | Pydantic `2.14.4`, HTTPX `0.28.1`, `python-dotenv 1.2.4` | **Active** |
| Backend API | FastAPI `0.168.4`, Uvicorn `0.58.0`, SSE (`StreamingResponse`) | **Active** |
| Database / Vector | PostgreSQL 16 + `pgvector` (`1.0.0`, `VECTOR(768)`), `psycopg[binary] 3.3.10` | **Active** |
| Queue / Cache | Redis 7 (`redis-alpine`) | **Provisioned in Compose; not yet wired into FastAPI workers** |
| AI Gateway | LiteLLM Proxy (`ghcr.io/berriai/litellm`) | **Active** |
| Local Inference | Ollama (`llama3.2:3b`, `nomic-embed-text:latest`, optional `llama3:latest`) | **Active** |
| Observability | Langfuse v2 (`2.95.11`) | **Active** |
| Frontend | Next.js `15.5.31`, React `19`, TypeScript `5.7`, Tailwind CSS `4`, `lucide-react` | **Active** |
| Quality & CI | Ruff `0.16.9`, `ty 1.5.0`, pytest `9.2.0`, GitHub Actions (`ubuntu-24.04`) | **Active** |
| Containers | Docker Compose v2+ (pinned image digests) | **Active** |

*(Celery, Temporal, Kubernetes, and MinIO/S3 are **not** implemented in this baseline.)*

---

## Repository Structure

```text
VeriLens/
├── .github/workflows/ci.yml      # Python + frontend CI checks & 32-case frozen gate
├── .env.example                  # Empty tracked template (copy locally to .env)
├── docker-compose.yml            # Postgres+pgvector, Redis, LiteLLM, Langfuse
├── pyproject.toml                # Python >=3.13,<3.14 package & pinned runtime deps
├── requirements-dev.txt          # Pinned pytest, ruff, ty dev tools
├── corpus/                       # 4 bundled public Markdown reference docs
├── infra/
│   ├── litellm/config.yaml       # Model aliases, fallbacks, master_key & DB config
│   └── postgres/init-dbs.sql     # Creates litellm & langfuse DBs + vector extension
├── scripts/
│   ├── run_tests.py              # Test runner wrapper
│   ├── setup_local.py            # Stdlib prerequisite checker & safe .env bootstrap
│   └── check_setup.py            # Stdlib live health checker across local services
├── src/verilens/
│   ├── api.py                    # FastAPI routes & ordered SSE streaming
│   ├── cli.py                    # Offline fixture & live CLI runner + doc ingestion
│   ├── config.py                 # Strict Pydantic env loader (never leaks secrets)
│   ├── gateway.py                # OpenAI-compatible gateway HTTP client
│   ├── gateway_resilience.py     # Retries, backoff, budgets, app-level fallback
│   ├── gateway_smoke.py          # Chat/embed/fallback/fixture smoke CLI
│   ├── graph.py                  # LangGraph StateGraph orchestration
│   ├── safety.py                 # URL/SSRF checks, redaction, injection heuristics
│   ├── schemas.py                # Typed Pydantic domain contracts
│   ├── storage.py                # Postgres run/event/report persistence
│   ├── tracing.py                # Langfuse v2 HTTP trace exporter
│   ├── eval_runner.py            # 32-case frozen deterministic evaluator & CI gate
│   ├── eval_v2*.py               # Versioned claim-aligned evaluators (v2.0–v2.2)
│   ├── live_eval*.py             # Resumable fingerprinted live E2E evaluation runners
│   ├── agents/                   # planner, fact_checker, synthesizer, judge, judge_v2
│   └── retrieval/                # base protocol, documents (pgvector), web, snapshots
├── frontend/                     # Next.js 15 editorial web app (port 3001)
├── evals/
│   ├── datasets/                 # Frozen development/held_out, dev_live_v2, draft live_v2
│   └── results/                  # Intentional historical benchmark artifacts
├── tests/                        # Unit, integrity, security, script, and regression tests
└── docs/                         # Architecture, acceptance, demo pack, roadmap
```

---

## Prerequisites and System Requirements

| Requirement | Offline Preview (Option A) | Full Live Stack (Option B) | Development Hardware Used |
| --- | --- | --- | --- |
| OS | Windows 11 (primary), macOS/Linux (untested) | Windows 11 + Docker Desktop (Linux containers) | Windows 11 |
| Python | **3.13.x** (`>=3.13,<3.14`) | **3.13.x** (`>=3.13,<3.14`) | `3.13.1` |
| Git | Required | Required | `2.50.1` |
| Node.js / npm | Not required | Node.js **22** (CI) + npm | `26.13.1` / `11.1.0` |
| Docker Desktop | Not required | Compose v2+ | Compose `v5.1.3` |
| Ollama | Not required | Host Ollama (`llama3.2:3b`, `nomic-embed-text`) | `0.40.24` |
| RAM / GPU | Minimal | Several GB free disk & RAM; GPU speeds inference | ~15.7 GB RAM, RTX 3050 4 GB VRAM |

*CPU-only inference works but is significantly slower than GPU inference. Larger models (e.g. `llama3:latest` 8B) increase memory usage and latency.*

---

## Installation Options

| Option | Time | Requirements | What It Verifies |
| --- | --- | --- | --- |
| **A. Quick offline preview** | ~2 min | Git + Python 3.13 | Package install, deterministic fixture pipeline, 32-case frozen rule gate *(no live LLM/web)* |
| **B. Full local live stack** | ~15 min | + Docker, Ollama, Node.js | Real LiteLLM gateway, Ollama inference & embeddings, pgvector RAG, web retrieval, Langfuse traces, UI |
| **C. Restart existing setup** | ~1 min | Already installed | Resumes Docker, FastAPI, and Next.js without reinstalling or regenerating secrets |

### Option A — Quick Offline Preview (Windows PowerShell)

```powershell
git clone https://github.com/AnanyaPatel3551/VeriLens.git
Set-Location VeriLens
py -3.13 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -e . -r requirements-dev.txt
& $py -m pip check
& $py -m verilens.cli "How many bytes are in one MiB compared to one MB?" --fixture
& $py -m verilens.eval_runner --mode frozen --split all --gate 0.90 --out .venv/frozen-review.json
```

*Expected:* `No broken requirements found.`, a structured fixture JSON report, and `total_cases: 32`, `passed_cases: 32` (`mode: frozen_deterministic`). **A `32/32` frozen score verifies deterministic rules only — it does not measure live LLM accuracy.**

### Option C — Restarting an Existing Installation

```powershell
# Terminal 1 — Infrastructure (repo root)
docker compose up -d
# Terminal 2 — Backend (repo root)
.\.venv\Scripts\python.exe -m uvicorn verilens.api:app --host 127.0.0.1 --port 8000
# Terminal 3 — Frontend
Set-Location frontend
npm.cmd run start -- -H 127.0.0.1
# Terminal 4 — Health check (repo root)
.\.venv\Scripts\python.exe scripts/check_setup.py
```

*Never run `docker compose down -v` unless you intentionally want to wipe local databases and Langfuse projects.*

---

## Complete Step-by-Step Local Installation

> **Windows PowerShell** is the primary verified path. On **macOS/Linux** *(adaptation notes — untested on those platforms)*: use `python3.13 -m venv .venv`, `source .venv/bin/activate`, replace `& $py` with `python`, `npm.cmd` with `npm`, and `@' ... '@ | & $py -` with `python - <<'PY' ... PY`.

1. **Install prerequisites:** Git, Python **3.13**, Node.js **22+**, Docker Desktop (Linux containers), and Ollama.
2. **Clone repository:** `git clone https://github.com/AnanyaPatel3551/VeriLens.git` then `Set-Location VeriLens` (**Terminal 1**).
3. **Verify toolchain:** `git --version`, `py -3.13 --version`, `node --version`, `npm.cmd --version`, `docker compose version`, `ollama --version`.
4. **Create virtual environment:** `py -3.13 -m venv .venv`.
5. **Use direct interpreter:** `$py = ".\.venv\Scripts\python.exe"` (avoids PowerShell activation policy changes).
6. **Install Python dependencies:** `& $py -m pip install -e . -r requirements-dev.txt`.
7. **Verify Python install:** `& $py -m pip check` → expect `No broken requirements found.`
8. **Install frontend dependencies:** `Set-Location frontend; npm.cmd ci; Set-Location ..`.
9. **Start Ollama** on the host machine and verify `ollama list`.
10. **Pull required local models:**
    ```powershell
    ollama pull llama3.2:3b
    ollama pull nomic-embed-text:latest
    # Optional larger model (~4.7 GB):
    # ollama pull llama3:latest
    ```
11. **Bootstrap local `.env` safely** (never overwrites an existing `.env`, never prints secret values):
    ```powershell
    git check-ignore .env
    & $py scripts/setup_local.py
    ```
12. **Validate & start Docker infrastructure (Terminal 1):**
    ```powershell
    docker compose config --quiet
    docker compose up -d
    docker compose ps
    ```
    Wait until `verilens-postgres`, `verilens-redis`, `verilens-litellm`, and `verilens-langfuse` all show **`healthy`**.
13. **Verify PostgreSQL + pgvector:**
    ```powershell
    docker exec verilens-postgres psql -U verilens -d verilens -c "SELECT extname, extversion FROM pg_extension WHERE extname='vector';"
    ```
    Expect `vector | 1.0.0`. (Initialized automatically by [`infra/postgres/init-dbs.sql`](infra/postgres/init-dbs.sql) on a fresh volume.)
14. **Verify LiteLLM connectivity:** `curl.exe -sS http://127.0.0.1:4000/health/liveliness` → `"I'm alive!"`.
15. **Generate a restricted LiteLLM virtual key** and save it to `.env` as `AI_GATEWAY_API_KEY`:
    ```powershell
    @'
    import httpx
    from dotenv import dotenv_values, set_key

    env = dotenv_values(".env", interpolate=False)
    if env.get("AI_GATEWAY_API_KEY") or not env.get("LITELLM_MASTER_KEY"):
        raise SystemExit("Check .env first. No existing key will be replaced.")
    body = {
        "models": ["verilens-fast", "verilens-embed", "verilens-primary",
                   "verilens-broken-demo", "verilens-broken-nofallback"],
        "max_budget": 5.0, "rpm_limit": 60,
        "metadata": {"team": "alpha", "app": "verilens"},
    }
    r = httpx.post("http://127.0.0.1:4000/key/generate", json=body,
        headers={"Authorization": "Bearer " + env["LITELLM_MASTER_KEY"]},
        timeout=30, trust_env=False, follow_redirects=False)
    r.raise_for_status()
    key = r.json()["key"]
    if not key.startswith("sk-") or any(c.isspace() for c in key):
        raise SystemExit("Unexpected key format.")
    set_key(".env", "AI_GATEWAY_API_KEY", key, quote_mode="never")
    print("Saved the local virtual key.")
    '@ | & $py -
    ```
16. **Open local Langfuse:** visit <http://localhost:3000>, create a local account, organization, and project named `VeriLens`.
17. **Create Langfuse API keys:** in *Project Settings → API Keys*, generate a key pair and add plain values (no quotes/spaces) to `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` in `.env` (`notepad .env`). Close `.env` before screen-sharing.
18. **Validate configuration format:** `& $py -m verilens.config` → `Configuration valid. No network requests made.`
19. **Run live chat & embedding smoke tests:**
    ```powershell
    & $py -m verilens.gateway_smoke --live --protocol openai-chat --model verilens-fast --trace --timeout 120
    & $py -m verilens.gateway_smoke --live --protocol openai-chat --model verilens-embed --embed --trace --timeout 120
    ```
    Confirm `"trace_export_ok": true`, `"dimensions": 768`, and visible traces in Langfuse.
20. **Ingest bundled sample documents (run once on a fresh DB):**
    ```powershell
    & $py -c "from dotenv import load_dotenv; load_dotenv('.env'); from verilens.cli import main; raise SystemExit(main())" "What media type is used for Server-Sent Events?" --ingest-dir corpus --model verilens-fast --no-web --max-iterations 1
    ```
    Expect `4` documents from [`corpus/`](corpus/) indexed into PostgreSQL.
21. **Start FastAPI backend (Terminal 2, repo root):**
    ```powershell
    .\.venv\Scripts\python.exe -m uvicorn verilens.api:app --host 127.0.0.1 --port 8000
    ```
22. **Build & start Next.js frontend (Terminal 3, `frontend/`):**
    ```powershell
    Set-Location frontend
    npm.cmd run typecheck
    npm.cmd run build
    npm.cmd run start -- -H 127.0.0.1
    ```
23. **Open the app:** <http://localhost:3001> (and verify health in **Terminal 4** with `.\.venv\Scripts\python.exe scripts/check_setup.py`).
24. **Submit your first live question:** e.g., `"How many bits are in one byte?"` with Web + Document library enabled and `1` round.
25. **Inspect evidence & Langfuse trace:** click claims to read verbatim excerpts, check **Sources** snapshots, then open **Trace & cost → Open trace in Langfuse**.

---

## Environment Variable Reference

Copy [`.env.example`](.env.example) to `.env` (or run `scripts/setup_local.py`). Never commit `.env`.

| Variable | Req. | Purpose | Safe Example | Source |
| --- | --- | --- | --- | --- |
| `AI_GATEWAY_BASE_URL` | Yes | LiteLLM OpenAI-compatible URL | `http://127.0.0.1:4000/v1` | Local LiteLLM |
| `AI_GATEWAY_API_KEY` | Yes | **Restricted virtual key** (not master key) | `sk-<generated>` | Step 15 `/key/generate` |
| `LANGFUSE_BASE_URL` | Yes | Langfuse server URL | `http://localhost:3000` | Local Langfuse |
| `LANGFUSE_PUBLIC_KEY` | Yes | Langfuse project public key | `pk-lf-<generated>` | Langfuse Project Settings |
| `LANGFUSE_SECRET_KEY` | Yes | Langfuse project secret key | `sk-lf-<generated>` | Langfuse Project Settings |
| `AI_GATEWAY_MODEL` | Opt | Default reasoning model alias | `verilens-fast` | `infra/litellm/config.yaml` |
| `AI_GATEWAY_FAST_MODEL` | Opt | Default extraction/planner alias | `verilens-fast` | `infra/litellm/config.yaml` |
| `AI_GATEWAY_EMBED_MODEL` | Opt | Embedding model alias | `verilens-embed` | `infra/litellm/config.yaml` |
| `POSTGRES_USER` | Opt | Postgres username (default `verilens`) | `verilens` | Docker Compose |
| `POSTGRES_PASSWORD` | Yes* | Postgres password (*Compose) | `<random-hex>` | `setup_local.py` |
| `POSTGRES_DB` | Opt | Keep `verilens` for `init-dbs.sql` | `verilens` | Docker Compose |
| `POSTGRES_PORT` | Opt | Host port mapped to container `5432` | `5433` | Docker Compose |
| `REDIS_PORT` | Opt | Host port mapped to container `6379` | `6380` | Docker Compose |
| `LITELLM_MASTER_KEY` | Yes* | Admin-only key to mint virtual keys | `sk-<random-hex>` | `setup_local.py` |
| `LITELLM_SALT_KEY` | Yes* | LiteLLM encryption salt | `<random-hex>` | `setup_local.py` |
| `LANGFUSE_NEXTAUTH_SECRET` | Yes* | Langfuse session signing secret | `<random-hex>` | `setup_local.py` |
| `LANGFUSE_SALT` | Yes* | Langfuse password/key salt | `<random-hex>` | `setup_local.py` |
| `TAVILY_API_KEY` | Opt | Optional paid/free-tier web search | *(empty by default)* | Tavily (unneeded for `$0` stack) |

**Key distinction:** `LITELLM_MASTER_KEY` administers the proxy and creates virtual keys; `AI_GATEWAY_API_KEY` is the restricted key used by the app; `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` authenticate trace exports for one project; `POSTGRES_PASSWORD` secures the database container.

---

## Local Model Configuration

Configured in [`infra/litellm/config.yaml`](infra/litellm/config.yaml):

| Alias | Underlying Route | Purpose | Required |
| --- | --- | --- | --- |
| `verilens-fast` | `ollama/llama3.2:3b` | Default UI/CLI model (low VRAM, faster) | **Yes** |
| `verilens-embed` | `ollama/nomic-embed-text:latest` | `768`-dim embeddings for pgvector | **Yes** |
| `verilens-primary` | `ollama/llama3:latest` | Optional 8B model (gateway fallback → `verilens-fast`) | Optional |
| `verilens-broken-demo` | Unreachable port `9` | Tests **gateway-level** fallback → `verilens-fast` | Built-in |
| `verilens-broken-nofallback` | Unreachable port `9` | Tests **app-level** `ResilientGateway` fallback | Built-in |

Verify installed models with `ollama list`. Local inference incurs `$0.00` external API fees while consuming local RAM, GPU/CPU, and electricity.

---

## Ports and Service URLs

| Service | Address | Purpose | Health Check |
| --- | --- | --- | --- |
| VeriLens UI | <http://localhost:3001> | Editorial web workspace | HTTP `200` on `/`, `/runs`, `/library`, `/evaluations` |
| FastAPI Backend | <http://127.0.0.1:8000> | Research API & SSE stream | <http://127.0.0.1:8000/api/health> |
| OpenAPI Docs | <http://127.0.0.1:8000/docs> | Interactive request schemas | HTTP `200` |
| LiteLLM Proxy | <http://127.0.0.1:4000> | Unified AI gateway | `/health/liveliness` → `"I'm alive!"` |
| Langfuse v2 | <http://localhost:3000> | Trace & score viewer | `/api/public/health` → `{"status":"OK"}` |
| Ollama | <http://127.0.0.1:11434> | Local LLM & embedding runtime | `/api/tags` |
| PostgreSQL + pgvector | `127.0.0.1:5433` | Runs, events, reports, vectors | `pg_isready` + `pg_extension` |
| Redis | `127.0.0.1:6380` | Provisioned cache/queue service | `redis-cli ping` → `PONG` |

---

## How to Use the Application

- **New Research (`/`):** Enter a question, choose **live** or **fixture** mode, toggle **Web** and/or **Document library**, adjust budget/time/rounds, and submit.
- **Live Progress (`/runs/<id>`):** Watch planner, parallel retrievers, claim extraction, individual verdicts, and synthesis stream live via SSE.
- **Report & Evidence Inspector:** Click any claim under *Verified findings* or *Where evidence is thin* to inspect verbatim quotes, source origin clusters, and the heuristic score breakdown. Check the conditional citation status (`citation check PASS`, `no verified citations to check`, or `citation check FAIL`).
- **Sources Tab:** Inspect retrieved URLs, publishers, and stored JSON snapshots (`/api/snapshots/<file>`).
- **Trace & Cost Tab:** Review per-agent latency, token usage, cost status (`Unavailable` for local models), and click **Open trace in Langfuse**.
- **Document Library (`/library`):** View indexed corpus docs or upload public UTF-8 `.md`/`.txt` files (up to 2 MB).
- **Research History (`/runs`) & Evaluations (`/evaluations`):** Reopen persisted runs and inspect separated evaluation suites.

---

## API Documentation

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Service health (`postgres`, `ai_gateway`, `langfuse`) and default model aliases |
| `POST` | `/api/research` | Start a research run (`202 Accepted`; `question`, `use_web`, `use_documents`, `mode`, optional `model`, `limits`, `idempotency_key`) |
| `GET` | `/api/research?limit=25` | List recent research runs |
| `GET` | `/api/research/{run_id}` | Run summary plus stored events |
| `GET` | `/api/research/{run_id}/report` | Full `ResearchReport` JSON (`409` while running) |
| `GET` | `/api/research/{run_id}/events` | Ordered SSE stream (supports `Last-Event-ID` header or `?after=`) |
| `GET` | `/api/documents` | List indexed documents and passage counts |
| `POST` | `/api/documents/upload` | Upload `.md`/`.txt` (multipart, `<= 2 MB`), embed, and persist in pgvector |
| `GET` | `/api/evaluations` | Dataset summaries and latest saved frozen/live evaluation JSON |
| `GET` | `/api/snapshots/{filename}` | Retrieve a validated local JSON source snapshot |

**Example (PowerShell):**
```powershell
curl.exe -sS http://127.0.0.1:8000/api/health
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/research -ContentType "application/json" -Body '{"question":"How many bits are in one byte?","use_web":true,"use_documents":true,"mode":"live","model":"verilens-fast","limits":{"max_iterations":1}}'
```

---

## Observability and AI Gateway

All application chat and embedding requests pass through **LiteLLM Proxy** using a restricted virtual key (`max_budget: $5.0`, `rpm_limit: 60` configured locally as a guardrail — not external cash billing). **Langfuse v2** captures the full trace hierarchy:

`session` → `trace` (`research_run`) → `span` (`planner`, `web_search`, `document_search`, `fact_check`) → `generation` / `event` (`web_search_completed`, `web_query_reformulated`, `research_recovery_round`, `gateway_retry`, `gateway_fallback`).

To inspect a run: open the report's **Open trace in Langfuse** button (or <http://localhost:3000>), select the trace, and expand **Tree / Timeline** to view prompts (redacted), tokens, latencies, provider errors, and fallback events.

---

## Testing and Evaluation

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m pip check
& $py -m ruff format --check --no-cache src tests scripts
& $py -m ruff check --no-cache src tests scripts
.\.venv\Scripts\ty.exe check --error-on-warning src tests scripts
& $py scripts/run_tests.py -q -W error
& $py -m verilens.eval_runner --mode frozen --split all --gate 0.90 --out .venv/frozen-check.json
```

### Verified Measurements (Strictly Separated!)

| Suite | Release / Model | Result | What It Proves |
| --- | --- | --- | --- |
| Automated unit/integration/security tests | `e95ea5e` | **`179 passed, 34 subtests passed`** | Code integrity, SSRF, origin clustering, unit guards, setup scripts |
| Frozen deterministic eval (`n=32`, gate `>= 90%`) | `e95ea5e` | **`32/32` (`100%`)**, `0%` leaks | Verdict, independence, citation, & injection rules (*not live LLM accuracy*) |
| Clean-passage diagnostic (`n=7`, test-only) | `ab23df5` / `llama3.2:3b` | `6/7` (`85.7%`, `fb=0`) | Reasoning capacity given clean short passages (*provisional diagnostic*) |
| Live E2E dev (`dev_live_v2`, `n=16`, `eval_v2.2`) | Checkpoint B (`step4b`) / 3B | **`3/16` (`18.75%`)**, `41.7%` macro / `46.4%` micro entailment (`11/16`), `37.5%` fb, `51.2s` mean | Real baseline live accuracy — **below 90% target** |
| Live E2E dev (`dev_live_v2`, `n=16`, `eval_v2.2`) | Checkpoint C (`ckpt_c`) / 3B | **`2/16` (`12.5%`)**, `44.2%` macro / `48.7%` micro entailment (`13/16`), `12.5%` fb, `41.8s` mean | Major fallback/latency improvement; raw score lower (audited in [readiness report](docs/demo/presentation-readiness.md)) |
| Final unseen `live_v2` (`n=32`) | Draft dataset | **`PENDING` teammate review** | Never tuned on; reserved for independent final benchmark |

*(Note: `eval_v2.2` benchmarks above were run prior to the post-presentation `setup_local.py` addition and the `dfc2ab3f` / `2e95a175` surgical fixes. Re-benchmarking requires running `verilens.live_eval_v2` locally.)*

---

## Failure Recovery Demonstration

Test **application-level fallback** (`verilens-broken-nofallback` deliberately fails with no gateway fallback; `ResilientGateway` retries twice and recovers via `verilens-fast`):

```powershell
.\.venv\Scripts\python.exe -m verilens.gateway_smoke --live --protocol openai-chat --model verilens-broken-nofallback --fallback-to verilens-fast --trace
```

Expect `"fallback_used": true`, `"attempts": 3`, `"attempted_models": ["verilens-broken-nofallback", "verilens-broken-nofallback", "verilens-fast"]`, `"reported_model": "verilens-fast"`, `"trace_export_ok": true`, and a live `trace_url`.

- **Gateway-level fallback** happens inside LiteLLM (`verilens-broken-demo` → `verilens-fast`).
- **Application-level fallback** happens inside `ResilientGateway` (`verilens-broken-nofallback` → `verilens-fast`).

---

## Security and Guardrails

Implemented controls: strict Pydantic secret validation (`SecretStr`, never printed on error), regex credential/PII redaction before Langfuse export, `validate_public_url()` SSRF blocking (no loopback/private/metadata IPs, redirects disabled), upload type & 2 MB size limits, prompt-injection delimiters (`<untrusted_evidence>`), `extra="forbid"` request schemas, dimensional self-unit filtering, and fail-closed citation validation.

*Scope limitation:* This local configuration has **no user authentication or TLS** and is intended for loopback (`127.0.0.1`) review/demo use only — not direct public internet exposure.

---

## Troubleshooting

<details>
<summary><strong>Click to expand troubleshooting table (common setup & runtime issues)</strong></summary>

| Symptom | Diagnostic / Safe Fix |
| --- | --- |
| `git` or `py` not found | Install Git and Python 3.13 (enable Windows launcher `py`). Restart terminal. |
| Wrong Python version (`!= 3.13`) | `pyproject.toml` requires `>=3.13,<3.14`. Use `py -3.13 -m venv .venv`. |
| PowerShell blocks `Activate.ps1` / `npm` | Skip activation using `$py = ".\.venv\Scripts\python.exe"` and call `npm.cmd`. |
| Missing Python packages | Re-run `& $py -m pip install -e . -r requirements-dev.txt` and `& $py -m pip check`. |
| Docker cannot connect | Start Docker Desktop, switch to Linux containers, check `docker version`. |
| Port conflict (`5433`, `6380`, `4000`, `3000`, `8000`, `3001`) | Update `POSTGRES_PORT`/`REDIS_PORT` in `.env` or stop conflicting local service. |
| Postgres auth error on existing volume | Do **not** regenerate `POSTGRES_PASSWORD` for an existing volume; keep original `.env`. |
| Missing `vector` extension | Verify database name is `verilens` and inspect `docker compose logs postgres`. |
| Ollama unreachable / missing model | Start Ollama, run `ollama list`, pull `llama3.2:3b` and `nomic-embed-text:latest`. |
| LiteLLM cannot reach host Ollama | Test `docker compose exec litellm python3 -c "import urllib.request; print(urllib.request.urlopen('http://host.docker.internal:11434/api/tags', timeout=5).status)"` → expect `200`. |
| `401` / `403` from LiteLLM or Langfuse | Verify `AI_GATEWAY_API_KEY` is a valid virtual key and both Langfuse keys match the active project; restart FastAPI after editing `.env`. |
| No traces appearing in Langfuse | Run `gateway_smoke --live ... --trace` and check `trace_export_ok`; confirm `LANGFUSE_BASE_URL` matches `http://localhost:3000`. |
| Frontend cannot reach backend / CORS | Confirm FastAPI runs on `http://127.0.0.1:8000` and open UI via `http://localhost:3001`. |
| No production build on `npm run start` | Run `npm.cmd run build` inside `frontend/` first (or use `npm.cmd run dev`). |
| Empty document library | Run the Step 20 `--ingest-dir corpus` CLI command once. |
| Zero web results / `429` errors | Check `web_search_completed` metadata in Langfuse for provider error codes or network changes; free APIs rate-limit burst traffic. |
| All claims `unverified` | Inspect `Sources` snapshots — `supported` strictly requires `>= 2` independent origins containing explicit evidence. |
| Slow runs / low RAM or VRAM | Keep `max_iterations: 1`, use `verilens-fast` (3B), and close heavy browser tabs. |
| Git LF/CRLF warnings on Windows | Harmless line-ending normalization notices; verify with `git diff --check`. |

</details>

---

## Stopping and Restarting

- Stop FastAPI and Next.js with `Ctrl+C` in their respective terminals.
- Stop containers (preserving data volumes): `docker compose stop`.
- Restart later via [Option C](#option-c--restarting-an-existing-installation).
- Reinstall Python/Node dependencies only when `pyproject.toml`, `requirements-dev.txt`, or `package-lock.json` changes. Re-run `--ingest-dir corpus` only for new documents or a fresh DB volume.

---

## Current Limitations

- **Live E2E accuracy** on local `llama3.2:3b` (`3/16` B / `2/16` C on `dev_live_v2`) is below the `90%` fellowship target due to small-model extraction/unit-drift errors, overview-page truncation, and free public API limits.
- **Independent-origin strictness** can leave valid facts `unverified` when a second independent online source is not retrieved (e.g., MDN `EventSource` sub-page not yet followed from overview).
- **Local model inference cost** is reported as `Unavailable` (LiteLLM does not invent prices for Ollama).
- **Single-user local deployment** without auth, TLS, or Celery/Redis worker execution.
- **Pending human work:** independent teammate review of `live_v2` (32 cases) and timed user impact study.

---

## Future Roadmap

See the full prioritized backlog in [`docs/improvement-roadmap.md`](docs/improvement-roadmap.md):
- **P0:** Separate direct-answer vs context-only fields, deterministic claim-vs-quote unit consistency check, skip unchanged Round-2 reassessments.
- **P1:** Bounded query-aware link-following from authoritative overviews, free-provider resilience, `eval_v2.3` + unseen 32-case `live_v2` benchmark, stronger gateway model evaluation.
- **P2–P4:** Celery + Redis job queue, latency reduction, Playwright CI checks, auth/TLS deployment readiness.
- **P5–P6:** STAIR-inspired structure-aware hybrid retrieval behind `Retriever` protocol, timed human verification study.

---

## Additional Documentation

- [Architecture notes](docs/architecture.md) · [Implementation progress](docs/implementation-progress.md) · [Evaluation rubric](docs/evaluation-rubric.md)
- [Improvement roadmap (P0–P6)](docs/improvement-roadmap.md) · [Release reproducibility report](docs/acceptance/release-reproducibility.md)
- [Demo playbook](docs/demo-playbook.md) · [Demo runbook](docs/demo/demo-runbook.md) · [Presentation readiness](docs/demo/presentation-readiness.md) · [Reviewer Q&A](docs/demo/reviewer-questions.md) · [Architecture explained](docs/demo/architecture-explained.md)
- Historical acceptance reports: [0.2](docs/acceptance/0.2.md) · [0.3](docs/acceptance/0.3.md) · [1.1](docs/acceptance/1.1.md) · [1.2](docs/acceptance/1.2.md) · [A](docs/acceptance/milestone-a.md) · [B](docs/acceptance/milestone-b.md) · [C](docs/acceptance/milestone-c.md) · [D](docs/acceptance/milestone-d.md) · [Checkpoint A](docs/acceptance/checkpoint-a-baseline.md) · [Checkpoint B](docs/acceptance/checkpoint-b-report.md)
