# VeriLens — Architecture Explained (Plain English + Technical Reference)

## 1. Problem Statement & Target Users
Modern AI assistants often write fluent answers with invented citations, weak single-source claims, or hidden uncertainty. **VeriLens** is a trustworthy multi-agent research and fact-checking workspace built for **research analysts, students, and knowledge workers** who need to verify claims before relying on them.

Every claim leaves with one explicit verdict:
- **`supported`** — corroborated by **at least 2 independent origins** with verified verbatim excerpts and no unresolved contradiction.
- **`disputed`** — contradicted by verified evidence or conflicting sources (never silently averaged away).
- **`unverified`** — insufficient independent evidence (retained visibly in the claim ledger, never discarded).

## 2. End-to-End Architecture

```mermaid
flowchart TD
    Q["User Research Question"] --> P["Planner Agent (planner_v2)"]
    P --> W["Web Searcher (Wikipedia + Extlinks + MDN + IETF + OpenAlex + Crossref fallback)"]
    P --> D["Document Searcher (PostgreSQL + pgvector 768-dim RAG)"]
    W --> M["Evidence Merge & Deduplication (source + passage bundles capped together)"]
    D --> M
    M --> FC["Fact-Checker Agent (claim_extractor_v4 + claim_assessor_v5 + connected origin clustering)"]
    FC --> R{"Unresolved claims & round < max_iterations?"}
    R -->|Yes + budget left| F["Targeted Follow-Up (research_recovery_round)"]
    F --> W
    F --> D
    R -->|No| S["Deterministic Synthesizer (synthesizer_deterministic_v2)"]
    S --> V["Strict Citation & Origin Re-Validation (fail closed)"]
    V --> O["ResearchReport + Complete Claim Ledger + Trace & Cost"]
```

All LLM and embedding calls pass through **LiteLLM Proxy** (`127.0.0.1:4000`) → local **Ollama** (`host.docker.internal:11434`). Every run, agent span, tool call, retry, fallback, token count, and evaluation score is traced in self-hosted **Langfuse v2** (`localhost:3000`).

## 3. Every Agent's Responsibility
1. **Planner (`src/verilens/agents/planner.py`, `planner_v2`):** Decomposes the question into sub-questions, web queries, and document queries within strict limits. Never answers the question early.
2. **Web Searcher (`src/verilens/retrieval/web.py`):** Zero-cost retrieval across Wikipedia (with disambiguation filtering), authoritative Wikipedia external primary references (`.gov`/`.edu`/standards/official docs), MDN Web Docs API, IETF Datatracker RFC API, OpenAlex, and Crossref fallback. Enforces SSRF protection, no redirects, `Retry-After` cooldown circuit-breakers, TTL caching, and substantive-content checks.
3. **Document Searcher (`src/verilens/retrieval/documents.py`):** Implements the clean `Retriever` protocol (`retrieve(query, filters, top_k) -> list[EvidencePassage]`) over PostgreSQL + pgvector (`nomic-embed-text`, `768`-dim). Cosine threshold `0.55` + non-generic keyword overlap (`0.72` bypass). *(Ready for future STAIR-inspired hybrid retrieval without touching agents.)*
4. **Fact-Checker (`src/verilens/agents/fact_checker.py`):** Extracts atomic declarative propositions (`claim_extractor_v4`), selects diverse-origin passages with concise verbatim sentence windows, validates quotes **programmatically** against stored passages, enforces entity/unit distractor guards (`GiB` ≠ `TiB`, `3.11` ≠ `3.12`), clusters connected independent origins, and assigns deterministic verdicts.
5. **Synthesizer (`src/verilens/agents/synthesizer.py`, `synthesizer_deterministic_v2`):** Deterministic (no LLM hallucination risk!) assembly of verified findings, citations, full claim ledger (retaining `disputed` & `unverified`), limitations, and fail-closed re-validation of every citation, source mapping, and connected origin count.

## 4. Why We Chose Each Component
- **Multi-agent over single-agent:** Separates planning, parallel retrieval, independent verification, and deterministic synthesis — so the generator cannot grade its own homework.
- **LangGraph:** Explicit typed state, parallel fan-out/fan-in, deterministic conditional routing, and bounded retry limits (`max_iterations`).
- **FastAPI + Ordered SSE:** Non-blocking async orchestration, PostgreSQL `BIGSERIAL` event persistence, and live progress replay (`Last-Event-ID`).
- **PostgreSQL + pgvector:** Single reliable relational + vector store (`documents`, `document_passages`, `research_runs`, `research_events`).
- **LiteLLM Proxy:** Mandatory AI Gateway enforcing virtual keys (`verilens-team-alpha`), budget limits (`max_budget: 5.0`), RPM rate limits (`60`), provider fallback, and zero direct provider calls.
- **Langfuse v2:** Self-hosted, zero-cost observability capturing hierarchical traces, tokens, latency, retries, fallbacks, and evaluation scores with PII/secret redaction.
- **Local Ollama (`llama3.2:3b` + `nomic-embed-text`):** Zero-budget requirement (`\$0.00` external API spend) fitting 100% inside the laptop's 4 GB RTX 3050 VRAM.

## 5. How Source Independence, Verdicts & Confidence Work
- **Connected-component origin clustering (`cluster_independent_origins`):** Merges any two passages joined directly or transitively by:
  1. Same registered domain (`docs.python.org` + `peps.python.org` → `python.org`),
  2. Same DOI,
  3. Identical content hash, or
  4. High 5-word shingle overlap (Jaccard `>= 0.60`, catching syndicated reprints).
  Order-invariant across all permutations (verified by bridge test!).
- **Deterministic verdict policy:**
  - Any verified contradiction → `disputed`
  - Supporting + `>= 2` independent origins + zero contradiction → `supported`
  - Supporting + `1` origin OR no supporting evidence → `unverified`
- **Confidence breakdown:** Explainable heuristic weighted score (relevance, source credibility, independence, agreement, contradiction penalty, qualifier coverage) explicitly labelled **NOT a calibrated probability of truth**.

## 6. Actual Implementation vs. Original Proposal
- **Implemented:** Full LangGraph parallel pipeline, pgvector RAG, LiteLLM virtual-key gateway, Langfuse v2 tracing, FastAPI + ordered SSE, Next.js editorial workspace, deterministic 32-case frozen suite (`32/32`), claim-aligned `eval_v2.2` + blinded excerpt judge `judge_v2`, and zero-cost live authoritative retrieval.
- **Pragmatic zero-cost adaptations:** Replaced paid Tavily/Firecrawl with free Wikipedia + external primary refs + MDN + IETF + OpenAlex + Crossref fallback; replaced cloud LLMs with local Ollama (`llama3.2:3b`); deferred Celery/Redis background workers & STAIR hybrid retrieval until post-baseline.
