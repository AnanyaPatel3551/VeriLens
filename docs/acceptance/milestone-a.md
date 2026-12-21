# Milestone A — Gateway Resilience, Langfuse Tracing & Local Zero-Cost Stack

Status: **VERIFIED** (User visually confirmed trace `513d580b-e1ff-4720-97ef-d4276a638afb` in Langfuse v2.95.11 UI and approved commit & push).
No fellowship gateway is provided, so Milestone A runs a 100% local,
zero-cost stack: **LiteLLM Proxy** + host **Ollama** + self-hosted
**Langfuse v2** + **PostgreSQL 16 + pgvector** + **Redis 7**.

## Infrastructure & Health (Verified)

All services bind to `127.0.0.1` only. Non-default host ports avoid existing
local containers on `5432` (`typeahead-postgres`) and `6379` (`typeahead-redis`).

| Service | Image (pinned digest) | Host Address | Status |
| --- | --- | --- | --- |
| `verilens-postgres` | `pgvector/pgvector:pg16@sha256:e6d8e5e37ceb25639628e11ca011b90ff6f2b7beb9c2698b2575f3b0038a4c30` | `127.0.0.1:5433` | **Healthy** (`verilens` w/ `vector 1.0.0`, `litellm`, `langfuse` DBs) |
| `verilens-redis` | `redis:7-alpine@sha256:6ab0b6e7381779332f97b8ca76193e45b0756f38d4c0dcda72dbb3c32061ab99` | `127.0.0.1:6380` | **Healthy** |
| `verilens-litellm` | `ghcr.io/berriai/litellm:main-latest@sha256:abf2a5f7d023696afeeafd623d9524225f65deb977b531da9304cd130e6958be` | `127.0.0.1:4000` | **Healthy** (`"I'm alive!"`) |
| `verilens-langfuse` | `ghcr.io/langfuse/langfuse:2@sha256:85c278dcab96c15db94191a5c1664f85aba2d7fb6771a00e99681c902c4b7015` | `http://localhost:3000` | **Healthy** (`{"status":"OK","version":"2.95.11"}`) |

Container → host Ollama connectivity verified from inside `verilens-litellm`
via `http://host.docker.internal:11434/api/tags`.
Local Ollama (`0.40.24`) models already present: `llama3:latest`, `llama3.2:3b`,
`nomic-embed-text:latest`.

## Virtual Key & Reliability Policy (Verified via `/key/info`)

- `key_alias`: `verilens-team-alpha` (stored only in ignored `.env` as `AI_GATEWAY_API_KEY`)
- `models`: `["verilens-primary", "verilens-fast", "verilens-embed", "verilens-broken-demo", "verilens-broken-nofallback"]`
- `max_budget`: `5.0` | `spend`: `0.0` (local Ollama) | `rpm_limit`: `60`
- `metadata`: `{"team": "alpha", "app": "verilens", "environment": "local-zero-cost"}`

## Live Gateway Verification Evidence (Executed)

| Check | Model / Route | Observed Result | Tokens | Cost | Latency |
| --- | --- | --- | --- | --- | --- |
| Live chat | `verilens-fast` → `ollama/llama3.2:3b` | `reply: "OK."`, `reported_model: "verilens-fast"` | `33+3=36` | `null` (unreported) | `95.368s` (cold CPU load) |
| Live embedding | `verilens-embed` → `ollama/nomic-embed-text:latest` | **`dimensions: 768`** | `13+0=13` | `null` (unreported) | `32.28s` (cold load) |
| **Gateway-level fallback** | `verilens-broken-demo` → LiteLLM router | `reported_model: "ollama/llama3.2:3b"`, `app_attempts: 1`, `app_fallback_used: false`, `reply: "OK."` | `33+3=36` | `null` | `0.494s` (warm) |
| **Application-level fallback** | `verilens-broken-nofallback` → `ResilientGateway` → `verilens-fast` | `app_attempts: 3`, `app_fallback_used: true`, `fallback_from: "verilens-broken-nofallback"`, `attempted_models: ["verilens-broken-nofallback", "verilens-broken-nofallback", "verilens-fast"]`, `reply: "OK"` | `33+2=35` | `null` | `0.107s` (warm) |
| Invalid key rejection | `sk-invalid-test-key-000` | `rejected: true`, `code: "authentication"`, `retryable: false` | — | — | fail-fast |

