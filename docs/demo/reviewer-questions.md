# VeriLens — 32 Likely Reviewer Questions & Honest Answers

### Beginner / Product Questions
1. **What does VeriLens do in one sentence?**
   It takes a research question, gathers evidence from web and document sources in parallel, checks every extracted claim against at least two independent origins with exact quotes, and returns a cited report that visibly preserves disputed and unverified claims.
2. **Who is the primary user?**
   Research analysts, students doing evidence-based writing, and knowledge workers who need auditable claims instead of unverified AI summaries.
3. **What problem does it solve beyond ChatGPT or Perplexity?**
   Standard chat models blend strong and weak claims together. VeriLens separates LLM stance proposals from deterministic verdict rules, collapses duplicate/syndicated sources, validates quotes verbatim, and never hides uncertainty.
4. **Why show `unverified` and `disputed` claims instead of deleting them?**
   Silently dropping uncertain claims creates false confidence. Retaining them in the claim ledger lets reviewers inspect what was checked and *why* it failed corroboration.
5. **What does the confidence score mean?**
   It is an explainable heuristic evidence-quality score (relevance, credibility, independence, agreement, contradiction penalty, qualifier coverage) — explicitly labelled **not** a calibrated probability of truth.
6. **How much does it cost to run?**
   External API cash spend is **`\$0.00`**. All inference and embeddings run locally on Ollama via LiteLLM. Unknown local inference cost is shown as **Unavailable — local inference**, never falsely reported as `\$0.00` model cost.
7. **Is this a real live application or mocked?**
   Real live end-to-end: FastAPI, PostgreSQL + pgvector, Redis, LiteLLM Proxy, Ollama (`llama3.2:3b` + `nomic-embed-text`), Langfuse v2, Next.js frontend, and live Wikipedia/MDN/IETF/OpenAlex/Crossref APIs.
8. **How do users upload their own documents?**
   Via the Document Library page (`POST /api/documents`), which extracts text, chunks it, generates 768-dim embeddings via LiteLLM, and stores vectors in PostgreSQL + pgvector.

### Architecture & Engineering Questions
9. **Why multi-agent instead of one single prompt?**
   Separating Planner, parallel Searchers, Fact-Checker, and deterministic Synthesizer prevents one model call from fabricating evidence and grading its own work.
10. **Why LangGraph instead of autonomous agent-to-agent loops?**
    LangGraph enforces explicit typed state, parallel fan-out/fan-in, deterministic conditional routing, and strict bounded loops (`max_iterations`), eliminating runaway token spend or infinite loops.
11. **Why not use an LLM for the Synthesizer?**
    Deterministic synthesis (`synthesizer_deterministic_v2`) guarantees **zero new claims or distorted citations** can sneak into the final report.
12. **Why FastAPI + SSE instead of WebSockets or polling?**
    Research progress is unidirectional server-to-client. SSE works cleanly over standard HTTP, supports `Last-Event-ID` replay backed by PostgreSQL `BIGSERIAL` rows, and reconnects automatically.
13. **Why PostgreSQL + pgvector instead of a separate vector DB?**
    One reliable ACID database handles both relational run/event/citation persistence and 768-dim vector search — simpler to deploy, back up, and keep consistent.
14. **Why LiteLLM Proxy in front of local Ollama?**
    To enforce the fellowship's mandatory AI Gateway boundary: virtual keys, per-team budget caps (`\$5.00`), RPM rate limits (`60`), unified OpenAI-compatible protocol, fallback routes, and clean swap-in of cloud models later with zero app code changes.
15. **Why Langfuse v2 self-hosted?**
    Zero external cost, full local privacy, and hierarchical trace visibility (`session → trace → agent/tool span → generation → retry/fallback event → evaluation score`).
16. **How do you prevent race conditions in parallel LangGraph branches?**
    State reducers merge sources by `source_id`, passages by `content_hash`, executed queries by deduplicated list, and metrics by `operator.add`. `_bound_bundle()` caps sources and passages together so no passage loses its snapshot.

### Verification, Integrity & Security Questions
17. **How do you prevent hallucinated citations?**
    Every quote must match the stored `EvidencePassage` verbatim (whitespace/smart-quote normalized). Every finding's `citation_ids` must match its ledger claim's exact `supporting_evidence` sources, and `validate_report_citations()` fails closed if any mapping is invalid.
