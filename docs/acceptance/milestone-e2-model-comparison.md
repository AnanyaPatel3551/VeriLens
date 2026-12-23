# Milestone E.2 — Local Model Comparison (`verilens-fast` 3B vs. `verilens-primary` 8B)

Status: **CHECKPOINT COMPLETE — AWAITING APPROVAL FOR TARGETED E.2b FIXES**
No paid APIs used (`\$0.00` external API cash spend). Every call routed through LiteLLM Proxy → local Ollama.

## Hardware & Runtime Environment
- **GPU:** NVIDIA GeForce RTX 3050 Laptop GPU (`4,096 MiB` VRAM, `3,962 MiB` free)
- **System RAM:** `15.68 GB` total (`0.99 GB` free during test with Docker + WSL2 + Node + Python running)
- **Disk (`C:`):** `6.72 GB` free
- **Models tested (already cached locally, no downloads):**
  - `verilens-fast` → `ollama/llama3.2:3b` (`2.0 GB`, fits 100% in GPU VRAM)
  - `verilens-primary` → `ollama/llama3:latest` (`4.7 GB` disk / `5.4 GB` runtime footprint → **`56% CPU / 44% GPU`** spillover)
  - `verilens-embed` → `ollama/nomic-embed-text:latest` (`274 MB`)

## Side-by-Side Results (4 Identical Development Cases, `v3` Prompts, `max_iterations=1`)

| Metric | `verilens-fast` (3B) | `verilens-primary` (8B) |
| --- | ---: | ---: |
| Task success rate | **`2/4` (`50.0%`)** | `1/4` (`25.0%`) |
| Verdict agreement | **`2/4` (`50.0%`)** | `1/4` (`25.0%`) |
| Supported precision (`TP / (TP+FP)`) | `1/1` (`100.0%`, *n=1 — not representative*) | `N/A` (`0 TP / 0 FP`) |
| Supported recall (`TP / (TP+FN)`) | **`1/3` (`33.3%`)** | `0/3` (`0.0%`) |
| False abstention rate | **`1/3` (`33.3%`)** | `3/3` (`100.0%`) |
| Correct abstention rate | `1/1` (`100.0%`) | `1/1` (`100.0%`) |
| Citation accuracy | `100.0%` | `100.0%` |
| Unsupported claim leaks | `0.0%` | `0.0%` |
| Fake `disputed` errors | `1` (`units-001`) | **`0`** |
| LLM Judge pass rate (`judge_v1`) | **`1/4` (`25.0%`)** | `0/4` (`0.0%`) |
| Fallback rate | `50.0%` (`2/4`) | `75.0%` (`3/4`, incl. gateway fallback to `ollama/llama3.2:3b`) |
| Mean / p50 / p95 latency | **`37.2s / 26.0s / 56.7s`** | `177.6s / 167.9s / 234.1s` (**4.8× slower**) |
| Warm mean latency | **`30.7s`** | `180.8s` (**5.9× slower**) |
| Total / mean tokens | `25,625` / `6,406` | `24,481` / `6,120` |
| External API cash spend | `\$0.00` | `\$0.00` |
| Model inference cost | `Unavailable — local` | `Unavailable — local` |
| Artifact | [latest_live_eval.json](../../evals/results/latest_live_eval.json) | [live_eval_primary_v3.json](../../evals/results/live_eval_primary_v3.json) |
| Recorded Release SHA | `4383e60` (dirty working tree matching `f318830`) | `f318830` (committed) |
| Langfuse Eval Trace | `09b8204f-af67-4e58-aed1-3d9756ec1ad8` | `654dd7ac-0e25-43e3-9af7-5e7a0f44cde2` |

> [!NOTE]
> **Methodological caveat (code equivalence & fallbacks):** `verilens-fast` `v3` executed against the uncommitted working tree immediately prior to commit `f318830`, so its recorded `release` SHA is `4383e60`, whereas `verilens-primary` `v3` ran after commit `f318830` (`git show --stat f318830` matches the exact same `v3` prompt/agent/eval files). Both runs also experienced fallbacks (`50%` on 3B, `75%` on 8B — including a gateway-level fallback to `ollama/llama3.2:3b` on `units-002`). Treat this as an **observed system-level comparison** under local laptop constraints, not a sterile model-only benchmark.

## Root-Cause Diagnosis (From Real Langfuse Traces)

1. **`document_search` pollution (4/4 cases, BOTH models):** Cosine threshold `>= 0.40` let all 4 `corpus/` docs leak into every query. `verilens-fast` even misread `source_independence.md` (*"A claim with only one independent origin remains unverified"*) as a `contradicts` stance on `units-001`.
2. **Overlong web queries (`origin-002` → `0` web sources, BOTH models):** Wikipedia/OpenAlex need short 2–4 keyword entity queries (`"Python tomllib"`), not full questions. With 0 web sources, reaching 2 independent origins was impossible for any model.
3. **JSON assessment truncation & spillover timeouts:** Requesting 6–8 verbose assessment entries inside `max_completion_tokens=700` triggered fallback truncation on both models. On `units-002`, `verilens-primary` even triggered a real gateway-level fallback to `ollama/llama3.2:3b`.
4. **Hardware finding:** `llama3:latest` (8B) produced cleaner dispute judgment (zero fake `disputed`), **but spilled 56% to CPU**, making it **4.8× slower** with lower task success. For this laptop, `verilens-fast` (3B, 100% GPU) is the practical default once retrieval and context noise are fixed.

## Targeted E.2b Fix Plan (No Weakened Rules, No Altered Labels, No STAIR)
1. **Tighten `PgVectorDocumentStore.retrieve()`:** raise similarity threshold (`0.40 → 0.55`) and require keyword overlap (or `similarity >= 0.65`) so unrelated corpus docs stop leaking in.
2. **Deterministic keyword fallback/shortening for Wikipedia/OpenAlex queries** in `WebRetriever` (e.g. `"Python tomllib"` when a long sentence yields 0 hits).
3. **Distinct-origin candidate selection + larger JSON headroom in `verify_claim()`:** pick top `4` passages prioritizing **one best passage per distinct registered origin** + `max_completion_tokens=900`.
4. **Re-run 4-case dev comparison → full 16-case dev run → freeze → untouched 16-case held-out evaluation.**

## Manual Verification Commands (PowerShell)
```powershell
cd C:\verilens
# Inspect both saved artifacts
Get-Content evals\results\latest_live_eval.json | Select-Object -First 40
Get-Content evals\results\live_eval_primary_v3.json | Select-Object -First 40
```
Open both Langfuse traces:
- `verilens-fast` (3B): `http://localhost:3000/trace/09b8204f-af67-4e58-aed1-3d9756ec1ad8`
- `verilens-primary` (8B): `http://localhost:3000/trace/654dd7ac-0e25-43e3-9af7-5e7a0f44cde2`
