# Checkpoint A — Reconciled `eval_v2` Baseline, Integrity Patch & `eval_v2.1`

Status: **AWAITING MANUAL ACCEPTANCE BEFORE COMMIT/PUSH & PHASE 3–4 REPAIRS**
Base commit: **`b8cca51`** (`b8cca51185810980b8155940d6469a3b57fa2cc0`, **CI Run #11 `success`**: https://github.com/AnanyaPatel3551/VeriLens/actions/runs/51279629383).
External API cash spend: **`\$0.00`**. Final 32-case draft dataset (`evals/datasets/live_v2/candidates_draft.json`): **untouched & isolated.**

---

## 1. Accounting Reconciliation (Exact Recomputed Counts)

- **Unique IDs:** Dataset `16`, baseline `16`, checkpoint `16` — `0` missing, `0` extra, `0` duplicates, `0` stale fingerprint rows (`3fbfd2968552469d`), `0` errored (`status != "completed"`).
- **Task success:** **`2/16` (`12.5%`)** passed (`d2-conf-01`, `d2-hybrid-02`); **`14/16`** failed.
- **Target propositions (`17` total — `d2-step-01` has 2):**
  - `matched`: **`11/17` (`64.71%`)**
  - `verdict_match`: **`2/17` (`11.76%`)**
  - `origin_ok`: **`3/17` (`17.65%`)**
  - `supported TP / FP / FN`: **`1 / 0 / 12`** *(unit = **target propositions**)*
- **Why `direct_target_support = 2` vs `TP = 1`:** In `d2-hybrid-02`, two separate supported *claims* both corroborated the single target *proposition* `d2-hybrid-02-p1` (*"Server-Sent Events use the text/event-stream media type."* and *"The media type for SSE is text/event-stream."*). `direct_target_support` counts **claims**; `TP` counts **target propositions**.
- **Semantic score correction (`37.33%`):** `sum(jres.grounding / 5.0) / 15 = 5.6000 / 15 = 0.3733` (`1` unjudged: **`d2-insuff-02`**, `invalid_judge_output`). Reading `src/verilens/agents/judge.py` confirms `judge_v1` receives **only titles, summary, and ledger claims — NOT raw evidence excerpts**. Therefore `37.33%` is now relabelled **`judge_grounding_proxy`**, and **genuine excerpt-level semantic entailment is `unmeasured`**.

---

## 2. Corrected A–M Failure Diagnosis (14 Unique Failing IDs — No Double-Counting)

Earlier table draft accidentally listed `d2-hybrid-01` twice and omitted `d2-num-02`. Exact reconciled set difference (`5 + 3 + 3 + 3 = 14` unique failing IDs):

| Code | Earliest Root Cause | Count | % of Fails (`14`) | Unique Case IDs | Evidence & Notes |
| --- | --- | ---: | ---: | --- | --- |
| **G** | Insufficient independent evidence | **5** | **35.7%** | `d2-fact-01`, `d2-num-02`, `d2-doc-02`, `d2-step-01`, `d2-step-02` | Wikipedia gave 1 good source; OpenAlex/Crossref gave off-topic/metadata-only hits (`Apress`, `CRC Press`, `Qeios`, `Springer`, `SynthesisHub`, `Copernicus`). |
| **H** | Incorrect evidence stance | **3** | **21.4%** | `d2-fact-02` (`404`), `d2-multi-01` (`Linux C`), `d2-hybrid-01` (`tomllib`) | `llama3.2:3b` marked real Wikipedia text confirming `404` / `Linux C` as `contradicts`, and missed `tomllib` binary mode (`web_err: openalex:http_429` secondary tag on `d2-hybrid-01`). |
| **B** | Missing / wrong target proposition | **3** | **21.4%** | `d2-num-01` (`TiB`), `d2-doc-01` (`pathlib`), `d2-multi-02` (`SQLite`) | `d2-doc-01` extracted 3 `tomllib` claims (corpus leak!); `d2-num-01` grabbed `GiB` bytes for `TiB`; `d2-multi-02` fragmented SQLite. |
| **A** | Polarity / abstention mismatch | **3** | **21.4%** | `d2-conf-02` (`SSE`), `d2-insuff-01` (`2035`), `d2-insuff-02` (`Riemann`) | Extracted true counter-fact (`"SSE is unidirectional"`) instead of testing `"SSE is full-duplex"` → `disputed`; extracted background trivia instead of future/unsolved abstention. |
| **D** | Irrelevant search results *(secondary)* | *(11/16)* | *(68.8%)* | Technical & factual cases | Academic APIs poorly serve RFCs, MDN, Python docs, NIST, BIPM. |
| **C** | Provider failure *(secondary)* | `0` prim. *(1 sec.)* | `0%` | `d2-hybrid-01` | E.3 cooldown kept logged `web_errors` to `1` across 16 cases. |

Passed controls (`2/16`): `d2-conf-01` (`SHA-1`), `d2-hybrid-02` (`SSE MIME`).
Langfuse trace verified read-back: `http://localhost:3000/trace/3e9735ab-512f-4524-aa73-482775e8de37` (HTTP `200`, all 11 `eval_v2_*` scores confirmed!).

---

## 3. All 5 Reproduced Counterexamples & Applied Fixes

Every counterexample was **independently reproduced first** on the local working tree:

| # | Counterexample Reproduced | Before | Fix Applied (Locally, Unstaged) | After |
| --- | --- | --- | --- | --- |
| 1 | Opposite polarity (*"allows anonymous"* vs *"does not allow anonymous"*) | `similarity = 1.0` | [eval_v2_1.py](../../src/verilens/eval_v2_1.py) (`polarity_mismatch`) | **Rejected (`0.0`)** |
| 2 | Port/version/unit mismatch (`1234` vs `9876`, `3.11` vs `3.12`, `MiB` vs `MB`) | `similarity = 0.5833` | [eval_v2_1.py](../../src/verilens/eval_v2_1.py) (`numeric_or_version_mismatch`) | **Rejected** |
| 3 | One `Python 3.11` claim reused for both `3.11` and `3.12` targets | `p312` reused `c1` | [eval_v2_1.py](../../src/verilens/eval_v2_1.py) (1-to-1 greedy assignment) | **`p312` unmatched** |
| 4 | Finding supported by `S1`+`S2` citing unrelated `S3` | `(True, ())` | Applied `VeriLens-integrity.patch` → [synthesizer.py](../../src/verilens/agents/synthesizer.py) (`synthesizer_deterministic_v2`) | **Fails closed, findings withheld** |
| 5 | Bridge `A–C` (domain) & `B–C` (DOI) across all 6 permutations | `{1, 2}` (order-dependent!) | Applied `VeriLens-integrity.patch` → [fact_checker.py](../../src/verilens/agents/fact_checker.py) (connected-cluster merge) | **`{1}` for all 6 perms** |

Additional integrity fixes completed alongside the patch:
- **[graph.py](../../src/verilens/graph.py):** added `_bound_bundle()` so `sources` and `passages` are capped **together** (every retained passage maps to a retained `SourceSnapshot`, protecting already-cited source IDs across rounds).
- **[synthesizer.py](../../src/verilens/agents/synthesizer.py):** `independent_origins_total` now uses `cluster_independent_origins()` instead of bare publisher strings.
- **[live_eval_v2.py](../../src/verilens/live_eval_v2.py):** relabelled `judge_v1` output as **`judge_grounding_proxy`** and marked genuine excerpt entailment **`unmeasured`**.
- **Tests added:** [test_integrity_regressions.py](../../tests/test_integrity_regressions.py) (from patch) + [test_eval_v2_1.py](../../tests/test_eval_v2_1.py).

---

## 4. Automated Checks & Manual Verification (PowerShell)

- `ruff format --check --no-cache src tests scripts`: clean
- `ruff check --no-cache src tests scripts`: **`All checks passed!`**
- `ty check --error-on-warning src tests scripts`: **`All checks passed!`**
- `scripts/run_tests.py -q -W error`: **`155 passed, 17 subtests passed in 10.39s`**
- `eval_runner --mode frozen --split all`: **`32/32` (`100%`)**
- `git diff --check`: clean

```powershell
Set-Location C:\verilens
$py = ".\.venv\Scripts\python.exe"
& $py -m pip check
& $py -m ruff format --check --no-cache src tests scripts
& $py -m ruff check --no-cache src tests scripts
.\.venv\Scripts\ty.exe check --error-on-warning src tests scripts
& $py scripts/run_tests.py -q -W error
& $py -m verilens.eval_runner --mode frozen --split all
git diff --check
git status --short
```

### Deliberate Failure & Recovery Check (Manual)
```powershell
& $py scripts/run_tests.py -v tests/test_integrity_regressions.py tests/test_eval_v2_1.py
```
Expected: verifies bridge cluster merging across all 6 permutations (`{1}`), unrelated-`S3` / misbound-passage fail-closed withholding (`verified_findings == ()`), opposite-polarity rejection (`0.0`), numeric/version/unit rejection, and 1-to-1 claim assignment.

### Proposed Git Scope (When Approved — Excludes `.env`, `frontend/tsconfig.tsbuildinfo`, `evals/results/latest_frozen_eval.json`)
- `src/verilens/agents/fact_checker.py`, `src/verilens/agents/synthesizer.py`, `src/verilens/graph.py`
- `src/verilens/eval_v2_1.py`, `src/verilens/live_eval_v2.py`
- `tests/test_integrity_regressions.py`, `tests/test_eval_v2_1.py`, `tests/test_live_eval_v2.py`
- `evals/datasets/dev_live_v2/dev_suite.json`, `evals/results/eval_v2_dev_baseline.json`, `evals/results/eval_v2_dev_checkpoint.jsonl`
- `docs/acceptance/checkpoint-a-baseline.md`, `docs/implementation-progress.md`, `docs/evaluation-rubric.md`
