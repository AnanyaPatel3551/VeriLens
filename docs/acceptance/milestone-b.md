# Milestone B — Multi-Agent Research Pipeline (Phases 2–7)

Status: **IMPLEMENTED & LIVE E2E TESTED (AWAITING USER ACCEPTANCE & COMMIT APPROVAL)**.

## What Was Built

| Component | File | Key Guarantees |
| --- | --- | --- |
| Typed contracts & limits | [schemas.py](../../src/verilens/schemas.py) | Stable IDs, `ResearchLimits`, `SourceSnapshot`, `EvidencePassage`, `ClaimVerdict`, `ConfidenceBreakdown` (explicitly non-calibrated heuristic), `ResearchReport` |
| Safety & SSRF guards | [safety.py](../../src/verilens/safety.py) | Blocks private/loopback/link-local/metadata IPs, creds in URLs, non-http(s); canonicalizes URLs; flags prompt injection |
| Swappable retriever contract | [retrieval/base.py](../../src/verilens/retrieval/base.py) | `Retriever.retrieve(query, filters, top_k)` ready for future STAIR hybrid retriever |
| Snapshots & passage prep | [retrieval/snapshots.py](../../src/verilens/retrieval/snapshots.py) | Saves sanitized snapshots under ignored `snapshots/`, deterministic chunking with overlap, hash deduplication |
| Zero-cost web retrieval | [retrieval/web.py](../../src/verilens/retrieval/web.py) | Tavily when `TAVILY_API_KEY` exists; otherwise free Wikipedia + OpenAlex APIs with compliant `User-Agent`, SSRF validation & stdlib HTML text extractor |
| PostgreSQL + pgvector RAG | [retrieval/documents.py](../../src/verilens/retrieval/documents.py) | `VECTOR(768)` schema migration, LiteLLM `verilens-embed` embeddings, cosine similarity (`>= 0.40` filter), publisher filter, plus `InMemoryDocumentRetriever` |
| Planner Agent (`planner_v1`) | [agents/planner.py](../../src/verilens/agents/planner.py) | Bounded sub-questions & web/doc queries, deterministic fallback on malformed output |
| Fact-Checker Agent | [agents/fact_checker.py](../../src/verilens/agents/fact_checker.py) | Atomic claims, verbatim substring & ID checks, conservative domain/DOI/shingle independence clustering, deterministic verdict rules (`>=2` independent origins for `supported`), explainable confidence, targeted follow-ups |
| Synthesizer Agent | [agents/synthesizer.py](../../src/verilens/agents/synthesizer.py) | Deterministic `S1..Sn` citation registry from stored metadata, preserves all `disputed`/`unverified` claims in ledger, `validate_report_citations()` |
| LangGraph orchestration | [graph.py](../../src/verilens/graph.py) | `StateGraph` with reducer-merged parallel `[web_search, document_search]`, bounded conditional re-search loop, duplicate-query prevention, typed `on_event` hook |
| End-to-end CLI | [cli.py](../../src/verilens/cli.py) | Supports `--fixture` and `--live`, `--ingest-dir`, `--out`, `--json` |
| Local corpus | [corpus/](../../corpus/) | 4 original factual reference notes (`binary_decimal_units.md`, `python_tomllib.md`, `server_sent_events.md`, `source_independence.md`) |

## Automated & Live Verification Evidence

- **Static checks:** `ruff format --check` (`29 files`), `ruff check`, `ty check --error-on-warning` — all passed.
- **Regression & Milestone B tests:** **`85 passed, 13 subtests passed`** (includes SSRF bug caught & fixed during testing where `UnsafeURLError` subclassed `ValueError`).
- **Fixture E2E CLI:** `python -m verilens.cli "How many bytes are in one MiB compared to one MB?" --fixture` → `supported: 1`, `origins: 2`, `Citation Check: PASS`.
- **Live E2E Run (real pgvector + Wikipedia + OpenAlex + LiteLLM/Ollama `verilens-fast` + Langfuse):**
  - Trace URL: `http://localhost:3000/trace/5ab8594c-9a49-43d5-bc92-eba861a8349b`
  - **40 observations** verified via read-back API (`secret_leaked: false`): `SPAN:planner` (1), `SPAN:web_search` (2), `SPAN:document_search` (2), `SPAN:fact_check` (2), `GENERATION:planner.complete` (1), `GENERATION:document_search.embed` (5), `GENERATION:claim_extractor.complete` (1), `GENERATION:fact_checker.complete` (16), `EVENT:web_search_completed` (5), `EVENT:document_search_completed` (5).
  - `Iterations: 2`, `Tokens: 24399`, `Cost USD: unavailable`, `Latency: 76.78s`, `Citation Check: PASS`.
  - **Honest quality observation:** Using the small 3B local model (`verilens-fast` / `llama3.2:3b`), JSON compliance struggled on extraction/assessment so all 8 claims remained honestly `unverified` instead of hallucinating citations or promoting uncorroborated facts. Tuning prompts + running `verilens-primary` (`llama3:latest` 8B) for Milestone D's golden evaluation will quantify actual task success & verdict agreement!

## Quick Personal Walkthrough (PowerShell)

```powershell
cd C:\verilens
.venv\Scripts\python.exe -m verilens.cli "How many bytes are in one MiB compared to one MB?" --fixture
```

And open the live 40-observation trace in your browser:
`http://localhost:3000/trace/5ab8594c-9a49-43d5-bc92-eba861a8349b`
