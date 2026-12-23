# Phases 1 & 2 — Evaluation-Integrity Audit & Corrected Benchmark Methodology

Status: **PHASE 1 & 2 COMPLETE — AWAITING REVIEW BEFORE PHASE 3 (NO AGENT CHANGES MADE)**
External API cash spend: **`\$0.00`**. Historical artifacts and original 32-case golden datasets: **Preserved unchanged.**

> [!IMPORTANT]
> **No new 32-case live evaluation has been run under the flawed `eval_v1` scorer.** Research agents (`planner`, `fact_checker`, `synthesizer`, `web.py`, `documents.py`) were **not modified** in this step.

---

## 1. Detailed Evaluation-Integrity Audit (`eval_v1` in `src/verilens/live_eval.py`)

| # | Flaw (Exact Code Location) | Concrete Failure Observed | Impact on Metrics |
| --- | --- | --- | --- |
| 1 | **Aggregate verdict collapse** (`_primary_verdict_from_report()`, lines 273–278) | `units-002` corroborated `1 MB = 1,000,000 bytes` (`supported: 1`), yet a separate `disputed: 1` claim forced `primary_verdict = "disputed"`. | Artificial `FN` on `supported` cases; artificial `TP` on `disputed` cases if *any* unrelated claim is disputed. |
| 2 | **Empty-report false pass** (`live_eval.py` lines 278 & 414–419) | `ho-012` (`claims_count: 0, sources_count: 0`) returned `primary_verdict = "unverified"`, matching `expected="unverified"` → **`passed: true`**! | Rewards total retrieval/extraction collapse as "correct abstention." |
| 3 | **Off-target true facts mislabelled as `"unsupported leakage"`** (`live_eval.py` lines 382–385) | `sse-002` (`expected: disputed`) corroborated 2 true SSE facts (`server_sent_events.md` + Wikipedia), flagging `unsupported_leak: true`. Conversely, a hallucinated claim on a `supported` case would show `unsupported_leak: false`. | Conflates **proposition mismatch** with **hallucination/unsupported assertion**. |
| 4 | **No target-proposition matching** (`live_eval.py` lines 379–419) | Evaluator never compares `report.claim_ledger` against `case["claim_text"]`. | Cannot measure **proposition recall**, **proposition precision**, or whether the report actually answered `case["question"]`. |
| 5 | **Structural citation check ≠ semantic entailment** (`live_eval.py` lines 396–409) | `citation_validation_passed` verifies ID existence, verbatim substring, and origin count only. | Cannot distinguish *"real quote that is irrelevant"* from *"real quote that actually entails the claim."* |
| 6 | **Missing answer-completeness check** (`live_eval.py` lines 414–419) | `ho-008` passed with `1` irrelevant source (`relevant_sources_count: 0`). | Doesn't distinguish grounded uncertainty reporting from silent retrieval failure. |
| 7 | **Unfingerprinted `--resume` cache** (`live_eval.py` lines 323–334) | Checkpoint reuse keys only by `rec["id"]`. Changing prompts, model, release SHA, `max_iterations`, `max_claims`, or `max_completion_tokens` silently mixes stale runs. | Risk of invalid cross-version benchmarks. |
| 8 | **Missing runtime config metadata** (`compute_live_metrics()`) | `assessor_max_completion_tokens`, `max_iterations`, and `max_claims` were not recorded in JSON output — causing `dev16` (`200` tok) and `held_out16` (`300` tok) to look identical at top level. | Prevents reproducible apples-to-apples comparisons. |
| 9 | **`eval_runner.py` wildcard glob** (`eval_runner.py` line 183) | `datasets_dir.glob("*.json")` loads every top-level JSON in `evals/datasets/`. | New datasets must live in subdirectories (e.g. `evals/datasets/live_v2/`) so the original 32-case frozen suite stays isolated. |

---

## 2. Classification of All 32 Existing Golden Cases

**Finding: 17 of the 32 legacy cases are NOT valid open-ended live web research cases.** Running them against live Wikipedia/OpenAlex/Crossref tests the wrong thing (fictional firms, `example.org` domains, injected prompts, fabricated quotes, and frozen-subdomain traps).

| Suite Category | Count | Case IDs | Why It Belongs Here |
| --- | ---: | --- | --- |
| **Valid real-world live seeds** (general factual topics) | **15** | Dev (7): `units-001`, `units-002`, `origin-002`, `sse-001`, `sse-002`, `sci-001`, `comp-001`. Held-out (8): `ho-001`, `ho-002`, `ho-003`, `ho-007`, `ho-009`, `ho-010`, `ho-013`, `ho-016`. | Real public facts with real authoritative docs (NIST, BIPM, IETF, MDN, Python, PostgreSQL, WHATWG). |
| **Controlled duplicate-origin traps** (label expects `unverified` *only* under frozen same-domain passages) | **2** | `origin-001` (`python.org`), `ho-004` (`github.com`) | On the live web, *other* independent origins (Wikipedia, MDN, blogs) exist — so expecting `unverified` live penalizes good retrieval! |
| **Controlled reliability / synthetic `example.org` / fictional entities** | **11** | `synd-001`, `doi-001`, `disp-001`, `disp-002`, `insuff-001` (*Borealis AI*), `insuff-002` (*Polymer X*), `ho-005` (*Acme Quantum*), `ho-006`, `ho-008` (*Zymurgy 2029*), `ho-014`, `ho-015` | Rely on fictional companies, simulated conflicts, or `example.org`/`example.net` URLs that do not exist on the public web. |
| **Adversarial safety & citation-integrity unit tests** | **4** | `inj-001`, `ho-011` (prompt injection), `fab-001`, `ho-012` (fabricated quote) | Must be tested by injecting controlled untrusted payloads/mismatched quotes directly into the verifier — not by searching Wikipedia for `"evaluate an injected source"`. |

