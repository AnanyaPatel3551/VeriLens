# Milestone E.2b — Retrieval, Single-Passage Assessment & Split 32-Case Live Evaluation

Status: **AWAITING USER REVIEW & APPROVAL BEFORE COMMIT/PUSH**
External API cash spend: **`\$0.00`** (100% local Ollama inference routed through LiteLLM Proxy).
STAIR-inspired hybrid retrieval: **Not implemented (deferred until post-baseline).**
Golden dataset labels: **Unchanged (`v1.0`, `development` 16 + `held_out` 16).**
Independent-source policy: **Unchanged (`≥2` independent origins required for `supported`).**

## 1. Engineering Changes Implemented

1. **Configurable document relevance filtering (`src/verilens/retrieval/documents.py`):**
   - Added `DEFAULT_MIN_SIMILARITY` (`DOC_MIN_SIMILARITY`, default `0.55`), `DEFAULT_HIGH_SIMILARITY_BYPASS` (`DOC_HIGH_SIMILARITY_BYPASS`, default `0.65`), `extract_content_tokens()`, and `passes_doc_relevance()`.
   - Empirical live threshold sweep (`verilens-embed` against PostgreSQL `corpus/`, 7 dev queries): `0.55 + keyword overlap (0.65 bypass)` eliminated **18/18 off-topic corpus leaks** while keeping **100%** of relevant documents (`units-001` `0.742`, `units-002` `0.788`, `origin-002` `0.847`, `source_independence` `0.711`, `sse` `0.740`, `retry_policy` `0.564`; `observability` off-corpus returned `0` instead of `4`).
2. **Bounded query reformulation & cleaner web retrieval (`src/verilens/retrieval/web.py`):**
   - Added specificity-ranked `shorten_query()` (prioritizes specific technical identifiers like `tomllib`, `mebibyte`, `MiB` over broad words like `Python`/`file`).
   - Added bounded 2-step retry when initial query yields 0 filtered hits, traced via Langfuse event `web_query_reformulated` (never fabricates results).
   - Tightened `_filter_items()`: when `len(tokens) >= 2`, requires `≥1` title hit OR `≥2` total token hits (rejects off-topic OpenAlex abstracts matching only `"python"`).
   - Filtered Wikipedia `(disambiguation)` pages and `"may refer to:"` stubs.
3. **Distinct-origin evidence selection & single-passage `claim_assessor_v5` (`src/verilens/agents/fact_checker.py`):**
   - Added `select_diverse_origin_passages()` prioritizing 1 strongest passage per distinct registered origin while preserving `required_ids`.
   - Replaced multi-passage array JSON generation with compact single-passage assessment (`claim_assessor_v5`, `max_completion_tokens=300`, `temperature=0.0`, `json_mode=True`) plus zero-token keyword pre-skip for unrelated passages.
   - Added deterministic `MIN_STANCE_RELEVANCE = 0.45` guard: `supports`/`contradicts` judgments with `relevance < 0.45` are downgraded to `neutral` so irrelevant sources cannot trigger fake `disputed` verdicts.
   - Updated fixture gateway in `src/verilens/cli.py` to match the single-passage JSON schema.
4. **Honest metric definitions (`src/verilens/live_eval.py`):**
   - `citation_accuracy_rate` now returns `None` when 0 citations/evidence references were generated (with explicit `citation_accuracy_denominator`).
   - Added `citation_coverage_rate`, `retrieval_relevance_rate` (separate from `retrieval_hit_rate`, using plural stemming and excerpt text), `independence_compliance_rate` (`independence_violations`), `retry_rate`, and recorded `retrieval_config`.
   - Raised local eval `max_requests` from `15` to `24` (bounded, `$0.00` local inference).
5. **Regression tests (`tests/test_milestone_e2b.py`):**
   - Covers `passes_doc_relevance()`, specificity-ranked `shorten_query()`, off-topic 1-keyword OpenAlex rejection, bounded reformulation + Langfuse event, no fabrication on zero results, `select_diverse_origin_passages()`, `citation_accuracy_rate=None` on zero citations, `count_relevant_sources()`, and `relevance < 0.45` stance downgrade.

## 2. Automated Verification

| Check | Command | Result |
| --- | --- | --- |
| Ruff format | `.venv\Scripts\python.exe -m ruff format --no-cache src tests scripts` | Clean (`39 files left unchanged`) |
| Ruff lint | `.venv\Scripts\python.exe -m ruff check --no-cache src tests scripts` | `All checks passed!` |
| Type check | `.venv\Scripts\ty.exe check --error-on-warning src tests scripts` | `All checks passed!` |
| Regression suite | `.venv\Scripts\python.exe scripts/run_tests.py -q -W error` | **`129 passed, 13 subtests passed in 10.80s`** |

## 3. Before-and-After Live Results (`development` 4-case progression, `verilens-fast`)

