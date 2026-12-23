# VeriLens — Presentation Readiness Report

**Prepared:** 2026-12-23 (~17:00 IST) · **Presentation:** 2026-12-23 at 18:30 IST · **Engineering freeze:** 17:30 IST  
**Committed baseline:** `ab23df5` (`Checkpoint B`, **CI Run #13 `completed / success`**: <https://github.com/AnanyaPatel3551/VeriLens/actions/runs/51317301230>)  
**Uncommitted awaiting manual review:** Checkpoint C (`fact_checker.py`, `snapshots.py`, `web.py`, `tests/test_checkpoint_c.py`), `frontend/src/app/evaluations/page.tsx`, and `docs/demo/`  
**External API cash spend:** **`$0.00`** (*Model inference cost: `Unavailable` — local Ollama inference*)

---

## 1. Service Health Check (All 9 Services)

| # | Service | Endpoint / Check | Observed Evidence | Status |
| --- | --- | --- | --- | --- |
| 1 | Docker Desktop | `docker ps` | 4 VeriLens containers `Up (healthy)` | **PASS** |
| 2 | PostgreSQL 16 | `verilens-postgres` (`127.0.0.1:5433`) | `SELECT 1` healthy in `/api/health` | **PASS** |
| 3 | pgvector | `pg_extension` query | `vector 1.0.0` installed | **PASS** |
| 4 | Redis | `verilens-redis` (`127.0.0.1:6380`) | `redis-cli ping` → `PONG` | **PASS** |
| 5 | Ollama (host) | `http://127.0.0.1:11434/api/tags` | `llama3.2:3b`, `llama3:latest`, `nomic-embed-text:latest` | **PASS** |
| 6 | LiteLLM Proxy | `http://127.0.0.1:4000/health/liveliness` | HTTP `200` `"I'm alive!"` | **PASS** |
| 7 | Langfuse v2 | `http://localhost:3000/api/public/health` | HTTP `200` `{"status":"OK","version":"2.95.11"}` | **PASS** |
| 8 | FastAPI backend | `http://127.0.0.1:8000/api/health` | HTTP `200`, all 3 sub-services `healthy` | **PASS** |
| 9 | Next.js frontend | `http://localhost:3001` | `/`, `/evaluations`, `/library`, `/runs` all HTTP `200` | **PASS** |

*Note:* Interactive automated browser inspection was **BLOCKED** (`Chrome DevToolsActivePort` missing — remote debugging disabled). Manual visual check in your browser is recommended before 18:30 IST.

---

## 2. Automated Verification & CI

- **GitHub Actions CI:** **13/13 passing runs** (latest: `ab23df5` Checkpoint B, Run #13 `success`).
- **Python checks (local uncommitted Checkpoint C included):**
  - `pip check`: PASS
  - `ruff format` / `ruff check`: PASS
  - `ty check --error-on-warning`: PASS
  - `pytest` (`scripts/run_tests.py -q -W error`): **`170 passed, 17 subtests passed`**
  - Frozen deterministic eval (`--mode frozen --split all`): **`32/32` (`100%`)**
- **Frontend checks (`npm run typecheck` + `npm run build`):** PASS (7/7 static pages compiled).

---

## 3. Evaluation Suite Status (Strict Separation)

| Suite | Purpose | Result | Status |
| --- | --- | --- | --- |
| Unit & integration tests | Code, integrity, SSRF, origin clustering, unit guards | **`170 passed, 17 subtests passed`** | **VERIFIED** |
| Frozen deterministic (`n=32`) | Verdict rules, citations, repeatability | **`32/32` (`100%`)**, `0%` leaks | **VERIFIED** |
| Step 3 clean-passage diagnostic (`n=7`) | Isolates `llama3.2:3b` reasoning given clean evidence | **`6/7` (`85.7%`, `fb=0`)** *(provisional test-only)* | **DIAGNOSTIC** |
| Live E2E dev (`dev_live_v2`, `n=16`, `eval_v2.2`) | Honest live pipeline benchmark on 3B local model | B: **`3/16` (`18.75%`)** · C: **`2/16` (`12.5%`)** | **BELOW 90% TARGET** |
| Final unseen `live_v2` (`n=32`) | Teammate-reviewed final benchmark | `DRAFT_PENDING_TEAMMATE_REVIEW` — **never tuned on** | **PENDING** |

### Exact `41.7%` (11/16) Macro / `46.4%` Micro Semantic Entailment Reconciliation
- **Checkpoint B (`step4b`):**
  - **Macro average** (mean of per-case entailment rates): `sum = 4.5833 / 11 = 0.4167` (**`41.67%`**).
  - **Micro average** (excerpt-weighted): **`13 / 28 = 46.43%`**.
  - **Unjudged (`5/16` cases with 0 audited excerpts):** `d2-num-02`, `d2-doc-01`, `d2-step-01`, `d2-step-02`, `d2-hybrid-01`.
- **Checkpoint C (`ckpt_c`):**
  - **Macro average:** `5.7500 / 13 = 0.4423` (**`44.23%`**).
  - **Micro average:** **`19 / 39 = 48.72%`**.
  - **Unjudged (`3/16`):** `d2-num-01`, `d2-doc-01`, `d2-step-02`.

---

## 4. Checkpoint B vs Checkpoint C Comparison (`eval_v2.2`, frozen, `n=16`, `$0.00`)

| Metric | Checkpoint B (`step4b`) | Checkpoint C (`ckpt_c`) | Delta |
| --- | --- | --- | --- |
| Task success (raw frozen `eval_v2.2`) | **`3/16` (`18.75%`)** | `2/16` (`12.5%`) | -1 case |
| Proposition recall | **`12/17` (`70.6%`)** | `8/17` (`47.1%`) | -23.5 pp |
| Question directly answered | **`11/16` (`68.8%`)** | `7/16` (`43.8%`) | -25.0 pp |
| Supported TP / FP / FN | `2 / 0 / 11` (`15.4%`) | `2 / 0 / 11` (`15.4%`) | 0 |
| False abstention rate | `6/13` (`46.2%`) | **`3/13` (`23.1%`)** | -23.1 pp |
| Correct abstention rate | **`1/2` (`50.0%`)** | `0/2` (`0.0%`) | -50.0 pp |
| True unsupported leaks | **`0.0%`** | **`0.0%`** | 0 |
| Structural citation validity | **`100%` (`16/16`)** | **`100%` (`16/16`)** | 0 |
| Semantic entailment (macro / micro) | `41.67%` (`11/16`) / `46.43%` (`13/28`) | **`44.23%` (`13/16`) / `48.72%` (`19/39`)** | **+2.56 / +2.29 pp** |
| Fallback rate | `37.5%` (`6/16`) | **`12.5%` (`2/16`)** | **-25.0 pp** |
| Mean / P50 / P95 latency | `51.2s / 50.2s / 81.5s` | **`41.8s / 43.0s / 49.1s`** | **-9.4s / -32.4s p95** |
| Total tokens | `108,735` | **`83,873`** | **-22.9%** |
| Langfuse trace ID | `f4b04cd0-792d-48cc-9a6a-84584f2c9f92` | `074cc728-73a7-4cd8-a9a6-d620756a3628` | — |

### Audited Root Cause of Apparent Regressions
- **Improved:** `d2-doc-02` (`HTTP 204 No Content`) moved `False → True`, entailment `0.0 → 1.0`, latency `49.7s → 38.7s`.
- **Apparent regression 1 — `d2-fact-01`:** Checkpoint C **did** produce `"One byte contains 8 bits."` → **`supported` (2 origins)**. Frozen `eval_v2.2`'s lexical matcher scored `0.0` against `"One modern standard byte (octet) consists of 8 bits."`.
- **Apparent regression 2 — `d2-conf-02`:** Checkpoint C **did** produce `"Server-Sent Events are unidirectional (server to client), unlike full-duplex WebSockets."` → **`supported` (2 origins)**. Frozen `eval_v2.2` broke a `0.4286` tie onto the sibling `unverified` claim, and the 3B `judge_v2` contradicted itself in its own rationale.
- **Recommendation:** Report the **raw frozen `eval_v2.2` numbers honestly** (`3/16` for committed Checkpoint B, `2/16` for uncommitted Checkpoint C). Because Checkpoint C dramatically cut fallbacks (`37.5% → 12.5%`) and p95 latency (`81.5s → 49.1s`) while keeping the demo reliable, retain Checkpoint B (`ab23df5`) as the official committed baseline unless you explicitly approve committing Checkpoint C after reviewing the diff.

---

## 5. Verified Live Demo & Failure-Recovery Artifacts

| Demo | Run ID / Trace URL | Result |
| --- | --- | --- |
| Q1: *"How many bits are in one byte?"* | Report: `http://localhost:3001/runs/849e0f6e-2e88-480b-b106-78f867168af6`<br>Trace: `http://localhost:3000/trace/849e0f6e-2e88-480b-b106-78f867168af6` | `3 supported, 0 disputed, 1 unverified` · `61.3s` · `9,186` tok · citations `PASS` *(2 origins + Stanford CS101)* |
| Q2: *"Are Server-Sent Events full-duplex like WebSockets?"* | Report: `http://localhost:3001/runs/b5591ff5-5fa9-467d-be68-e98f50828158`<br>Trace: `http://localhost:3000/trace/b5591ff5-5fa9-467d-be68-e98f50828158` | `1 supported, 1 disputed, 2 unverified` · `59.1s` · `8,995` tok · citations `PASS` *(WHATWG spec + MDN + local doc)* |
| Q3: *"Exactly how many downloads will Python have worldwide in 2035?"* | Report: `http://localhost:3001/runs/315da574-c247-4c77-96ff-9ccc4c7e895a`<br>Trace: `http://localhost:3000/trace/315da574-c247-4c77-96ff-9ccc4c7e895a` | `0 supported, 0 disputed, 4 unverified` · `35.2s` · `2,621` tok · citations `PASS` *(refuses fabricated forecast)* |
| Controlled failure recovery | Trace: `http://localhost:3000/trace/ee7bf753-07fb-46d7-8785-06e223b08d33` | `verilens-broken-nofallback` (×2) → `verilens-fast` · `0.477s` · `35` tok · `trace_export_ok: true` |

*(Honest note to share during Q&A: in Q1, claim #3 shows 3B unit drift — paraphrases `"8 bits"` next to verbatim quote `"8 bytes"` — and in Q2, a reconnection sentence from WHATWG was flagged `contradicts`. Both illustrate why VeriLens surfaces exact quotes right beside every verdict rather than hiding uncertainty.)*

---

## 6. Known Limitations & Pending Human Work

- **Live E2E task success (`3/16` B / `2/16` C)** is well below the `90%` fellowship target due to local `llama3.2:3b` reasoning limits, free public API coverage/rate limits, and lexical evaluator sensitivity.
- **Automated browser visual check:** `BLOCKED` (Chrome remote debugging off). Perform a quick manual click-through before 18:30 IST.
- **Independent human review:** `live_v2` (`32` cases), human usability testing, and timed human-vs-VeriLens impact study remain **PENDING**.
- **STAIR-inspired hybrid retrieval & Celery worker queue:** intentionally deferred post-baseline (`Retriever` contract already in place).
