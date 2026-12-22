# Evaluation rubric

Each rating is an engineering readiness estimate from 1 to 5. A rating of
1 is the floor for missing evidence. It does not mean the judges awarded
points. Compute each contribution as weight × rating / 5 and sum after each
completed phase. Phase 0 readiness was **23.8/100**. After live **Milestone A** (`36.2/100`)
and **Milestone B** (`47.8/100`), **Milestone C** adds the FastAPI backend,
Postgres run/event persistence, ordered SSE streaming, and responsive
editorial Next.js workspace (live on `:8000` & `:3001`). Estimated readiness
is **56.8/100** (floor 20.0 + above-floor 36.8). **The mandatory 60-point cap
is cleared.** Golden dataset task success is measured in Milestone D.

The project is capped at 60 without both working Langfuse tracing and gateway
routing. Tie-breakers prioritize reliability, presentation, then UI.
Allowed statuses are NOT_STARTED, IN_PROGRESS, IMPLEMENTED, TESTED and VERIFIED.
Reserve VERIFIED for actual acceptance evidence.

## Evidence register

Each evidence code identifies the relevant files, test commands and results.
No Langfuse traces exist for these offline checks. Record a trace URL or ID
for each live check when available. A dash means no implementation, executed
test or trace for the criterion yet.

