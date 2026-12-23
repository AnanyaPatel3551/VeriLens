# Evaluation rubric

Each rating is an engineering readiness estimate from 1 to 5. A rating of
1 is the floor for missing evidence. It does not mean the judges awarded
points. Compute each contribution as weight × rating / 5 and sum after each
completed phase. Phase 0 readiness was **23.8/100**. Across **Milestones A–D** (live
LiteLLM + Ollama + Langfuse v2, LangGraph parallel pipeline + pgvector RAG,
FastAPI SSE + editorial Next.js UI, 32-case golden dataset + eval runner +
Langfuse scores + adversarial safety suite + CI gate + demo playbook),
estimated engineering readiness is **76.6/100** (floor 20.0 + above-floor
56.6). **The mandatory 60-point cap is cleared.** This is an honest
engineering self-assessment, not a judges' score. Live LLM extraction
variance and external human label review are explicitly disclosed gaps.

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
| H | `evals/datasets/development.json`, `evals/datasets/held_out.json`, `src/verilens/eval_runner.py`, `tests/test_security_and_evals.py`, `.github/workflows/ci.yml`, `docs/demo-playbook.md` | Ruff, `ty`, `107 passed, 13 subtests`; initial `29/32` (`90.62%`) caught 3 excerpt typos → corrected `32/32` (`100%`), `0%` unsupported leaks, `100%` repeatability; CI eval gate + frontend build configured | Initial `e4431c26-3576-40ed-b1ec-975ba7175382`, fixed `c82e1e84-f99d-47a7-bf95-855b85824e7b` |
| I | `src/verilens/retrieval/{documents,web}.py`, `src/verilens/agents/fact_checker.py`, `src/verilens/live_eval.py`, `tests/test_milestone_e2b.py`, `docs/acceptance/milestone-e2b.md` | Ruff, `ty`, `129 passed, 13 subtests`; CI Run #10 `success` (`e89dd71`); `dev16` (`200` tok) `6/16` (`37.5%`), `held_out16` (`300` tok) `7/16` (`43.75%`, different assessor token limits) | `dev16` `caa1de1d-b740-4515-95ff-32d714912baa`, `held_out16` `412f5715-949c-4e46-ac03-fc6ecaa8308b` |
| J | `src/verilens/schemas.py`, `src/verilens/agents/fact_checker.py`, `src/verilens/graph.py`, `src/verilens/retrieval/web.py`, `tests/test_milestone_e3.py`, `evals/adjudication_sse_002.md`, `docs/acceptance/milestone-e3.md` | Ruff, `ty`, `135 passed, 13 subtests`; committed at `81fa4cb`; OpenAlex `429` cooldown + Crossref cut warnings `34→4` (`-88%`) | Recovery `8307ae2b-9b81-4c96-b9a9-7464ad47d26e`, E.3b `bcdb0cfc-3d3a-4eec-8cad-3baed1db8cae` |
| K | `src/verilens/eval_v2.py`, `src/verilens/live_eval_v2.py`, `evals/datasets/dev_live_v2/dev_suite.json`, `evals/datasets/live_v2/candidates_draft.json`, `tests/test_eval_v2.py`, `tests/test_live_eval_v2.py`, `docs/acceptance/checkpoint-a-baseline.md` | Ruff, `ty`, `155 passed, 17 subtests`; committed at `348c439`/`e351be9`/`f13c5bb` (CI Run #12 `success`); `eval_v2` 16-case baseline: `2/16`, `0%` leaks, `judge_grounding_proxy=37.3%` | `3e9735ab-512f-4524-aa73-482775e8de37` |
| L | `src/verilens/eval_v2_2.py`, `src/verilens/agents/{fact_checker,judge_v2}.py`, `src/verilens/retrieval/{documents,snapshots,web}.py`, `tests/{test_eval_v2_2,test_step4_upgrades}.py`, `docs/acceptance/checkpoint-b-report.md` | Ruff, `ty`, **`165 passed, 17 subtests`**; Step 3 clean-passage diagnostic **`6/7` (`85.7%`, `fb=0`)**; Step 4/4b live `dev_live_v2`: **`3/16` (`18.75%`)**, `TP` `1→2` (`0 FP`), prop recall `70.6%`, `0%` leaks, `100%` structural cites, `judge_v2` excerpt entailment **`41.7%–47.7%`** | Step 4 `79c4fa28-2c64-4a7f-8282-21e52e3c5083`, Step 4b `f4b04cd0-792d-48cc-9a6a-84584f2c9f92` |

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
| Reliability | Task success on golden dataset | 8 | TESTED | 4 | B, H | 32 frozen cases (`16` dev + `16` held-out): initial `29/32` (`90.62%`), fixed `32/32` (`100%`) recorded in Langfuse. Live LLM-extraction benchmark & external human audit remain open | Run live benchmark with stronger model when credits available |
| Reliability | Error handling, retries and fallbacks | 6 | TESTED | 4 | E | Live gateway-level (`verilens-broken-demo`) and app-level (`verilens-broken-nofallback`→`verilens-fast`) fallbacks verified in Langfuse with retry/fallback events | Demonstrate live during presentation |
| Reliability | Guardrails and safety | 6 | TESTED | 4 | C, E, F, H | Config + trace secret/synthetic-PII redaction, invalid-key rejection, SSRF IP/URL blocks, prompt-injection heuristics, and `<untrusted_evidence>` boundaries tested | Expand adversarial fuzzing if exposed publicly |
| Reliability | Consistency and reproducibility | 5 | TESTED | 4 | A, B, F, H | Pinned Docker digests & deps, versioned prompts/datasets, snapshots, `100%` repeatability on 32 frozen cases | Document external web/LLM nondeterminism during Q&A |
| Agent Architecture and Depth | Multi-agent design fit | 8 | TESTED | 4 | D, F | Real LangGraph parallel fan-out/fan-in (`web_search`, `document_search`), bounded conditional re-search loop, and deterministic verdict/citation separation verified live | Add STAIR hybrid retriever post-baseline |
| Agent Architecture and Depth | Code quality and readiness | 7 | TESTED | 4 | A, F, G, H | Strictly typed (`ty`), Ruff clean, `107 passed, 13 subtests`, CI evaluation gate (`>= 90%`) & Next.js build job | Add containerized API/UI Compose profiles if deploying |
| Agent Architecture and Depth | Tool and data integration | 5 | TESTED | 4 | E, F | Live LiteLLM + Ollama, 768-dim Postgres+pgvector RAG with 4-doc corpus + live upload, live Wikipedia + OpenAlex web search, and local snapshots | Optional Tavily/Firecrawl keys for broader web recall |
| Observability and Gateway | Langfuse tracing depth | 6 | TESTED | 5 | E, F, H | Live 40-observation multi-agent trace + gateway/app fallback traces + golden eval scores verified via read-back API (`secret_leaked: false`) | Attach per-release eval traces in CI when hosted |
| Observability and Gateway | Evaluation and scores | 4 | TESTED | 4 | B, H | Versioned 32-case split dataset (`v1.0`), reproducible runner, Langfuse scores recorded per release | Add external human reviewer sign-off + LLM judge |
| Observability and Gateway | AI Gateway setup | 5 | TESTED | 4 | E | Live LiteLLM Proxy + Ollama routing, restricted virtual key (`max_budget: 5.0`, `rpm_limit: 60`), invalid-key rejection, 768-dim embeddings, and gateway-level fallback verified | Keep virtual key tracking active |
| User Interface | Usability and flow | 6 | TESTED | 4 | G | Complete New research → Live SSE → Report → History → Library → Evaluations verified live in user screenshots on `:3001` | Conduct timed unaided new-user test |
| User Interface | Transparency of agent work | 5 | TESTED | 4 | G | Live per-claim SSE stages, Claim Evidence Inspector, score breakdown, independence notes, disputed/unverified retention, and Trace & cost tab | Demo live |
| User Interface | Visual polish and accessibility | 4 | TESTED | 4 | G | Original VeriLens editorial design (serif/sans/mono), solid/wavy/dotted underlines + icons (never color alone), responsive drawer & focus styles | Audit contrast/keyboard in browser |
| Presentation | Live demo | 7 | IMPLEMENTED | 3 | H | Demo playbook with 3 live scenarios & verified failure-recovery traces ready | Rehearse live run-through (< 10 min) |
| Presentation | Clarity of story and architecture | 5 | IMPLEMENTED | 4 | D, H | Clear problem, user group, architecture, zero-cost design & trade-offs documented in `docs/demo-playbook.md` | Practice delivery |
| Presentation | Q&A | 3 | IMPLEMENTED | 4 | H | Honest measured latency, cost, `29/32→32/32` eval story, and limitations documented | Review numbers before judging |
| Impact and Problem Fit | Real-world value | 6 | IN_PROGRESS | 2 | D, H | Clear target user group (analysts, students, researchers needing auditable uncertainty); timed manual baseline comparison still open | Run 1–2 matched manual-vs-VeriLens timing checks |
| Impact and Problem Fit | Cost and latency efficiency | 4 | TESTED | 3 | E, F, H | Measured `\$0.00` external API cost (unavailable fields explicit), warm `0.12–0.49s`, cold `32–95s`, 2-round E2E `~77–128s`, eval `p50/p95` reported | Benchmark `Rounds=1` vs `Rounds=2` |
