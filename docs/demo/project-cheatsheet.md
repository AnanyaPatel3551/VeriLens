# VeriLens — One-Page Presentation Cheat Sheet

**Objective:** Turn any research question into a cited report where every claim is labelled **`supported`**, **`disputed`**, or **`unverified`** with exact quotes, confidence breakdown, tokens, latency, and a Langfuse trace — at **`\$0.00` external API spend**.

| Dimension | Actual Verified Choice |
| --- | --- |
| **Orchestration** | LangGraph (`StateGraph`, parallel `web_search` + `document_search`, bounded `max_iterations` recovery loop) |
| **Agents** | `planner_v2` → `web_search` + `document_search` → `claim_extractor_v4` + `claim_assessor_v5` (sentence windows) → `synthesizer_deterministic_v2` (fail-closed) |
| **Models (via LiteLLM)** | `verilens-fast` (`ollama/llama3.2:3b`, 100% GPU), `verilens-embed` (`nomic-embed-text`, `768`-dim) |
| **Gateway & Tracing** | LiteLLM Proxy (`127.0.0.1:4000`, virtual key `\$5` / `60 RPM`) + self-hosted Langfuse v2 (`localhost:3000`, redacted) |
| **Storage & Backend** | PostgreSQL 16 + pgvector (`:5433`), Redis (`:6380`), FastAPI + ordered SSE (`:8000`) |
| **Frontend** | Next.js 15 editorial workspace (`localhost:3001`) — solid/wavy/dotted underlines + icons (accessible) |
| **Retrieval ($0)** | Wikipedia + authoritative `extlinks` (`.gov`/`.edu`/standards) + MDN Search API + IETF RFC API + OpenAlex + Crossref fallback |
| **Independent Origin Rule** | Connected-component clustering across domain, DOI, content hash, & shingle Jaccard `>= 0.60` (order-invariant!) |

### Key Verified Numbers (Never Mix Suites!)
- **GitHub Actions CI:** **13/13 passing runs** (latest: `ab23df5` Checkpoint B, Run #13 `completed / success`)
- **Automated Tests:** **`170 passed, 17 subtests passed`** (`pip check`, `ruff`, `ty` clean)
- **Frozen Deterministic Eval:** **`32/32` (`100%`)** — `0%` leaks, `100%` citation accuracy, `100%` repeatability
- **Clean-Passage Diagnostic (`n=7`):** **`6/7` (`85.7%`, `fb=0`)** on `llama3.2:3b` *(provisional diagnostic, not live benchmark)*
- **Live E2E Dev (`dev_live_v2`, `n=16`):**
  - Baseline (`eval_v2.0`): `2/16` (`12.5%`), `1 TP / 0 FP`, `0%` leaks, `100%` structural cites, `6.25%` fallback
  - Checkpoint B (`eval_v2.2` + `judge_v2`): **`3/16` (`18.75%`)**, **`2 TP / 0 FP`**, prop recall **`70.6%`**, `0%` leaks, `100%` structural cites, **`41.7%` macro / `46.4%` micro** excerpt entailment (`11/16` judged)
- **External API Spend:** **`\$0.00`** (*Model inference cost: Unavailable — local inference*)

### Biggest Engineering Wins
1. Applied `VeriLens-integrity.patch` (bridge clustering order-invariant + fail-closed citation validation) + `_bound_bundle()`.
2. Found `qualifiers: null` silently discarding valid LLM JSON → dropped fallback rate from **`68.8% → 6.25%`**.
3. Added `Retry-After` cooldown + Crossref fallback → dropped `429` errors **`34 → 4` (`-88%`)**.
4. Built versioned **`eval_v2.2`** (word/unit normalization, `MiB ≠ MB`, exact max-weight bipartite matching, 4-way relations) + blinded **`judge_v2`** excerpt entailment.
5. Isolated final 32-case `live_v2` dataset (ready for independent teammate review — **never tuned on!**).

### Honest Limitations & Next Steps
- Local 3B model struggles with long real-world chunks; free public APIs have thinner coverage & rate limits than Tavily/Firecrawl.
- Deferred post-baseline: STAIR-inspired hybrid retrieval (clean `Retriever` interface ready), Celery worker queue, teammate review & execution of unseen 32-case `live_v2`, stronger cloud gateway route when budget permits.
