# Milestones E–H — Final Release, Live Evaluation, Reliability & Transparency Report

Status: **INCREMENTAL CHECKPOINT (IMPLEMENTATION COMPLETE; FULL ACCEPTANCE PENDING)**
- **Milestone E:** Implemented; initial 4-case live evaluation verified (`v2`: `1/4` → `v3`: `2/4`), **full 30+ case live evaluation PENDING**. Note: `100%` supported precision on `1 TP / 0 FP` is **not** statistically representative of universal live accuracy.
- **Milestone F:** Automated reliability & security checks **PASSED** (specific verified coverage listed below).
- **Milestone G:** Cost transparency implemented; full multi-sample benchmarking & human impact study **PENDING**.
- **Milestone H:** UI improvements implemented; independent usability testing **PENDING**.

Cost expenditure: **\$0.00 external API cash spend** (100% local Ollama + LiteLLM + self-hosted Langfuse v2 + Postgres/pgvector + Redis).

---

## Milestone E — Live Research Quality & Evaluation Audit

### 1. Classification of Evaluations (Never Conflated)
| Layer | Tool / File | What It Establishes | What It Does NOT Establish |
| --- | --- | --- | --- |
| Unit & integration tests | `tests/` (`117 passed, 13 subtests`) | Code contracts, SSRF, redaction, retries, fallback, API/SSE, storage | Live LLM reasoning quality |
| Deterministic frozen-evidence eval | `src/verilens/eval_runner.py` (`32` cases: `16` dev + `16` held-out) | Verdict rules, domain/DOI/shingle independence, verbatim checks, injection flags, repeatability (`29/32` initial → `32/32` after fixing 3 excerpt trailing periods; trace `c82e1e84-f99d-47a7-bf95-855b85824e7b`) | Live LLM extraction/assessment variance |
| **Live end-to-end eval** | `src/verilens/live_eval.py` + `src/verilens/agents/judge.py` | Full LangGraph pipeline (`LiteLLM + Ollama + Wikipedia/OpenAlex + pgvector + LLM judge + Langfuse`) with resumable JSONL checkpoints | Frontier-model ceiling or external human review |
| Human label & user study | [evals/human_review_template.md](../../evals/human_review_template.md), [evals/user_study_template.md](../../evals/user_study_template.md) | **PENDING** real human participants | Not claimed complete |

### 2. Root-Cause Diagnosis & Real Accuracy Upgrades
- Added `json_mode=True` (`response_format: {"type": "json_object"}`) and `temperature=0.0` to `GatewayRequest` ([gateway.py](../../src/verilens/gateway.py)), used by `planner_v2`, `claim_extractor_v2`, `claim_assessor_v3`, and `judge_v1`.
- Normalized Unicode smart quotes/dashes in `validate_excerpt_against_passage()` while preserving strict substring verification (fabricated quotes still rejected 100%).
- Ranked web hits by title/body keyword overlap descending (Wikipedia prioritized on ties).
- Read-back of Langfuse trace `3a988450-cccb-4a06-96ec-1a7fd2978d2a` showed `claim_extractor_v2` extracted clean atomic claims with real `passage_ids`, **but `claim_assessor_v2` stopped after assessing only 1 passage** (missing the second independent source!).
- **`claim_assessor_v3`** explicitly requires assessing every `[psg_...]` passage and preserves `claim.source_passage_ids` in candidate context.

### 3. Measured Live E2E Results (4-Case Development Smoke, `verilens-fast` 3B)
| Metric | Before (`claim_assessor_v2`) | After (`claim_assessor_v3`) | Delta |
| --- | ---: | ---: | --- |
| Task success rate | `1/4` (`25.0%`) | **`2/4` (`50.0%`)** | **+25.0 pts** |
| Supported precision | `N/A` (`0 TP`) | **`100.0%` (`1 TP / 0 FP`)** | Zero false supports |
| Supported recall | `0.0%` (`0/3`) | **`33.3%` (`1/3`)** | **+33.3 pts** |
| False abstention rate | `100.0%` | **`33.3%`** | **−66.7 pts** |
| Correct abstention rate | `100.0%` | **`100.0%`** | Preserved |
| Citation accuracy | `100.0%` | **`100.0%`** | Preserved |
| Unsupported claim leaks | `0.0%` | **`0.0%`** | Preserved |
| Retrieval hit rate | `100.0%` | **`100.0%`** | Preserved |
| LLM Judge pass rate (`judge_v1`, non-human) | `0/4` (`0.0%`) | **`1/4` (`25.0%`)** | **+25.0 pts** |
| Mean latency / warm mean | `20.6s` / `18.3s` | `37.2s` / `30.7s` | Higher due to assessing all passages |
| Mean tokens per run | `5,536` | `6,406` | Still ~4× below old 25k baseline |
| Langfuse Trace | `608c7052-823f-41cd-b2eb-72700c612022` | `09b8204f-af67-4e58-aed1-3d9756ec1ad8` | Both persisted |

