# VeriLens — Future Improvement Roadmap

**Status:** Post-baseline prioritized backlog (recorded at release `e95ea5e`, **not implemented** during publication).  
**Constraint:** Keep external API expenditure at **`$0.00`** until fellowship/team budget explicitly approves paid providers.

---

## P0 — Research Correctness & Evidence Integrity

### P0.1 — Semantic Answer-Alignment Inside Verdict & Finding Promotion
- **Problem:** A `supported` background claim can appear in `Verified findings` even when it does not answer the user's question.
- **Observed behavior:** In live run `4f73fd08`, `"The advent of HTML5 technologies are re-standardizing the web..."` (`3` origins) became the sole verified finding for `"Are Server-Sent Events full-duplex like WebSockets?"`, while the direct directionality claim remained `unverified` (`1` origin).
- **Mitigation already shipped:** `synthesizer.py` now sorts by question-relevance overlap (`ratio >= 0.65`) and explicitly warns when supported findings are context only.
- **Remaining root cause (likely):** Claim extractor still emits background claims alongside the primary proposition, and the synthesizer uses lexical overlap rather than semantic entailment.
- **Proposed fix:** Separate `direct_answer`, `supporting_context`, `contradictory_evidence`, and `unverified_findings` fields in `ResearchReport`; verify proposition-to-question alignment with a compact structured check.
- **Relevant files:** `src/verilens/schemas.py`, `src/verilens/agents/synthesizer.py`, `frontend/src/app/runs/[id]/page.tsx`.
- **Acceptance criteria:** Off-topic supported facts never render as the primary answer; direct unverified propositions appear prominently above background context.
- **Required tests:** Regression test covering `4f73fd08` plus multi-step and numerical comparison questions.
- **Metric / Effort:** `question_directly_answered_rate` (`eval_v2.2`) · **Medium (1–2 days)**.

### P0.2 — Prevent Claim Subject/Unit Drift During Extraction & Verification
- **Problem:** Small local models (`llama3.2:3b`) occasionally attach numbers from another unit or sentence to the question's subject.
- **Observed behavior:**
  - Run `dfc2ab3f`: emitted `"One byte equals 1,000,000 bytes."`, `"10^6 bytes"`, `"2^20 bytes"` (fixed for same-unit identities via `has_impossible_self_unit_identity()`).
  - Run `849e0f6e` & `4d0ed01b`: paraphrased Stanford CS101's `"8 bytes can store..."` as `"8 bits can store..."` while quoting `"8 bytes"` verbatim.
  - Run `2ba0587a`: emitted `"One kilometer equals 3.28 feet."` (safely stayed `unverified`).
- **Root cause (confirmed):** Cross-unit paraphrase mismatch passes verbatim-quote existence checks because the substring check validates the quote text, not numeric/unit equality between claim and quote.
- **Proposed fix:** Add a deterministic claim-vs-excerpt numeric/unit consistency verifier (`claim` unit must match cited `excerpt` unit when both contain quantities; reject or downgrade mismatches to `unverified`).
- **Relevant files:** `src/verilens/agents/fact_checker.py`.
- **Acceptance criteria:** Zero `"8 bits"` claims verified by `"8 bytes"` excerpts; zero false rejections on valid unit synonyms (`eight` ↔ `8`, `octet` ↔ `byte`).
- **Required tests:** Cross-unit claim-vs-quote mismatch unit tests + full `eval_v2.2` dev suite.
- **Metric / Effort:** `semantic_citation_entailment_rate`, `true_unsupported_leak_rate` · **Small–Medium (0.5–1 day)**.

### P0.3 — Multi-Round Consistency & Verdict Stability
- **Problem:** Round 2 can produce different outcomes from Round 1 when no genuinely new evidence arrives.
- **Observed behavior:** Run `2e95a175` Round 2 added `0` new sources/passages, spent `858` tokens, and dropped `claim 2/4` (`0.755 → 0.0`) and `claim 4/4` (`0.725 → 0.0`).
- **Mitigation already shipped:** `graph.py` preserves `source_passage_ids` and retains prior evidence when Round 2 returns zero excerpts.
- **Proposed fix:** Skip re-running `verify_claim()` on a claim when no new candidate passages were added for it since Round 1; keep stable `claim_id` ordering in `claim_ledger`.
- **Relevant files:** `src/verilens/graph.py`.
- **Acceptance criteria:** Identical evidence bundle yields identical Round-1 and Round-2 verdicts and skips redundant LLM calls.
- **Required tests:** Graph test asserting Round-2 skips reassessment when evidence is unchanged and reassesses when new passages arrive.
- **Metric / Effort:** Round-2 regression count = `0`, latency reduction · **Small (0.5 day)**.