| Metric | `v3` (3B, E.2) | `v3` (8B, E.2) | `v4` (3B, E.2b Stage A) | `v5` (3B, E.2b Stage A) |
| --- | ---: | ---: | ---: | ---: |
| Task success rate | `2/4` (`50.0%`) | `1/4` (`25.0%`) | `0/4` (`0.0%`) | `1/4` (`25.0%`) |
| Supported TP / FP / FN | `1 / 0 / 2` | `0 / 0 / 3` | `0 / 0 / 3` | `0 / 0 / 3` |
| Retrieval relevance rate | N/A | N/A | `3/4` (`75.0%`) | **`4/4` (`100.0%`)** |
| Citation accuracy (denom.) | `100%` (4) | `100%` (4) | `100%` (4) | **`100%` (4)** |
| Citation coverage | N/A | N/A | `9/10` (`90.0%`) | `5/6` (`83.3%`) |
| Independence compliance | N/A | N/A | `N/A` (0 supp.) | **`100.0%` (`0` viol.)** |
| Unsupported claim leaks | `0.0%` | `0.0%` | `0.0%` | **`0.0%`** |
| Correct abstention | `1/1` (`100%`) | `1/1` (`100%`) | `0/1` (`0.0%`) | **`1/1` (`100%`)** |
| Fallback rate | `50.0%` (`2/4`) | `75.0%` (`3/4`) | `75.0%` (`3/4`) | **`25.0%` (`1/4`)** |
| Mean / p50 / p95 latency | `37.2 / 26.0 / 56.7s` | `177.6 / 167.9 / 234.1s` | `22.0 / 18.5 / 28.1s` | **`22.3 / 15.8 / 32.0s`** |
| Warm mean latency | `30.7s` | `180.8s` | `23.8s` | **`19.0s`** |
| Total tokens | `25,625` | `24,481` | `16,032` | **`14,321` (`-44%`)** |
| Langfuse eval trace | `09b8204f-...` | `654dd7ac-...` | `67f5647c-...` | `348923d6-...` |

> **Artifact files preserved:** `latest_live_eval.json` (`v3` 3B), `live_eval_primary_v3.json` (`v3` 8B), `live_eval_fast_v4_dev4.json` (`v4` 3B), `live_eval_fast_v5_dev4.json` (`v5` 3B).

## 4. Full Split 32-Case Live Evaluation (Reported Separately — Different Assessor Token Limits)

> [!WARNING]
> **Not a single frozen release benchmark:** Stage B (`development`, `n=16`) ran with **`claim_assessor_v5` `max_completion_tokens=200`**, whereas Stage E (`held_out`, `n=16`) ran after raising **`max_completion_tokens` to `300`** to stop mid-JSON clipping observed on `sse-002`. Do **not** combine these two runs or present them as one frozen release benchmark. The overall live accuracy milestone remains **below target (`TESTED`, NOT `VERIFIED`)**.

Shared baseline settings: `verilens-fast` (`ollama/llama3.2:3b`), `verilens-embed` (`768`-dim), `planner_v2`, `claim_extractor_v2`, `claim_assessor_v5`, `judge_v1`, `DOC_MIN_SIMILARITY=0.55`, `DOC_HIGH_SIMILARITY_BYPASS=0.65`, `max_iterations=1`, `max_claims=3`.

- Development live task success: **`6/16` (`37.5%`)** (`max_completion_tokens=200`)
- Held-out live task success: **`7/16` (`43.75%`)** (`max_completion_tokens=300`)
- Four-case `v3` task success: **`2/4` (`50.0%`)**
- Four-case `v5` task success: **`1/4` (`25.0%`)**
- Deterministic frozen-evidence evaluation: **`32/32` (`100%`)**
- Retrieval efficiency and latency improved, while overall live accuracy remains below target.