*Honesty notes:* `gateway_request_id` was `null` because LiteLLM did not return
an `x-request-id` header; `cost_usd` remained `null` when absent. Cold CPU
model loading took 32–95s, so live callers should use generous timeouts
(90–120s) on first boot or keep models warm.

## Disk & CI Evidence

- Freed `7.72 GB` safely from regenerable `npm` (`6.0 GB`) and `pip` (`1.7 GB`)
  download caches plus `4.047 GB` of unused Docker build cache (zero volumes
  or project files deleted).
- **GitHub Actions CI:**
  - Feature 1.1 (`f9c5952`): [Run #3 — success](https://github.com/AnanyaPatel3551/VeriLens/actions/runs/50789508504)
  - Feature 1.2 (`815083d`): [Run #4 — success](https://github.com/AnanyaPatel3551/VeriLens/actions/runs/50801694802)
- **Offline suite:** `pip check`, Ruff format/lint (14 files), `ty --error-on-warning`, and **`75 passed, 13 subtests passed`**.

## Live Langfuse Trace Verification Evidence (Executed & Read Back)

Every trace was independently fetched from `GET /api/public/traces/{id}` to
confirm persistence, exact observations, token counts, `cost_status: unavailable`,
and `secret_leaked: false`.

| Check | Model / Route | Trace URL | Observations | Tokens | Cost | Latency | Secrets Leaked |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live chat | `verilens-fast` | `http://localhost:3000/trace/3c68a1b4-62ad-4b95-97ed-31c2fa076ceb` | 2 (`SPAN smoke_agent`, `GENERATION smoke.complete`) | `32+3=35` | `null` | `8.58s` | `false` |
| Live embedding | `verilens-embed` | `http://localhost:3000/trace/5fd9f32b-8f6d-492e-aa53-2f27df56cfbc` | 2 (`SPAN smoke_agent`, `GENERATION smoke.embed`) | `8+0=8` | `null` | `2.79s` | `false` |
| **Gateway-level fallback** | `verilens-broken-demo` → `ollama/llama3.2:3b` | `http://localhost:3000/trace/1d492029-08e8-47ef-8f6a-dd6e765063a7` | 2 (`SPAN smoke_agent`, `GENERATION smoke.complete` reporting `ollama/llama3.2:3b`) | `32+3=35` | `null` | `0.23s` | `false` |
| **Application-level fallback** | `verilens-broken-nofallback` ×2 → `verilens-fast` | `http://localhost:3000/trace/513d580b-e1ff-4720-97ef-d4276a638afb` | 6 (`ERROR`, `SPAN`, `WARNING gateway_retry`, `ERROR`, `WARNING gateway_fallback`, `DEFAULT verilens-fast`) | `32+3=35` | `null` | `0.12s` | `false` |

## Acceptance Matrix

| Check | Expected | Observed | Status | Evidence |
| --- | --- | --- | --- | --- |
| M01 Offline suite & CI | Ruff, `ty`, 75+ tests, CI #3 & #4 green | All green | PASS | Outputs & run URLs above |
| M02 Containers healthy | Postgres/pgvector, Redis, LiteLLM, Langfuse healthy | All 4 `(healthy)` | PASS | `docker compose ps` |
| M03 Live chat & embedding | Real Ollama responses via LiteLLM | `OK.`, `768`-dim vector | PASS | JSON output above |
| M04 Gateway vs App fallback | Distinct single-hop router vs 3-attempt app fallback | `ollama/llama3.2:3b` (`attempts=1`) vs `fallback_used=true` (`attempts=3`) | PASS | JSON output above |
| M05 Invalid key rejected | `401` permanent error, no retry | `authentication`, `retryable: false` | PASS | JSON output above |
| M06 Live Langfuse traces | Traces, spans, generations, tokens, latency, fallback events in UI | All 4 persisted, `trace_export_ok: true`, `secret_leaked: false` | PASS | Trace URLs & read-back JSON above |
