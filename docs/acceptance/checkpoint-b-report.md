# Checkpoint B — `eval_v2.2`, Step 3 Paired Diagnostic & Step 4 Retrieval/Judge Upgrades

Status: **AWAITING USER REVIEW & APPROVAL BEFORE COMMIT/PUSH**
Prior commits verified on GitHub Actions:
- **`348c439`** — Checkpoint A `dev_live_v2` suite & fingerprinted `live_eval_v2` runner
- **`e351be9`** — Connected origin clustering, strict citation binding & `_bound_bundle()` source/passage caps
- **`f13c5bb`** — Versioned `eval_v2.1` scorer (**CI Run #12 `success`**: https://github.com/AnanyaPatel3551/VeriLens/actions/runs/51303325546)

External API cash spend: **`\$0.00`**. Final 32-case draft dataset (`evals/datasets/live_v2/candidates_draft.json`): **untouched & isolated.**

---

## 1. Step 2 — Versioned `eval_v2.2` Scorer (Preserves `eval_v2.0` & `eval_v2.1`)

- **[eval_v2_2.py](../../src/verilens/eval_v2_2.py)** & **[test_eval_v2_2.py](../../tests/test_eval_v2_2.py):**
  - Normalizes word numbers (`"eight"`↔`"8"`), commas (`"1,000"`↔`"1000"`), decimals (`"100.0"`↔`"100"`), exact compatible units (`100 °C == 212 °F`, `5% == 5 percent`, `-273.15 °C`), versions (`3.11 ≠ 3.12`), dates, ranges, and comparisons — **strictly keeping `MiB ≠ MB`**.
  - **Exact maximum-weight bipartite matching** (never inspects expected verdict labels; beats greedy on regression test!).
  - **4-way relation:** `equivalent` | `contradictory` | `irrelevant` | `insufficient` (credits an antonym counter-fact like `unidirectional` vs `full-duplex` **only** when backed by ≥2 independent origins).
- **Re-scored archived Checkpoint A baseline:** `eval_v2.0` matched `11/17` → `eval_v2.2`: `7/17` `equivalent`, `1/17` `contradictory` (`d2-conf-02`), `9/17` missed (`d2-fact-01` `"8"`↔`"eight"` fixed; `d2-step-01-p1` missing `1-RTT` and `d2-num-02` missing `> 200 °F` rightly caught).

---

## 2. Step 3 — Paired Bottleneck Diagnostic (Experiments A, B, C)

Provisional test-only diagnostic (zero expected labels/stance hints passed to agents; kept separate from live scores — [step3_paired_diagnostic.json](../../evals/results/step3_paired_diagnostic.json)):

| ID | Type | Exp | Exp A (Live Baseline) | Exp B (E2E + Clean Short Passages) | Exp C (Assess Only + Clean) | Bottleneck Proven |
| --- | --- | --- | --- | --- | --- | --- |
| `d2-fact-01` | `missing_evidence` | `supported` | `unverified` (`orig=1`) | **`S3/D0/U0`** | **`supported` (`orig=2, fb=0`)** | **Retrieval** |
| `d2-fact-02` | `wrong_stance` | `supported` | `disputed` (`orig=0`) | **`S2/D1/U0`** | **`supported` (`orig=2, fb=0`)** | **Retrieval** |
| `d2-num-01` | `wrong_entity_unit` | `supported` | `unverified` (`GiB`) | `S0/D3/U0` | `disputed` (`orig=1, fb=0`) | **Distractor unit guard** |
| `d2-conf-02` | `false_premise` | `disputed` | `unverified` (`orig=1`) | **`S1/D2/U0`** | **`disputed` (`orig=0, fb=0`)** | **Proposition + retrieval** |
| `d2-insuff-02` | `insufficient_evidence` | `unverified` | trivia | `S2/D0/U1` | **`unverified` (`orig=0, fb=0`)** | **Proposition** |
| `d2-step-01` | `multi_step` | `supported` | `unverified` (`orig=0`) | **`S3/D0/U0`** | **`supported` (`orig=2, fb=0`)** | **Retrieval** |
| `d2-hybrid-02` | `control_pass` | `supported` | **`supported`** | **`S3/D0/U0`** | **`supported` (`orig=2, fb=0`)** | **Control PASS** |

**Key takeaway:** On clean short passages + exact propositions, `verilens-fast` (`llama3.2:3b`) succeeded on **`6/7` (`85.7%`) with `fb=0`**. The gap is **substantive authoritative retrieval + noisy multi-sentence chunks + unit distractors**, not just model size.

---

## 3. Step 4 & 5 Changes Implemented (Zero Cost, Zero Hard-Coded Answers)

1. **Live-probed authoritative public retrieval ([web.py](../../src/verilens/retrieval/web.py)):**
   - Added **MDN Web Docs Search API** (`200`), **IETF Datatracker RFC Search API** (`200`), and **Wikipedia External Primary References** (`extlinks`, `200` — e.g. `web.stanford.edu`, `sqlite.org`, `iana.org`, `html.spec.whatwg.org`), fetched safely via SSRF guard, no redirects, no credentials, size/timeout caps.
   - Added `_is_substantive_content()` (rejects title-only OpenAlex/Crossref metadata stubs).
   - Added **per-origin diversity cap** (at most 1 URL per registered origin in pass 1) and **MDN relevance gate** (caught MDN eating 3–4 slots on 12/16 cases in Step 4!).
2. **Full-document query-aware chunk ranking ([snapshots.py](../../src/verilens/retrieval/snapshots.py)):**
   - Scans up to 40 chunks across the *whole* document instead of truncating after `chunk_0..chunk_3`, preserving short tech terms like `C`.
3. **Stricter corpus relevance ([documents.py](../../src/verilens/retrieval/documents.py)):**
   - Raised `DOC_HIGH_SIMILARITY_BYPASS` `0.65 → 0.72` + generic-word guard (blocks `tomllib` corpus note leaking onto `pathlib`).
4. **Proposition-first extraction & entity/unit guard ([fact_checker.py](../../src/verilens/agents/fact_checker.py)):**
   - Bumped `claim_extractor_v4` (preserves yes/no polarity, negation, units, versions).
   - Added deterministic `has_entity_unit_conflict()` (blocks `GiB` distractors from contradicting `TiB`, `3.11` from `3.12`).
   - Reserved room for a 2nd independent origin in `select_diverse_origin_passages()`.
5. **Blinded excerpt-level semantic citation judge ([judge_v2.py](../../src/verilens/agents/judge_v2.py)) & runner wiring ([live_eval_v2.py](../../src/verilens/live_eval_v2.py)):**
   - Sends actual cited excerpts + context + claim + qualifiers as `<untrusted_data>` through LiteLLM, computing genuine **`excerpt_entailment_rate`** while preserving `judge_grounding_proxy`.
6. **Tests:** [test_eval_v2_2.py](../../tests/test_eval_v2_2.py), [test_step4_upgrades.py](../../tests/test_step4_upgrades.py).

---

## 4. Before-and-After Live Results (`dev_live_v2`, `n=16`, `verilens-fast`, `\$0.00`)

| Metric | Baseline (`eval_v2.0`) | Step 4 (`eval_v2.2` + `judge_v2`) | Step 4b (`eval_v2.2` + origin cap + MDN gate) |
| --- | ---: | ---: | ---: |
| **Task success** | `2/16` (`12.5%`) | **`3/16` (`18.75%`)** | **`3/16` (`18.75%`)** |
| **Supported TP / FP / FN** | `1 / 0 / 12` | **`2 / 0 / 11`** | **`2 / 0 / 11`** |
| **Supported recall** | `7.7%` | **`15.4%` (`2×`)** | **`15.4%` (`2×`)** |
| **Proposition recall** | `11/17` (`64.7%`) | **`12/17` (`70.6%`)** | **`12/17` (`70.6%`)** |
| **Question directly answered** | `10/16` (`62.5%`) | **`11/16` (`68.8%`)** | **`11/16` (`68.8%`)** |
| **False abstention rate** | `46.2%` (`6/13`) | `53.9%` (`7/13`) | **`46.2%` (`6/13`)** |
| **Correct abstention rate** | `0/2` (`0.0%`) | **`1/2` (`50.0%`)** | **`1/2` (`50.0%`)** |
| **True unsupported leak rate** | **`0.0%`** | **`0.0%`** | **`0.0%`** |
| **Structural citation validity** | **`100.0%` (`16/16`)** | **`100.0%` (`16/16`)** | **`100.0%` (`16/16`)** |
| **Genuine excerpt entailment (`judge_v2`)** | *`unmeasured`* *(proxy `37.3%`)* | **`47.7%` (`11/16`)** | `41.7%` (`11/16`) |
| **Fallback rate** | **`6.25%`** | `31.25%` | `37.5%` |
| **Mean / p50 / p95 latency** | **`39.1 / 36.8 / 47.2s`** | `47.5 / 44.8 / 67.8s` | `51.2 / 50.2 / 81.5s` |
| **Total tokens** | **`86,584`** | `105,169` | `108,735` |
| **Langfuse eval trace** | `3e9735ab-...` | `79c4fa28-...` | **`f4b04cd0-792d-48cc-9a6a-84584f2c9f92`** |

**Case transitions (Baseline → Step 4b):** `PASS->PASS`: `d2-hybrid-02` (1). `IMPROVED`: `d2-fact-01` (`8 bits`), `d2-conf-02` (`SSE` false premise refuted!) (2). `REGRESSED`: `d2-conf-01` (had passed `eval_v2.0` *only* because `v2.0` ignored negation!). `FAIL->FAIL`: 12.

---

## 5. Remaining Verified Bottlenecks (From Step 4b Langfuse Traces)

1. **900-char real web chunks overwhelm `llama3.2:3b` entailment:** On `d2-doc-02` (`trace 6e2315ed-dd8d-429d-94c0-a8c95ab5640c`), MDN returned the **exact** sentence (*"the response must not include any content or the Content-Length header"*), yet `llama3.2:3b` marked it `neutral, relevance: 0.0`.
2. **Exact-number / entity chunk ranking:** On `d2-fact-02` (`trace 48e73d3f-64a3-4256-8eb6-dcce348e270f`), Wikipedia selected the `451` paragraph and IANA selected the `1xx` table instead of the `404` paragraph; on `d2-multi-01` (`trace 4bdb888f-0382-4829-9b3c-7beb9920f7b6`), MDN matched SVG `kernelMatrix` on the single word `"kernel"`.
3. **Zero-cost model ceiling:** Even with strong free authoritative retrieval, reaching **`≥90%` (`≥29/32`)** on full multi-sentence live web pages likely requires either **sentence-level window extraction** before assessment **plus** a stronger reasoning model (e.g. fellowship-provided gateway credits or legitimate free API tier routed through LiteLLM — requires your approval before changing providers!).

---

## 6. Automated Checks & Manual Verification (PowerShell)

- `ruff format --check --no-cache src tests scripts`: clean (`51 files left unchanged`)
- `ruff check --no-cache src tests scripts`: **`All checks passed!`**
- `ty check --error-on-warning src tests scripts`: **`All checks passed!`**
- `scripts/run_tests.py -q -W error`: **`165 passed, 17 subtests passed in 8.61s`**

```powershell
Set-Location C:\verilens
$py = ".\.venv\Scripts\python.exe"
& $py scripts/run_tests.py -v tests/test_eval_v2_2.py tests/test_step4_upgrades.py
& $py scripts/run_tests.py -q -W error
& $py -m verilens.eval_runner --mode frozen --split all
```

Langfuse traces:
- Step 4 eval: `http://localhost:3000/trace/79c4fa28-2c64-4a7f-8282-21e52e3c5083`
- Step 4b eval: `http://localhost:3000/trace/f4b04cd0-792d-48cc-9a6a-84584f2c9f92`
- `d2-doc-02` assessor trace: `http://localhost:3000/trace/6e2315ed-dd8d-429d-94c0-a8c95ab5640c`

**Proposed Git Scope (excluding `.env`, `frontend/tsconfig.tsbuildinfo`, `evals/results/latest_frozen_eval.json`, raw JSONL checkpoints):**
`src/verilens/{eval_v2_2,live_eval_v2}.py`, `src/verilens/agents/{fact_checker,judge_v2}.py`, `src/verilens/retrieval/{documents,snapshots,web}.py`, `tests/{test_eval_v2_2,test_step4_upgrades}.py`, `tests/test_milestone_e2b.py`, `docs/acceptance/checkpoint-b-report.md`, `docs/{implementation-progress,evaluation-rubric}.md`.