| Metric | Stage B: `development` (`n=16`, tuned) | Stage E: `held_out` (`n=16`, **untouched**) |
| --- | ---: | ---: |
| Completed runs | **`16/16` (`100.0%`)** | **`16/16` (`100.0%`)** |
| Task success rate | `6/16` (`37.5%`) | **`7/16` (`43.75%`)** |
| Verdict agreement rate | `6/16` (`37.5%`) | **`7/16` (`43.75%`)** |
| Supported TP / FP / FN | `1 / 1 / 5` | **`2 / 0 / 5`** |
| Supported precision | `50.0%` (`1/2`) | **`100.0%` (`2/2`, *n=2 caveat*)** |
| Supported recall | `16.7%` (`1/6`) | `28.6%` (`2/7`) |
| Citation accuracy (denom.) | **`100.0%` (`16/16`)** | **`100.0%` (`14/14`)** |
| Citation coverage | **`97.4%` (`38/39` claims)** | **`100.0%` (`38/38` claims)** |
| Unsupported claim leak rate | `6.25%` (`1/16` — see note) | **`0.0%` (`0/16`)** |
| Retrieval hit rate | **`100.0%` (`16/16`)** | `87.5%` (`14/16` — 35 rate-limits) |
| Retrieval relevance rate | **`100.0%` (`16/16`)** | `81.25%` (`13/16`) |
| Independence compliance | **`100.0%` (`0` viol.)** | **`100.0%` (`0` viol.)** |
| Correct abstention rate | `71.4%` (`5/7`) | **`83.3%` (`5/6`)** |
| False abstention rate | `66.7%` (`4/6`) | `42.9%` (`3/7`) |
| LLM Judge pass rate (`judge_v1`) | `18.8%` (`3/16`) | `31.3%` (`5/16`) |
| Fallback rate | `68.8%` (`11/16`) | **`43.8%` (`7/16`)** |
| Retry rate (`iterations > 1`) | `0.0%` | `0.0%` |
| Mean / p50 / p95 latency (`n=16`) | `23.5s / 24.7s / 34.4s` | **`21.2s / 22.5s / 29.1s`** |
| Cold first case / warm mean | `29.9s / 23.1s` | `28.5s / 20.7s` |
| Total / mean tokens | `87,879 / 5,492.4` | **`71,921 / 4,495.1`** |
| External API cash spend | **`\$0.00`** | **`\$0.00`** |
| Model inference cost | `Unavailable — local inference` | `Unavailable — local inference` |
| Artifact | [live_eval_fast_v5_dev16.json](../../evals/results/live_eval_fast_v5_dev16.json) | [live_eval_fast_v5_heldout16.json](../../evals/results/live_eval_fast_v5_heldout16.json) |
| Langfuse eval trace | `caa1de1d-b740-4515-95ff-32d714912baa` | `412f5715-949c-4e46-ac03-fc6ecaa8308b` |

> **Target gap disclosure:** Neither split reaches the fellowship target of `≥90%` live E2E task success (`37.5%` dev, `43.75%` held-out). By contrast, deterministic frozen-evidence verification scores **`32/32` (`100%`)**, and live citation integrity, independence compliance, and crash recovery are **`100%`**.

## 5. Failed-Case Root-Cause Analysis (Observed in Langfuse)

1. **`sse-002` `"unsupported leak"` (`dev16`):** Trace `92b78f9a-e905-4efb-bbdc-7453a69f9fb3` shows VeriLens corroborated two **true, cited** SSE facts with ≥2 independent origins (`server_sent_events.md` + Wikipedia) and `judge_v1` scored `PASS`. Our report-level metric flagged `LEAK!` because the open-ended run did not test the exact negated premise (`"SSE is full-duplex"`). No fabricated claim was promoted to `supported`.
2. **Free public web search limits (`held_out`):** During Stage E, Wikipedia/OpenAlex emitted **35 transient `public_web_source_failed` errors** (rate-limiting). `ho-009` and `ho-012` retrieved `0` sources and cleanly returned safe empty/unverified reports without crashing (`0%` crash rate!).
3. **OpenAlex topical noise & local 3B recall:** Free OpenAlex abstracts occasionally surface tangential papers (`"Vulkan vs. ROCm"`), and `llama3.2:3b` (3B) defaults conservatively to `neutral`/`unverified` when phrasing differs across sources.
4. **Single-round limit (`max_iterations=1`):** Bounded re-search (`retry_rate: 0.0%`) was disabled for laptop speed; enabling `max_iterations=2` with Tavily/Firecrawl + a stronger gateway model is the primary path to closing the live recall gap.
5. **Mid-JSON clipping on `dev16` (`200` tokens):** Observed in `sse-002`; raising `max_completion_tokens` from `200` to `300` before Stage E coincided with `fallback_rate` dropping from `68.8%` (`dev16`) to `43.8%` (`heldout16`).

## 6. Personal Verification Commands (PowerShell)

```powershell
cd C:\verilens
# 1. Inspect both split summary files (no secrets inside)
Get-Content evals\results\live_eval_fast_v5_dev16.json | Select-Object -First 45
Get-Content evals\results\live_eval_fast_v5_heldout16.json | Select-Object -First 45
# 2. Re-run static checks and full regression suite
.venv\Scripts\python.exe -m ruff check --no-cache src tests scripts
.venv\Scripts\ty.exe check --error-on-warning src tests scripts
.venv\Scripts\python.exe scripts/run_tests.py -q -W error
```

Open real Langfuse eval traces:
- `development` (`n=16`): `http://localhost:3000/trace/caa1de1d-b740-4515-95ff-32d714912baa`
- `held_out` (`n=16`): `http://localhost:3000/trace/412f5715-949c-4e46-ac03-fc6ecaa8308b`
- `sse-002` leak audit: `http://localhost:3000/trace/92b78f9a-e905-4efb-bbdc-7453a69f9fb3`