| Code | Files | Command and result | Trace |
| --- | --- | --- | --- |
| A | `pyproject.toml`, `requirements-dev.txt`, `tests/test_initialization.py`, `scripts/run_tests.py`, `tests/test_runner.py`, `.github/workflows/ci.yml` | Dependency, formatting, lint, type and pytest checks passed locally and in [CI for f8fbba2](https://github.com/AnanyaPatel3551/VeriLens/actions/runs/50752194880). [Commands and results](acceptance/0.3.md) | None |
| B | `evals/datasets/development.json`, `tests/test_evaluation_cases.py` | `python scripts/run_tests.py -v tests/test_evaluation_cases.py` passed seven input checks. No research questions scored | None |
| C | `.gitignore`, `.env.example`, `src/verilens/config.py`, `tests/test_config.py` | 22 configuration tests and full regression passed. Personal redaction and recovery checks passed. [Run #3](https://github.com/AnanyaPatel3551/VeriLens/actions/runs/50789508504) | None |
| D | `docs/architecture.md` | Design only. No execution evidence | None |
| E | `src/verilens/gateway.py`, `src/verilens/gateway_resilience.py`, `src/verilens/tracing.py`, `docker-compose.yml`, `infra/litellm/config.yaml`, `tests/test_gateway_resilience.py`, `tests/test_tracing.py` | Ruff, `ty`, `75 passed, 13 subtests`; all 4 pinned containers `(healthy)`; live chat, 768-dim embed, gateway/app fallback, invalid-key rejection, and Langfuse read-back (`secret_leaked: false`) passed | `3c68a1b4-62ad-4b95-97ed-31c2fa076ceb`, `5fd9f32b-8f6d-492e-aa53-2f27df56cfbc`, `1d492029-08e8-47ef-8f6a-dd6e765063a7`, `513d580b-e1ff-4720-97ef-d4276a638afb` |
| F | `src/verilens/schemas.py`, `src/verilens/safety.py`, `src/verilens/retrieval/`, `src/verilens/agents/`, `src/verilens/graph.py`, `src/verilens/cli.py`, `corpus/`, `tests/test_milestone_b.py` | Ruff, `ty`, `85 passed, 13 subtests`; fixture CLI `supported: 1` (`Citation Check: PASS`); live E2E run ingested 4 corpus docs into pgvector, fetched Wikipedia + OpenAlex, ran 2 LangGraph rounds (`Citation Check: PASS`, `secret_leaked: false`) | `5ab8594c-9a49-43d5-bc92-eba861a8349b` |
| G | `src/verilens/storage.py`, `src/verilens/api.py`, `tests/test_api.py`, `frontend/` | Ruff, `ty`, `89 passed, 13 subtests`; `tsc --noEmit` & `next build` PASS; live `:8000/api/health` (all 3 services `healthy`), 4 real pgvector docs, Postgres run persistence, and `:3001/` HTTP 200 | Seeded run `6b888e04-4532-4b94-bf0a-8ff48919697e` |

## Criteria

Feature 1.2 has local synthetic evidence only. Run
`python scripts/run_tests.py -q tests/test_gateway.py` for 21 adapter tests.
The full suite passed 57 tests and 13 subtests. These cover deadlines,
safe errors, typed responses, usage, request IDs and caller-driven recovery.
Files are `src/verilens/gateway.py`, `src/verilens/gateway_smoke.py` and
`tests/test_gateway.py`. Offline [personal fixture checks](acceptance/1.2.md)
passed in PowerShell. No live gateway route, billed cost or Langfuse span is
verified (no fellowship gateway; local LiteLLM + Ollama + self-hosted Langfuse
planned in Milestone A). Ratings are unchanged until live integration evidence
exists.

| Category | Criterion | Weight | Status | Rating | Evidence | Required evidence and remaining gap | Next action |
| --- | --- | ---: | --- | ---: | --- | --- | --- |
| Reliability | Task success on golden dataset | 8 | IN_PROGRESS | 1 | B | At least 90% on 30+ human-reviewed cases in Langfuse. Two unlabelled drafts exist | Review origins and labels, expand toward 40 cases |
| Reliability | Error handling, retries and fallbacks | 6 | TESTED | 4 | E | Live gateway-level (`verilens-broken-demo`) and app-level (`verilens-broken-nofallback`→`verilens-fast`) fallbacks verified in Langfuse with retry/fallback events | Exercise recovery during end-to-end research runs |
| Reliability | Guardrails and safety | 6 | TESTED | 3 | C, E, F | Secret/PII redaction, live invalid-key rejection, SSRF IP/URL validation, prompt-injection detection, and `<untrusted_evidence>` boundaries tested | Add adversarial injection suite in Milestone D |
| Reliability | Consistency and reproducibility | 5 | IN_PROGRESS | 3 | A, B, F | Pinned Docker digests & deps, prompt versions, local snapshots, stable IDs, deterministic verdicts & citation checks | Measure repeatability on frozen golden cases in Milestone D |
| Agent Architecture and Depth | Multi-agent design fit | 8 | TESTED | 4 | D, F | Real LangGraph parallel fan-out/fan-in (`web_search`, `document_search`), bounded conditional re-search loop, and deterministic verdict/citation separation verified live | Expose live events via FastAPI SSE in Milestone C |
| Agent Architecture and Depth | Code quality and readiness | 7 | TESTED | 4 | A, F | Strictly typed (`ty`), Ruff clean, `85 passed, 13 subtests`, modular `retrieval/` contract, hosted CI green | Add FastAPI/Next.js checks & eval gate in Milestones C–D |
| Agent Architecture and Depth | Tool and data integration | 5 | TESTED | 4 | E, F | Live LiteLLM + Ollama, 768-dim Postgres+pgvector RAG with 4-doc corpus, live Wikipedia + OpenAlex web search, and local snapshots verified | Tune `verilens-primary` (8B) prompts & add user upload UI in Milestone C |
| Observability and Gateway | Langfuse tracing depth | 6 | TESTED | 5 | E, F | 40-observation live multi-agent trace verified via read-back API (`SPAN`, `GENERATION`, `EVENT`, tokens, `cost_status: unavailable`, `secret_leaked: false`) | Attach eval scores per release in Milestone D |
| Observability and Gateway | Evaluation and scores | 4 | IN_PROGRESS | 1 | B | Need versioned human and judge results per release | Review draft cases before scoring |
| Observability and Gateway | AI Gateway setup | 5 | TESTED | 4 | E | Live LiteLLM Proxy + Ollama routing, restricted virtual key (`max_budget: 5.0`, `rpm_limit: 60`), invalid-key rejection, 768-dim embeddings, and gateway-level fallback verified | Keep virtual key tracking active across Milestone B runs |
| User Interface | Usability and flow | 6 | TESTED | 4 | G | Complete New research → Live SSE → Report → History → Library → Evaluations flow running live on `:3001` | Conduct unaided new-user walkthrough & refine |
| User Interface | Transparency of agent work | 5 | TESTED | 4 | G | Live SSE stages, Claim Evidence Inspector (score breakdown, independence notes, snapshots), disputed/unverified retention, and Trace & cost tab | Record live Langfuse link on full demo run |
| User Interface | Visual polish and accessibility | 4 | TESTED | 4 | G | Original VeriLens editorial design (serif/sans/mono), solid/wavy/dotted underlines + icons (never color alone), responsive drawer & focus styles | Verify mobile viewport & keyboard focus manually |
| Presentation | Live demo | 7 | NOT_STARTED | 1 | — | Three live questions, trace and controlled recovery | Identify reproducible demo scenarios |
| Presentation | Clarity of story and architecture | 5 | IN_PROGRESS | 1 | D | Need a timed explanation under ten minutes | Connect user problem to architecture and trade-offs |
| Presentation | Q&A | 3 | NOT_STARTED | 1 | — | Specific evidence on cost, failures and limits | Prepare answers from measured runs |
| Impact and Problem Fit | Real-world value | 6 | NOT_STARTED | 1 | — | Validated user group and comparable manual baseline | Interview intended users and time matched tasks |
| Impact and Problem Fit | Cost and latency efficiency | 4 | NOT_STARTED | 1 | — | Cost per report and p95 latency with sample size | Capture wall-clock timing and missing cost explicitly |
