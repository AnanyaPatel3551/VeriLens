# Evaluation rubric

Each rating is an engineering readiness estimate from 1 to 5. A rating of
1 is the floor for missing evidence. It does not mean the judges awarded
points. Compute each contribution as weight × rating / 5 and sum after each
completed phase. Phase 0 readiness was **23.8/100**. After live **Milestone A** verification
(real LiteLLM Proxy + Ollama + self-hosted Langfuse v2), estimated readiness
is **36.2/100** (floor 20.0 + above-floor 16.2). **The mandatory 60-point cap
is cleared** because both live AI Gateway routing and live Langfuse tracing
are now verified. This is an engineering self-assessment; no research success
rate has been measured yet.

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
| Reliability | Guardrails and safety | 6 | IN_PROGRESS | 2 | C, E | Config + trace secret/synthetic-PII redaction and live invalid-key rejection (`401`, non-retryable) verified. Prompt-injection and SSRF defenses remain open | Add URL validation & injection checks in Milestone B |
| Reliability | Consistency and reproducibility | 5 | IN_PROGRESS | 2 | A, B | Pinned setup and draft version exist. Need stable verdicts on frozen evidence | Record prompt, model and snapshot versions |
| Agent Architecture and Depth | Multi-agent design fit | 8 | NOT_STARTED | 1 | D | Need execution evidence for parallel search and corrective routing | Test graph fan-out, merge and termination |
| Agent Architecture and Depth | Code quality and readiness | 7 | IN_PROGRESS | 3 | A | Static checks and hosted CI pass. Containerization and the release evaluation gate remain open | Extend CI as services and evaluation cases mature |
| Agent Architecture and Depth | Tool and data integration | 5 | IN_PROGRESS | 2 | E | Live LiteLLM + Ollama chat, 768-dim embeddings, and Postgres+pgvector container healthy. Search/extraction and corpus ingestion remain open | Build web & document retrieval in Milestone B |
| Observability and Gateway | Langfuse tracing depth | 6 | TESTED | 4 | E | 4 live traces verified via read-back API (`SPAN`, `GENERATION`, `EVENT`, tokens, `cost_status: unavailable`, `secret_leaked: false`). Full multi-agent pipeline spans pending | Propagate traces across LangGraph nodes in Milestone B |
| Observability and Gateway | Evaluation and scores | 4 | IN_PROGRESS | 1 | B | Need versioned human and judge results per release | Review draft cases before scoring |
| Observability and Gateway | AI Gateway setup | 5 | TESTED | 4 | E | Live LiteLLM Proxy + Ollama routing, restricted virtual key (`max_budget: 5.0`, `rpm_limit: 60`), invalid-key rejection, 768-dim embeddings, and gateway-level fallback verified | Keep virtual key tracking active across Milestone B runs |
| User Interface | Usability and flow | 6 | NOT_STARTED | 1 | — | New-user task completed unaided | Define an observed research task |
| User Interface | Transparency of agent work | 5 | NOT_STARTED | 1 | — | Live progress, sources, uncertainty and verdict reasons | Define typed events with stable IDs |
| User Interface | Visual polish and accessibility | 4 | NOT_STARTED | 1 | — | Desktop and mobile layouts, contrast and keyboard tests | Review original wireframe with user |
| Presentation | Live demo | 7 | NOT_STARTED | 1 | — | Three live questions, trace and controlled recovery | Identify reproducible demo scenarios |
| Presentation | Clarity of story and architecture | 5 | IN_PROGRESS | 1 | D | Need a timed explanation under ten minutes | Connect user problem to architecture and trade-offs |
| Presentation | Q&A | 3 | NOT_STARTED | 1 | — | Specific evidence on cost, failures and limits | Prepare answers from measured runs |
| Impact and Problem Fit | Real-world value | 6 | NOT_STARTED | 1 | — | Validated user group and comparable manual baseline | Interview intended users and time matched tasks |
| Impact and Problem Fit | Cost and latency efficiency | 4 | NOT_STARTED | 1 | — | Cost per report and p95 latency with sample size | Capture wall-clock timing and missing cost explicitly |