---

## P1 — Retrieval Quality & Verification Accuracy

### P1.1 — Bounded Query-Aware Link-Following From Authoritative Overview Pages
- **Problem:** Free overview pages often link to the canonical spec/reference page containing the exact answer.
- **Observed behavior:** Runs `2e95a175` and `4f73fd08` fetched `developer.mozilla.org/.../Server-sent_events` (overview, lacks `"unidirectional"` / `"duplex"`) and truncated `html.spec.whatwg.org/.../server-sent-events.html` at 12,000 chars (TOC + intro only).
- **Proposed fix:** Safely follow up to 2 same-origin, query-scored links (e.g., `EventSource`, `Using_server-sent_events`) from authoritative overview pages using existing `validate_public_url()`, SSRF checks, byte caps, and rate limits; increase section-targeted extraction for long specs.
- **Relevant files:** `src/verilens/retrieval/web.py`, `src/verilens/retrieval/snapshots.py`.
- **Acceptance criteria:** Retrieves substantive primary documentation beyond landing pages without hardcoded URLs or SSRF regressions.
- **Metric / Effort:** `relevant_evidence_recall`, `supported_recall` · **Medium (1–2 days)**.

### P1.2 — Free Search Provider Resilience & Rate-Limit Recovery
- **Problem:** Transient `429` / timeout failures leave zero web results (e.g., `dfc2ab3f` Round 1 & Round 2 returned `0` sources).
- **Mitigation already shipped:** `Retry-After` cooldown, Crossref fallback, `source=%s error=%s` logging, and Langfuse `errors` metadata.
- **Proposed fix:** Add a second legitimate zero-cost general-purpose reference source (with verified endpoint availability), adaptive backoff, and clearer user-facing UI notice when web search experienced provider failures vs genuinely finding zero hits.
- **Relevant files:** `src/verilens/retrieval/web.py`, `frontend/src/app/runs/[id]/page.tsx`.
- **Acceptance criteria:** Distinction between `provider_unavailable`, `rate_limited`, and `no_results` visible in report limitations and SSE events.
- **Metric / Effort:** Web error rate, `task_success_rate` · **Medium (1–2 days)**.

### P1.3 — Evaluator v2.3 Calibration & Unseen 32-Case `live_v2` Benchmark
- **Problem:** Frozen `eval_v2.2` lexical matching and 3B `judge_v2` noise caused two false fails in Checkpoint C (`d2-fact-01` `"One byte contains 8 bits."` scored `0.0` overlap; `d2-conf-02` broke a `0.4286` tie onto a sibling claim and `judge_v2` contradicted itself).
- **Proposed fix:** Complete independent teammate review of `evals/datasets/live_v2/candidates_draft.json`, version `eval_v2.3` with deterministic tie-breaking + stronger semantic judge calibration, and measure untouched held-out cases once.
- **Relevant files:** `src/verilens/eval_v2_2.py`, `src/verilens/agents/judge_v2.py`, `evals/datasets/live_v2/`.
- **Acceptance criteria:** Independent human-vs-LLM judge agreement reported alongside frozen `eval_v2.2` history (never retroactively altering past scores).
- **Metric / Effort:** Inter-rater agreement, `task_success_rate` · **Medium (2 days + human review)**.

### P1.4 — Stronger Reasoning Model Route (When Budget / Free Tier Allows)
- **Problem:** Local `llama3.2:3b` (4 GB VRAM constraint) drives most stance, double-negation, and extraction errors (`3/16` B / `2/16` C live E2E dev vs `6/7` on clean short passages).
- **Proposed fix:** Evaluate a stronger free-tier or fellowship-provided reasoning model routed strictly through LiteLLM (never bypassing the gateway) against `dev_live_v2` using the exact frozen evaluator.
- **Relevant files:** `infra/litellm/config.yaml`, `docs/acceptance/`.
- **Acceptance criteria:** Measurable gain in `supported_recall` and `semantic_citation_entailment_rate` with `0%` unsupported leaks.
- **Metric / Effort:** `task_success_rate` toward `>= 90%` · **Small config + eval run (0.5 day)**.

---