*Honesty note:* Full 32-case live E2E target (`>= 90%`) is **NOT yet achieved** on the local 3B model (`verilens-fast`); resumable CLI is ready for the full 32-case run (`python -m verilens.live_eval --split all --model verilens-primary`) or with a stronger gateway model when credits exist.

---

## Milestone F — Reliability, Security & Reproducibility

- Dedicated suite in [tests/test_milestone_f.py](../../tests/test_milestone_f.py) + [tests/test_security_and_evals.py](../../tests/test_security_and_evals.py):
  - Langfuse export outage never crashes a research run.
  - Malformed JSON across planner, claim extractor, fact-checker, and judge degrades safely.
  - Concurrent parallel calls respect shared `RunBudget` without oversubscription.
  - Direct & indirect prompt-injection detection + HTML `<script>` stripping.
  - Synthetic PII (`email`, `phone`, `SSN`) & secret redaction before trace export.
  - SSRF blocking (`127.0.0.1`, `::1`, `169.254.169.254`, RFC1918, `file://`, URL creds).
  - Oversized uploads (`> 2 MB` → `413`), short/empty questions (`422`), snapshot traversal (`400`/`404`).
- Live failure recovery verified distinctly:
  - Gateway-level fallback (`verilens-broken-demo` → `ollama/llama3.2:3b`, trace `1d492029-08e8-47ef-8f6a-dd6e765063a7`).
  - App-level fallback (`verilens-broken-nofallback` ×2 → `verilens-fast`, trace `513d580b-e1ff-4720-97ef-d4276a638afb`).

---

## Milestone G — Performance, Cost Transparency & User Study

- **Latency summary (real measured, `verilens-fast` CPU):**
  - Cold first load: `27.8–95.4s` (model load into RAM); warm single gateway call: `0.12–0.49s`.
  - Earlier 2-round E2E (`8` claims): `76.8–128s`, `~24,400–25,077` tokens.
  - Tuned 1-round E2E (`3` claims, `json_mode=True`, `n=4`): mean `37.2s`, warm mean `30.7s`, `6,406` tokens/run (~**3× faster & 4× fewer tokens**).
- **Cost transparency (explicitly separated in UI & JSON):**
  - External API cash spend: **`$0.00`**
  - Model inference cost: **`Unavailable — local inference`** (`null`, never fabricated as `$0.00`)
  - Total tokens: exact observed counts from gateway responses.
- **Manual-vs-VeriLens study:** Prepared [evals/user_study_template.md](../../evals/user_study_template.md) with 5 matched tasks — **PENDING real participant timings**.

---

## Milestone H — UI/UX & Transparency Improvements

- Updated [runs/[id]/page.tsx](../../frontend/src/app/runs/%5Bid%5D/page.tsx) to display **External API spend (`$0.00`)**, **Model inference cost (`Unavailable — local inference`)**, and **Total tokens** separately.
- Updated [evaluations/page.tsx](../../frontend/src/app/evaluations/page.tsx) and `GET /api/evaluations` ([api.py](../../src/verilens/api.py)) to display **Live end-to-end evaluation** and **Deterministic frozen-evidence evaluation** in **separate cards** so fixture success is never confused with live model accuracy.
- Verified `npm run typecheck` and `npm run build` clean (`Next.js 15.5.31`, `103 kB` shared JS).

---

## Reproducible Verification Commands

```powershell
cd C:\verilens
.venv\Scripts\python.exe -m ruff format --check --no-cache src tests scripts
.venv\Scripts\python.exe -m ruff check --no-cache src tests scripts
.venv\Scripts\ty.exe check --error-on-warning src tests scripts
.venv\Scripts\python.exe scripts/run_tests.py -q -W error
.venv\Scripts\python.exe -m verilens.eval_runner --mode frozen --split all --gate 0.90
# Full resumable live E2E run (optional, ~15–20 min on local CPU):
.venv\Scripts\python.exe -m verilens.live_eval --split development --model verilens-fast
```
