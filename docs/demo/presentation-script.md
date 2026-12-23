# VeriLens — 8-Minute Spoken Presentation Script

> Speak naturally, not word-for-word. Pause calmly while local 3B inference runs — explain *what* the system is doing on screen!

---

## 0:00–0:45 — Introduction & Problem
*[Screen: VeriLens home / New Research page at `http://localhost:3001`]*

"Hi everyone, I'm Ananya from Team Alpha, presenting **VeriLens** — a multi-agent research and fact-checking pipeline built for Week 5 of the AI FDE Fellowship, running at **zero external API cost**.

The problem we solve is simple: ordinary AI research tools write confident paragraphs even when they only have one weak source, a copied press release, or an invented citation. For analysts and students, that's dangerous. With VeriLens, you ask a question and get a cited report where **every single claim** is explicitly labelled **supported**, **disputed**, or **unverified** — with exact verbatim quotes, confidence breakdowns, token usage, latency, and a full Langfuse trace."

---

## 0:45–1:45 — Architecture
*[Screen: Open `docs/demo/architecture-explained.md` Mermaid diagram, or show the live service health indicators in VeriLens sidebar]*

"Under the hood, VeriLens is orchestrated with **LangGraph**, not loose recursive agents.
1. First, the **Planner** breaks the question into sub-questions and queries.
2. Then **two retrieval branches run in parallel**: our **Document Searcher** over **PostgreSQL and pgvector** (`nomic-embed-text`, 768-dim), and our **Web Searcher** using free authoritative sources — Wikipedia, its primary external references, MDN, IETF RFCs, OpenAlex, and Crossref fallback.
3. All sources pass through SSRF validation, snapshot hashing, and bundle capping.
4. The **Fact-Checker** extracts atomic claims, checks every quote **programmatically** against the stored passage, and clusters **independent origins** — so subdomains like `docs.python.org` and `peps.python.org`, shared DOIs, or syndicated copies count as **one** origin, not two.
5. Finally, a **deterministic Synthesizer** builds the report with **no LLM guessing** — and fails closed if any citation or origin mapping is invalid.
Every single model and embedding call routes through **LiteLLM Proxy** to local **Ollama (`llama3.2:3b`)**, and everything traces into self-hosted **Langfuse**."

---

## 1:45–4:45 — Three Live Research Questions
*[Screen: `http://localhost:3001` → submit each question in live mode, watch SSE stream]*

### Question 1 (Corroborated Fact): *"How many bits are in one byte?"*
- *While generating (~20–35s):* "Watch the live SSE progress stream — these events come straight from PostgreSQL with `Last-Event-ID` replay, so refreshing the page never loses progress. Right now the Planner has finished, Web and Document search ran in parallel, and the Fact-Checker is checking each passage one at a time against our verbatim quote validator."
- *Once complete:* Point out the verdict badge, distinct independent origins (e.g. local corpus + Wikipedia + Stanford/primary source), click a claim to open the **Evidence Inspector**, show the exact quote, heuristic confidence breakdown, and **`External API spend: $0.00 | Model inference cost: Unavailable — local inference`**.

### Question 2 (Technical False Premise): *"Are Server-Sent Events full-duplex like WebSockets?"*
- *While generating:* "This tests whether VeriLens blindly agrees with a false premise. It needs to pull standards evidence showing SSE is unidirectional server-to-client, unlike full-duplex WebSockets."
- *Once complete:* Show how **`disputed` and `unverified` claims remain visible** under *Where evidence is thin* instead of being silently hidden. Note solid/wavy/dotted underlines + icons (never color alone for accessibility!).

### Question 3 (Insufficient Evidence): *"Exactly how many downloads will Python have worldwide in 2035?"*
- *While generating:* "No authoritative source can know a 2035 total in advance. A trustworthy system must refuse to fabricate a number."
- *Once complete:* Highlight the **honest uncertainty** — zero fabricated numbers promoted to `supported`, full claim ledger preserved, clean completion.

*(If live web lags or throttles, switch cleanly to the pre-saved backup run in Research History and label it clearly as a saved live run.)*

---

## 4:45–5:45 — Langfuse & AI Gateway
*[Screen: Switch to `http://localhost:3000` → VeriLens project → Tracing]*

"Observability and gateway routing are non-negotiable. Inside **Langfuse**, let's open the live trace from our run:
- At the top you see the **root trace**, session ID, tags, latency, and tokens.
- Expand `planner`, `web_search`, `document_search`, and `fact_check` — every agent span and tool call is logged separately.
- Expand any `*.complete` generation to see the exact model (`verilens-fast` via LiteLLM), prompt version (`claim_extractor_v4`, `claim_assessor_v5`), token usage, and latency.
- Notice our PII and secret redaction — API keys never enter logs or traces.
- Every call is authenticated with a **restricted LiteLLM virtual key** (`verilens-team-alpha`, budget limit `\$5.00`, `60 RPM`), and unknown local inference cost is reported as **unavailable**, never falsely zero."

---

## 5:45–6:45 — Controlled Failure Recovery
*[Screen: VS Code PowerShell terminal + Langfuse trace]*

"Reliability is 25% of the rubric, so let's show controlled failure recovery live. In PowerShell, I'll call our intentionally broken route `verilens-broken-nofallback` with application fallback to `verilens-fast`:"
```powershell
.\.venv\Scripts\python.exe -m verilens.gateway_smoke --live --protocol openai-chat --model verilens-broken-nofallback --fallback-to verilens-fast --trace
```
"Watch what happens: the primary route fails, VeriLens performs bounded retries, switches cleanly to `verilens-fast`, returns a valid response without crashing, and logs both the error generation, `gateway_retry`, `gateway_fallback`, and recovery generation in Langfuse. We also separately verified **gateway-level fallback** inside LiteLLM itself (`verilens-broken-demo` → `ollama/llama3.2:3b`)."

---

## 6:45–7:30 — Evaluation & Impact
*[Screen: `http://localhost:3001/evaluations`]*

"We strictly separate our evaluations so we never inflate numbers:
1. **Software tests:** 170 automated unit, security, SSRF, prompt-injection, and integrity tests passing (`17 subtests`), plus 12/12 green GitHub Actions runs.
2. **Frozen deterministic suite:** **32/32 (`100%`)** — validates our verdict, connected origin-clustering, quote-substring, and injection rules (with `0%` leaks and `100%` repeatability).
3. **Live end-to-end development suite (`eval_v2.2`):** Much harder — measures real web retrieval + local 3B extraction + blinded excerpt entailment (`judge_v2`). We saw `0%` true unsupported leaks and `100%` structural citation validity, while honest live task success on the 3B model is still well below our 90% goal. When we gave the exact same 3B model clean short passages in a controlled diagnostic, it jumped to **6/7 (85.7%)** — proving authoritative passage quality is the key lever."

---

## 7:30–8:00 — Limitations & Conclusion
"To be completely transparent about limitations: our local 3B model (`llama3.2:3b`) runs at `\$0` on a 4 GB laptop GPU, which limits nuanced entailment on long web pages compared to frontier cloud models, and free public APIs have rate limits and thinner coverage than paid search. Our **32-case final unseen dataset** is drafted and ready for independent teammate review — and STAIR-inspired hybrid retrieval is intentionally queued next behind the clean `Retriever` interface.

Thank you — happy to take your questions!"
