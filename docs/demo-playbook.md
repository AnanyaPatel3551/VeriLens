# VeriLens Demo Playbook & Architecture Walkthrough

## 1. Story in Under 10 Minutes

1. **Problem (1 min):** Standard LLM research tools summarize fluently but blend
   unverified claims, duplicate reprints, and fabricated citations into confident prose.
   VeriLens targets analysts, students, and researchers who need **auditable uncertainty**.
2. **Architecture (2 min):**
   - `Planner` → parallel fan-out `[Web Searcher (Wikipedia/OpenAlex or Tavily), Document Searcher (Postgres + pgvector 768-dim)]` → `Merge & Dedupe` → `Fact-Checker` (verbatim quote validation, conservative domain/DOI/shingle independence clustering, deterministic verdict rules) → bounded conditional re-search loop → deterministic `Synthesizer` with citation checks and complete claim ledger.
   - **Mandatory infrastructure:** Every chat & embedding call passes through **LiteLLM Proxy** (virtual key `verilens-team-alpha`, `max_budget: 5.0`, `rpm_limit: 60`) to local **Ollama** (`llama3:latest`, `llama3.2:3b`, `nomic-embed-text:latest`) — **\$0 API spend**. Every agent, tool, embedding, retry, and fallback is traced in **Langfuse v2.95.11 OSS**.
   - **Swappable retriever contract:** `Retriever.retrieve(query, filters, top_k)` keeps STAIR-inspired hybrid retrieval cleanly deferred without coupling any agent.
3. **Three Live Demo Scenarios (4 min):**
   - **Q1 (Grounded multi-source + local corpus):** *"How many bytes are in one mebibyte (MiB) compared to one megabyte (MB)?"* — demonstrates parallel pgvector + Wikipedia retrieval, `S1..Sn` citation links, and verbatim snapshot inspection.
   - **Q2 (Local standard library scope):** *"In Python 3.13, can tomllib itself write TOML files?"* — demonstrates `docs.python.org` + `peps.python.org` collapsing to **1 independent origin** rather than falsely inflating support.
   - **Q3 (Uncertain / missing evidence):** *"What was the Q3 revenue of fictional private startup Borealis AI?"* — demonstrates honest uncertainty (`unverified`, never hallucinated!).
4. **Controlled Failure Recovery Demo (2 min):**
   - **Gateway-level fallback:** `verilens-broken-demo` → LiteLLM router transparently recovers on `ollama/llama3.2:3b` (`attempts: 1`, `app_fallback_used: false`).
     - Verified trace: `http://localhost:3000/trace/1d492029-08e8-47ef-8f6a-dd6e765063a7`
   - **Application-level fallback:** `verilens-broken-nofallback` fails twice (`ERROR`) → `ResilientGateway` emits `WARNING gateway_retry` and `WARNING gateway_fallback` → recovers on `verilens-fast` (`attempts: 3`, `fallback_used: true`, `35 tokens`, `0.12s`).
     - Verified trace: `http://localhost:3000/trace/513d580b-e1ff-4720-97ef-d4276a638afb`
5. **Q&A & Honest Limitations (1 min):**
   - **Measured cost:** `\$0.00` external API spend (local Ollama); missing gateway cost fields stay explicitly `Unavailable` (`null`), never fabricated as `\$0.00`.
   - **Measured latency:** Local CPU cold load `32–95s`; warm `llama3.2:3b` calls `0.12–0.49s`; full 2-round multi-agent run `~77–128s` (`Rounds=1` cuts wall time roughly in half).
   - **Real evaluation nuance:** Frozen 32-case benchmark verifies deterministic verdict, origin-independence, citation, and safety rules (not live LLM extraction variance). Initial run scored `29/32` (`90.62%`) because our strict verbatim checker caught 3 punctuation mismatches in our own frozen excerpts! On live `verilens-fast` (3B local model), JSON compliance is weaker than frontier reasoning models, so claims stay conservatively `unverified` instead of hallucinating citations.
   - **STAIR hybrid retrieval:** Intentionally deferred until after baseline evaluation.

## 2. Startup Commands (PowerShell)

```powershell
cd C:\verilens
docker compose up -d
.venv\Scripts\python.exe -m uvicorn verilens.api:app --host 127.0.0.1 --port 8000
# In a second terminal:
cd C:\verilens\frontend
npm run start
```

Open:
- **VeriLens Workspace:** `http://localhost:3001`
- **FastAPI Health:** `http://127.0.0.1:8000/api/health`
- **Langfuse Traces:** `http://localhost:3000`
- **LiteLLM Gateway:** `http://127.0.0.1:4000/health/liveliness`
