# Milestone D — Golden Evaluations, Security Hardening, CI Gate & Demo Playbook

Status: **VERIFIED** (User approved final Milestone D checkpoint for commit & push).

## What Was Built

- **32-case golden dataset** across split-separated files (exceeds 30-case minimum; `author_curated_v1` labels explicitly disclosed):
  - [development.json](../../evals/datasets/development.json) (`16` cases, `v1.0`)
  - [held_out.json](../../evals/datasets/held_out.json) (`16` cases, `v1.0`)
  - Covers numerical/unit claims, comparative claims, multi-source corroboration, time-sensitive scope, disputed/conflicting evidence, insufficient evidence, subdomain-collapse traps (`docs.python.org` + `peps.python.org`, `docs.github.com` + `help.github.com`), syndicated reprints, shared DOIs, fabricated quote traps, and prompt-injection payloads.
- **Reproducible evaluation runner** ([eval_runner.py](../../src/verilens/eval_runner.py)): computes task success, verdict agreement, citation accuracy, unsupported-claim leak rate, repeatability, and p50/p95 latency; saves results to `evals/results/latest_frozen_eval.json` (served live on `http://localhost:3001/evaluations`); pushes real `score-create` events to Langfuse v2; enforces `--gate 0.90` exit status.
- **Adversarial security & repeatability suite** ([test_security_and_evals.py](../../tests/test_security_and_evals.py)): prompt-injection payloads, synthetic PII & secret redaction, SSRF URL blocking, and 32-case golden benchmark + repeatability checks.
- **Updated CI workflow** ([.github/workflows/ci.yml](../../.github/workflows/ci.yml)): enforces Python Ruff + `ty` + pytest + **32-case offline evaluation gate (`>= 90%`)** plus a **Next.js `typecheck` & `build`** job.
- **Demo playbook** ([docs/demo-playbook.md](../demo-playbook.md)): < 10 min story, 3 live questions, gateway vs app failure-recovery traces, startup commands, and honest limitations.

## Executed Evaluation Evidence (Honest Run History)

1. **Initial run** (caught 3 trailing-period mismatches in our own frozen excerpts via strict verbatim quote checking!):
   - Langfuse trace: `http://localhost:3000/trace/e4431c26-3576-40ed-b1ec-975ba7175382`
   - `29/32` passed (`90.62%`), `verdict_agreement: 93.75%`, `citation_accuracy: 100%`, `unsupported_claim_leak_rate: 0.0%`, `repeatability: 100%`.
2. **Corrected verbatim excerpts run** ([latest_frozen_eval.json](../../evals/results/latest_frozen_eval.json)):
   - Langfuse trace: `http://localhost:3000/trace/c82e1e84-f99d-47a7-bf95-855b85824e7b`
   - **`32/32` passed (`100.0%`)**, `verdict_agreement: 100.0%`, `citation_accuracy: 100.0%`, `unsupported_claim_leak_rate: 0.0%`, `repeatability: 100.0%`, `p50: 0.00028s`, `p95: 0.00053s`.
   - *Explicit limitation:* Frozen-evidence runs validate deterministic VeriLens verdict, independence, citation, and safety logic — they do **not** measure live LLM extraction variance (or replace external human-labelled dataset audits).
- **Full regression suite:** **`107 passed, 13 subtests passed`**, Ruff & `ty --error-on-warning` clean.

## Quick Verification (PowerShell)

```powershell
cd C:\verilens
.venv\Scripts\python.exe -m verilens.eval_runner --mode frozen --split all --gate 0.90
```

Open:
- Evaluations UI (now showing real 16+16 splits & latest `32/32` JSON results!): `http://localhost:3001/evaluations`
- Langfuse evaluation trace & scores: `http://localhost:3000/trace/c82e1e84-f99d-47a7-bf95-855b85824e7b`