18. **Can citations still be misleading even if the quote exists verbatim?**
    Yes — structural validity ≠ semantic entailment. That's why we added `judge_v2` (blinded excerpt-level entailment) separately from structural validation, and we explicitly disclose that gap.
19. **What counts as an independent source?**
    Two passages with no direct or transitive link via: registered domain (`docs.python.org` = `peps.python.org`), DOI, identical content hash, or 5-word shingle Jaccard overlap `>= 0.60`.
20. **What if two different websites copy the same press release?**
    Our connected-component clusterer catches high shingle overlap (`>= 0.60`) and collapses them to **1 origin**, keeping the claim `unverified`.
21. **How did you fix the bridge-record clustering bug?**
    An independent code audit found greedy first-match clustering was order-dependent across `A–C` (domain) and `B–C` (DOI). We integrated `VeriLens-integrity.patch` to merge *all* connected clusters, verified invariant across all 6 permutations.
22. **How do you handle conflicting sources?**
    Any verified contradicting passage sets the verdict to `disputed`, retains both supporting and contradicting evidence in the ledger, and never hides the conflict.
23. **How do you prevent prompt injection from webpages?**
    All external text is wrapped in `<untrusted_evidence>`, heuristic-flagged, sanitized, truncated, and never executed as instructions; plus deterministic rules prevent an injected webpage from overriding the 2-origin requirement.
24. **How do you protect against SSRF?**
    `validate_public_url()` blocks private/loopback/link-local IPs, disables HTTP redirects (`follow_redirects=False`), disables proxy env inheritance (`trust_env=False`), caps response bytes/timeouts, and never forwards credentials.
25. **What happens if Langfuse goes down?**
    `LangfuseHttpSink` catches export failures, logs a counter, and never crashes a user research run (covered by automated tests).
26. **What happens if a web search API returns 429 or times out?**
    Per-provider minimum-interval rate limiting, `Retry-After` cooldown circuit-breakers, bounded exponential backoff on `502`/`503`/`504`/timeouts, and automatic fallback from OpenAlex to Crossref (zero fabricated results!).

### Hard Evaluation & Limitation Questions
27. **Why does frozen evaluation achieve 100% (32/32) while live evaluation is much lower?**
    The frozen suite tests our **deterministic rules** (independence, quote check, verdict policy, injection flags) given clean evidence. Live evaluation adds **real noisy web pages + local 3B claim extraction + stance reasoning** — fundamentally harder and honestly reported separately.
28. **Why is live accuracy below your 90% target right now?**
    Two measured reasons: (1) free public APIs return multi-paragraph/noisy pages compared to paid search, and (2) `llama3.2:3b` (3B, 4 GB VRAM) struggles with nuanced entailment on long chunks. When given clean short passages in our Step 3 diagnostic, the *exact same* 3B model hit **6/7 (85.7%)**.
29. **Why didn't you just use `llama3:latest` (8B) or a cloud model?**
    We benchmarked `llama3:latest` (8B) live: it spilled 56% onto CPU on our 4 GB RTX 3050, ran **4.8× slower** (`178s` vs `37s`), and scored **lower** (`1/4` vs `2/4`) due to timeouts/fallbacks. Paid cloud APIs violated our strict `\$0.00` budget constraint.
30. **What was your most important engineering discovery?**
    Three bugs caught strictly through tracing and audits: (1) `qualifiers: null` silently discarding valid `claim_extractor` JSON (cutting fallback rate from `68.8% → 6.25%`!), (2) OpenAlex `429` cooldown dropping errors `34 → 4`, and (3) `eval_v1` falsely flagging true off-target facts as leaks and letting empty reports pass.
31. **What is STAIR and how would it improve VeriLens?**
    STAIR-inspired hybrid retrieval combines semantic vectors, lexical BM25/FTS, and document-structure signals (headings, tables, cross-references). We kept our `Retriever` interface clean so we can drop it in as a controlled A/B experiment without rewriting any agent.
32. **How would you scale this in production?**
    Move research execution to Celery workers + Redis queues, object storage (S3/MinIO) for source snapshots, Tavily/Firecrawl for full-page web retrieval, a frontier gateway model for `fact_checker` reasoning with `3B` kept for cheap planning/extraction, and complete independent human review of our 32-case `live_v2` dataset.