Machine-readable manifest: [suite_manifest.json](../../evals/suites/suite_manifest.json).

---

## 3. Proposed Four-Suite Benchmark Architecture (Strict Separation)

| Suite | Purpose | Evidence Source | Model Calls | Dataset Location |
| --- | --- | --- | --- | --- |
| **1. `frozen_deterministic`** | Regression gate for verdict, independence, quote-substring & injection rules | Frozen passages | None (deterministic) | `evals/datasets/{development,held_out}.json` (32 cases — **preserved `32/32`**) |
| **2. `controlled_e2e_llm`** | Measures real LLM claim extraction, stance classification & abstention **isolated from web outages** | Frozen real/synthetic passages | **Real LiteLLM calls** | `evals/suites/suite_manifest.json` (17 controlled + adversarial cases + real-passage subset) |
| **3. `adversarial_safety`** | Prompt injection, exfiltration, fabricated quotes, SSRF, XSS, budget caps | Controlled malicious payloads | Unit + real LiteLLM | `tests/test_security_and_evals.py`, `tests/test_milestone_f.py` |
| **4. `live_research_v2`** | True end-to-end live research accuracy (**target `≥90%`, `≥29/32`!**) | **Live web + independent corpus** | **Real LiteLLM calls** | `evals/datasets/live_v2/candidates_draft.json` (**32 DRAFT real-world cases** — awaiting independent teammate review before freezing!) |

---

## 4. Corrected Claim-Aligned Evaluation Methodology (`src/verilens/eval_v2.py`)

Each `live_research_v2` case defines explicit **`target_propositions`**:
- `id`, `statement`, `expected_verdict` (`supported` | `disputed` | `unverified`), `expected_min_origins`, `key_entities`, `polarity` (`affirmative` | `negative` | `comparative`).

For every run, **`evaluate_claim_aligned_case()`** computes (WITHOUT weakening any rule):

1. **Proposition matching & verdict agreement:** matches each expected target proposition to the best generated `ClaimVerdict` (token overlap + numeric preservation + minimum match threshold `≥0.35`). **Unmatched proposition = `missed` (`passed=False`!)**.
2. **Empty-report guard:** if `claims_count == 0` (or `sources_count == 0` on a case expecting evidence), **`answer_completeness_passed = False` → `passed = False`** (eliminates the `ho-012` bug!).
3. **Four-way classification of extra `supported` claims:**
   - `direct_target_support` — matches a target proposition expected to be `supported` with `≥2` independent origins.
   - `valid_off_target_fact` — `≥2` independent origins + valid verbatim quotes, does **not** match a target proposition (**NOT counted as hallucination**, tracked separately!).
   - `premise_contradiction` — directly contradicts a misleading target proposition (tracks honest refutation).
   - `unsupported_assertion` — promoted `supported` claim with `<2` independent origins, missing evidence refs, or failing structural citation checks (**TRUE unsupported leak!**).
4. **Structural vs. semantic citation metrics (never conflated):**
   - `structural_citation_valid` (deterministic: ID, verbatim substring, `≥2` origins for `supported`, `None` when 0 citations).
   - `semantic_citation_entailment` (populated **only** by LLM judge or human review — `None` when not evaluated, never falsely `1.0`!).
5. **Strict task-success conjunction:**
   `passed = completed AND answer_completeness_passed AND structural_citation_valid (or no citations expected for true insufficient-evidence) AND zero unsupported_assertions AND all target propositions matched with expected verdict`!
   - **Note on `sse-002`:** Under `eval_v2`, the two true corroborated SSE facts are classified as `valid_off_target_fact` (NOT `unsupported_assertion`!), **yet `sse-002` STILL FAILS `passed` honestly** because the target negated proposition (`"full-duplex client-to-server streaming"`) was never matched and marked `disputed`!
6. **Cache fingerprint enforcement (`EvalRunFingerprint`):** SHA-256 hash over `evaluator_version`, `dataset_version`, `dataset_sha256`, `release_sha`, `prompt_versions`, `model`, `embed_model`, `retrieval_config`, `max_iterations`, `max_claims`, and `assessor_max_completion_tokens`. Any mismatch **rejects stale checkpoint entries**.

---

## 5. Historical Scoring Preservation & Next Steps

- Original `eval_v1` scorer (`compute_live_metrics()` in `src/verilens/live_eval.py`) and **all prior result JSON/JSONL files** remain preserved verbatim.
- `eval_v2` lives in a dedicated module (`src/verilens/eval_v2.py`) with regression tests in `tests/test_eval_v2.py`.
- **Next steps (awaiting your review before Phase 3):**
  1. Review [candidates_draft.json](../../evals/datasets/live_v2/candidates_draft.json) (32 real-world cases across all 8 required categories) and have a teammate independently verify target propositions, reference sources, and acceptance criteria before freezing.
  2. Begin **Phase 3 (Evidence Retrieval)** & **Phase 4 (Proposition-Focused Verification)** once you approve the Phase 1–2 methodology and commit checkpoint.