## P2 — Performance & Reliability

### P2.1 — Persistent Background Job Queue (Celery + Redis)
- **Problem:** FastAPI runs background research in-process via `asyncio.create_task`, and provisioned Redis (`:6380`) is not yet wired to job execution.
- **Proposed fix:** Move research run execution into a Celery worker backed by Redis so API restarts do not interrupt in-flight runs; preserve ordered SSE via Postgres event cursor.
- **Relevant files:** `src/verilens/api.py`, `docker-compose.yml`.
- **Metric / Effort:** Crash recovery rate across API restart · **Medium–Large (2–3 days)**.

### P2.2 — Latency Reduction & Adaptive Retrieval Skipping
- **Problem:** Live runs take `35s–75s` locally (`p50 ~43s–50s`, `p95 ~49s–81.5s`).
- **Proposed fix:** Skip redundant Round-2 assessments for already-resolved claims, cache identical immutable document embeddings, and parallelize independent `verify_claim()` calls within gateway RPM budgets.
- **Metric / Effort:** `p50` / `p95` latency at equal or higher `task_success_rate` · **Medium (1–2 days)**.

---

## P3 — User Experience

### P3.1 — Dedicated Report Sections for Direct Answer vs Context vs Unverified
- **Proposed fix:** Visually separate **Direct Answer**, **Supporting Context**, **Contradictory Evidence**, and **Unverified Claims** inside `frontend/src/app/runs/[id]/page.tsx`, plus surface web-provider failure warnings distinctly from zero-result searches.
- **Metric / Effort:** Usability comprehension score (independent user test) · **Small–Medium (1 day)**.

### P3.2 — Automated End-to-End Browser Verification (Playwright / CI)
- **Problem:** Interactive browser checks were blocked when Chrome remote debugging was disabled.
- **Proposed fix:** Add headless Playwright smoke checks covering New Research, History, Report tabs, Library, and Evaluations against fixture mode in CI.
- **Metric / Effort:** Zero broken UI flows across desktop/mobile viewports · **Medium (1 day)**.

---

## P4 — Deployment & Production Readiness

### P4.1 — Authentication, Multi-User Isolation & Rate Limiting
- **Problem:** Current local setup is single-user with no auth, intended strictly for loopback demo use.
- **Proposed fix:** Add session/JWT auth, per-user run ownership, stricter upload scanning, and reverse-proxy TLS termination before any public deployment.
- **Metric / Effort:** Zero unauthorized cross-user access · **Large (3–5 days)**.

### P4.2 — Remote CI Docker Smoke & Containerized Deployment Manifest
- **Proposed fix:** Add containerized FastAPI/Next.js Dockerfiles, read-only health probes, and S3/MinIO snapshot storage replacing local `snapshots/` filesystem paths.
- **Metric / Effort:** Clean reproducible deployment outside developer laptop · **Medium (2 days)**.

---

## P5 — STAIR-Inspired Structure-Aware Hybrid Retrieval

### P5.1 — Benchmark Hybrid (Vector + Lexical + Structure) Behind `Retriever` Protocol
- **Problem:** Pure dense embeddings occasionally return semantically similar but entity/unit-wrong chunks; STAIR-inspired hybrid retrieval was intentionally deferred until after baseline verification.
- **Proposed fix:** Implement PostgreSQL FTS (`tsvector`) + pgvector + section-heading metadata + Reciprocal Rank Fusion behind a feature flag implementing `verilens.retrieval.base.Retriever`, keeping the existing baseline retriever as the control.
- **Relevant files:** `src/verilens/retrieval/base.py`, `src/verilens/retrieval/documents.py`.
- **Acceptance criteria:** Controlled A/B comparison on identical questions, corpus snapshots, models, and prompts showing `recall@k`, `precision@k`, latency, and end-to-end task success.
- **Metric / Effort:** `evidence_recall@k`, `task_success_rate` · **Large (3–5 days)**.

---

## P6 — User Studies & Measurable Impact

### P6.1 — Timed Human-vs-VeriLens Verification Study
- **Problem:** Productivity and trust impact claims remain unverified without real participants.
- **Proposed fix:** Recruit 5–10 students/analysts to verify 5 factual/disputed/unverified questions manually vs with VeriLens; measure time-to-verified-answer, error rate, and trust calibration (SUS questionnaire).
- **Metric / Effort:** Measured median time delta, claim-error rate, SUS score · **External (1–2 weeks)**.
