# Milestone E.3 — Evidence Coverage, Web Resilience & Bounded Research Recovery

Status: **AWAITING USER REVIEW & APPROVAL BEFORE COMMIT/PUSH**
Prior checkpoint: **`e89dd71`** (Milestone E.2b — **GitHub Actions CI Run #10 `success`**: `https://github.com/AnanyaPatel3551/VeriLens/actions/runs/51270773579`).
External API cash spend: **`\$0.00`**. Default model: **`verilens-fast` (`ollama/llama3.2:3b`)**. STAIR: **Not implemented.**

## 1. Root-Cause Taxonomy (10 Failing `development` Cases, `live_eval_fast_v5_dev16.json`)

| Failure Category | Count | Affected Cases | Evidence |
| --- | ---: | --- | --- |
| **Schema bug (`qualifiers: null` → unnecessary fallback)** | **8/10** | `units-001`, `units-002`, `synd-001`, `disp-002`, `sse-001`, `sse-002`, `inj-001`, `sci-001` | Real Langfuse traces showed valid `claim_extractor` JSON rejected by Pydantic `qualifiers: str` instead of `str \| None`! |
| **Fragment claims extracted (`"text/event-stream"`, `"100 °C"`)** | 2/10 | `sse-001`, `sci-001` | `claim_extractor_v2` returned bare phrases instead of full declarative propositions. |
| **Insufficient independent origins / single-round stop (`max_iterations=1`)** | 6/10 | `units-001`, `origin-002`, `disp-001`, `disp-002`, `sse-001`, `sci-001` | No round-2 targeted recovery ran (`retry_rate: 0.0%`). |
| **External rate limiting (`openalex:http_429`, `Retry-After: 10s`)** | 34–35 hits | Held-out Stage E + E.3a `dev4` | Live probe confirmed Wikipedia `200`, **OpenAlex `429` (`Retry-After: 10`)**, Crossref `200`. |
| **Failure to address user's exact proposition / evaluation mismatch** | 3/10 | `sse-002`, `synd-001`, `inj-001` | Meta-questions lacked target entity/claim; `sse-002` prepared for **human adjudication** (not dismissed!) in [adjudication_sse_002.md](../../evals/adjudication_sse_002.md). |
| **Incorrect stance / conservative 3B abstention** | 5/10 | `units-001`, `origin-002`, `disp-001`, `disp-002`, `sci-001` | `llama3.2:3b` frequently labels valid paraphrased support as `neutral`. |
| **Mid-JSON truncation (`claim_assessor`)** | **0/10** | *(Fixed in `v5` `max_completion_tokens=300`)* | `bad_schema=0, trunc_json=0` across all 100+ assessor calls audited. |

## 2. Changes Implemented

1. **Structured `missing_evidence` & `research_recovery_round` tracing** ([schemas.py](../../src/verilens/schemas.py), [fact_checker.py](../../src/verilens/agents/fact_checker.py), [graph.py](../../src/verilens/graph.py)):
   - Added `ClaimVerdict.missing_evidence` describing the exact gap (*"Only 1 independent origin..."*, *"Conflicting evidence..."*, *"No verified supporting passage..."*).
   - `follow_up_query` now uses targeted `shorten_query(claim.text, max_terms=4)` instead of repeating raw broad sentences.
   - `prepare_followup_node` emits Langfuse event **`research_recovery_round`** (verified live in trace **`8307ae2b-9b81-4c96-b9a9-7464ad47d26e`**).
2. **`claim_extractor_v3` & `qualifiers: str | None` fix** ([fact_checker.py](../../src/verilens/agents/fact_checker.py)):
   - Accepted `qualifiers: str | None = ""` (stops throwing away valid LLM JSON!).
   - Enforced complete declarative sentence extraction (`>= 4` words, rejects bare terms like `"text/event-stream"`).
3. **Public web retrieval resilience** ([web.py](../../src/verilens/retrieval/web.py), [live_eval.py](../../src/verilens/live_eval.py)):
   - Per-provider async minimum-interval rate limiting (`0.35s`).
   - Bounded exponential backoff respecting `Retry-After` on `502`/`503`/`504`/timeouts (never retries `400`/`403`/`404`).
   - **Per-provider `429` cooldown circuit-breaker** honoring `Retry-After` (stopped hammering OpenAlex!).
   - **Safe in-process TTL cache** (real HTTP `200` responses only; zero fabrication on outage), shared across cases in `live_eval.py`.
   - **Free, keyless scholarly fallback (`api.crossref.org/works`)** invoked **only** when OpenAlex fails or is in cooldown.
4. **Human adjudication & unseen benchmark templates:**
   - [adjudication_sse_002.md](../../evals/adjudication_sse_002.md) (`PENDING` independent human sign-off — `unsupported_leak` flag preserved!).
   - [unseen_final_review_template.md](../../evals/datasets/unseen_final_review_template.md) (`PENDING` fresh unseen cases — inspected `held_out.json` NOT re-tuned!).

## 3. Before-and-After Comparison (Same 4 `development` Cases, `verilens-fast`)

| Metric | `v3` (`iter=1`) | `v5` (`iter=1`) | `E.3a` (`iter=2`, no cooldown) | `E.3b` (`iter=2`, cooldown + Crossref) |
| --- | ---: | ---: | ---: | ---: |
| Task success rate | **`2/4` (`50%`)** | `1/4` (`25%`) | `0/4` (`0%`) | `1/4` (`25%`) |
| `public_web_source_failed` warnings | N/A | N/A | `34` | **`4` (`-88%`)** |
| Retry rate (`iterations > 1`) | `0%` | `0%` | `100%` | **`100%`** |
| Retrieval hit / relevance | `100%` / N/A | `100%` / `100%` | `100%` / `100%` | **`100%` / `100%`** |
| Citation accuracy (denom.) | `100%` (4) | `100%` (4) | `100%` (4) | **`100%` (4)** |
| Citation coverage | N/A | `83.3%` | `75.0%` | **`91.7%` (`11/12`)** |
| Correct abstention | `100%` | `100%` | `0.0%` | **`100.0%`** |
| False abstention | `33.3%` | `66.7%` | `0.0%` | **`33.3%`** |
| Unsupported claim leaks | `0%` | `0%` | `0%` | **`0%`** |
| Fallback rate | `50%` | **`25%`** | **`25%`** | `75%` |
| Mean / p50 / p95 latency | `37.2 / 26.0 / 56.7s` | **`22.3 / 15.8 / 32.0s`** | `39.2 / 35.1 / 50.7s` | `60.5 / 54.7 / 74.2s` |
| Total tokens | `25,625` | **`14,321`** | `26,775` | `33,074` |
| Langfuse eval trace | `09b8204f-...` | `348923d6-...` | `1d71cc2d-...` | `bcdb0cfc-...` |

> **Historical baselines preserved:** `dev16` (`v5`, `max_completion_tokens=200`): `6/16` (`37.5%`). `held_out16` (`v5`, `max_completion_tokens=300`): `7/16` (`43.75%`). Deterministic frozen-evidence: `32/32` (`100%`). Overall live accuracy milestone remains **`TESTED` (below `≥90%` target), NOT `VERIFIED`**.

## 4. Time-Boxed Decision & Recommended Fellowship Demo Configuration

Per Task 6/7, we **did NOT run `dev16` at `60.5s/case` (~16 min)** because `E.3b` (`max_iterations=2`) improved web reliability (`-88%` errors), citation coverage (`91.7%`), and false abstention (`33.3%`), **but did not surpass `v3` (`2/4`) task success** and increased latency **2.7×** (`22.3s → 60.5s`) due to metadata-only Crossref fallback records + local 3B recall limits.

**Recommended stable demo configuration (`\$0.00` spend):**
- Keep **E.3b codebase** (cooldown circuit-breaker, TTL cache, Crossref fallback, `qualifiers: str | None` fix, `claim_extractor_v3`, `research_recovery_round` tracing, `135/135` tests).
- Use **`verilens-fast` (`ollama/llama3.2:3b`)** + **`max_iterations=1`** as default for snappy live UI demos (`~21–24s/run`), and **`max_iterations=2`** specifically when demonstrating bounded recovery (`trace 8307ae2b-9b81-4c96-b9a9-7464ad47d26e`).
- **Highest-ROI post-fellowship upgrade:** Enable free-tier `TAVILY_API_KEY` (1,000 req/month free) and/or stronger gateway model credits without altering the LiteLLM + LangGraph + verifier architecture.

## 5. Automated Checks & Personal Verification Commands

- Ruff format: `40 files left unchanged`
- Ruff check: **`All checks passed!`**
- `ty check --error-on-warning`: **`All checks passed!`**
- `scripts/run_tests.py -q -W error`: **`135 passed, 13 subtests passed in 8.18s`**

```powershell
cd C:\verilens
Get-Content evals\results\live_eval_fast_e3b_dev4.json | Select-Object -First 45
.venv\Scripts\python.exe -m ruff check --no-cache src tests scripts
.venv\Scripts\ty.exe check --error-on-warning src tests scripts
.venv\Scripts\python.exe scripts/run_tests.py -q -W error
```

Langfuse traces:
- E.3a recovery loop (`round=2` verified): `http://localhost:3000/trace/8307ae2b-9b81-4c96-b9a9-7464ad47d26e`
- E.3b aggregate eval (`bcdb0cfc-...`): `http://localhost:3000/trace/bcdb0cfc-3d3a-4eec-8cad-3baed1db8cae`
- `sse-002` human adjudication: `http://localhost:3000/trace/92b78f9a-e905-4efb-bbdc-7453a69f9fb3`
