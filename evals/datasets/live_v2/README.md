# `live_v2` Real-World Live Research Dataset (DRAFT)

Status: **`DRAFT_PENDING_TEAMMATE_REVIEW` — NOT FROZEN**

- **Isolation:** Placed in `evals/datasets/live_v2/` so `eval_runner.py`'s legacy `glob("*.json")` continues running **only** the untouched 32-case frozen-evidence suite (`development.json` + `held_out.json`).
- **No leakage:** Do **not** copy answers or passages from `live_v2` into `corpus/`, system prompts, or few-shot examples.
- **Zero synthetic traps:** No `example.org`/`example.net` URLs, no fictional startups, no fabricated quotes, and no prompt-injection payloads (those stay in `controlled_e2e_llm` and `adversarial_safety`).
- **Before freezing (`status: "FROZEN"`):**
  1. An independent teammate must verify each case's `target_propositions`, `expected_verdict`, `reference_urls`, and `acceptance_criteria`.
  2. Set `second_reviewer` and `review_status: "APPROVED"` on every reviewed case.
  3. Record dataset SHA-256 via `EvalRunFingerprint` before running any Phase 7 final benchmark.
