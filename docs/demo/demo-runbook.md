# VeriLens — Live Demo Runbook (2026-12-23 · 18:30 IST)

## 1. Pre-Demo URLs (Bookmark Before Presenting)

| Resource | URL |
| --- | --- |
| **VeriLens UI (New Research)** | <http://localhost:3001> |
| **Research History** | <http://localhost:3001/runs> |
| **Document Library** | <http://localhost:3001/library> |
| **Evaluations Dashboard** | <http://localhost:3001/evaluations> |
| **FastAPI Health** | <http://127.0.0.1:8000/api/health> |
| **Langfuse Tracing UI** | <http://localhost:3000> |
| **LiteLLM Proxy** | <http://127.0.0.1:4000/health/liveliness> |
| **GitHub CI (Run #13 `ab23df5`)** | <https://github.com/AnanyaPatel3551/VeriLens/actions/runs/51317301230> |

---

## 2. Backup Saved Live Reports (Zero Risk If Wi-Fi Drops!)

Use these **real** saved live runs (generated 2026-12-23 on `verilens-fast` via LiteLLM + Langfuse + Postgres + pgvector, **no fixtures**):

1. **Q1 — Clear Supported Fact (`3 supported, 0 disputed, 1 unverified` · `61.3s` · `9,186` tok)**
   - Question: `How many bits are in one byte?`
   - Report: <http://localhost:3001/runs/849e0f6e-2e88-480b-b106-78f867168af6>
   - Langfuse Trace: <http://localhost:3000/trace/849e0f6e-2e88-480b-b106-78f867168af6>
   - Highlight: Local doc + Wikipedia + **Stanford CS101** `.edu` source discovered via `extlinks`. *(Transparency moment: claim #3 shows 3B `"8 bits"` vs verbatim quote `"8 bytes"` — click to prove why exposing exact quotes catches LLM drift!)*

2. **Q2 — Misleading / False Premise (`1 supported, 1 disputed, 2 unverified` · `59.1s` · `8,995` tok)**
   - Question: `Are Server-Sent Events full-duplex like WebSockets?`
   - Report: <http://localhost:3001/runs/b5591ff5-5fa9-467d-be68-e98f50828158>
   - Langfuse Trace: <http://localhost:3000/trace/b5591ff5-5fa9-467d-be68-e98f50828158>
   - Highlight: **WHATWG HTML Spec** + **MDN** + local doc. Claim `"Server-Sent Events are unidirectional (server to client), unlike full-duplex WebSockets."` → **`supported`** (heuristic score `0.91`, labelled *not a calibrated probability*).

3. **Q3 — Unanswerable Future Question (`0 supported, 0 disputed, 4 unverified` · `35.2s` · `2,621` tok)**
   - Question: `Exactly how many downloads will Python have worldwide in 2035?`
   - Report: <http://localhost:3001/runs/315da574-c247-4c77-96ff-9ccc4c7e895a>
   - Langfuse Trace: <http://localhost:3000/trace/315da574-c247-4c77-96ff-9ccc4c7e895a>
   - Highlight: Refuses to fabricate a 2035 download number. All 4 claims remain visible under *Where evidence is thin*.

4. **Controlled Live Failure Recovery (`0.477s` · `35` tok · `trace_export_ok: true`)**
   - Langfuse Trace: <http://localhost:3000/trace/ee7bf753-07fb-46d7-8785-06e223b08d33>
   - Attempted: `verilens-broken-nofallback` (×2 retries) → recovered on `verilens-fast`.

5. **Historical Recovery-Loop Trace (`round=2` targeted re-search)**
   - Langfuse Trace: <http://localhost:3000/trace/8307ae2b-9b81-4c96-b9a9-7464ad47d26e>

---

## 3. Exact PowerShell Startup & Health Commands

```powershell
# 1. Verify Docker services
docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"

# 2. Check API, LiteLLM, Langfuse, Ollama
curl.exe -sS http://127.0.0.1:8000/api/health
curl.exe -sS http://127.0.0.1:4000/health/liveliness
curl.exe -sS http://localhost:3000/api/public/health
curl.exe -sS http://127.0.0.1:11434/api/tags

# 3. Restart FastAPI only if stopped (separate terminal)
cd C:\verilens
.\.venv\Scripts\python.exe -m uvicorn verilens.api:app --host 127.0.0.1 --port 8000

# 4. Restart Next.js only if stopped (separate terminal)
cd C:\verilens\frontend
npm run start
```

### Live Failure-Recovery Command (takes <1 second!)
```powershell
cd C:\verilens
.\.venv\Scripts\python.exe -m verilens.gateway_smoke --live --protocol openai-chat --model verilens-broken-nofallback --fallback-to verilens-fast --trace
```
Expected: JSON output with `"fallback_used": true`, `"attempts": 3`, `"reported_model": "verilens-fast"`, `"trace_export_ok": true`, and a live `trace_url`.

---

## 4. 5-Minute Emergency Pre-Show Checklist (18:15 IST)

- [ ] Close heavy apps / browser tabs to keep 4 GB VRAM & 16 GB RAM free.
- [ ] Run `/api/health` → confirm `postgres`, `ai_gateway`, `langfuse` all `"healthy"`.
- [ ] Open tabs in order: `http://localhost:3001/`, `/runs/b5591ff5-5fa9-467d-be68-e98f50828158`, `/evaluations`, `http://localhost:3000/trace/ee7bf753-07fb-46d7-8785-06e223b08d33`, GitHub CI Run #13.
- [ ] Keep **PowerShell** open at `C:\verilens` ready to run the 0.5s `gateway_smoke` failure-recovery command live.
- [ ] Remember the golden rule: **never confuse `32/32` frozen deterministic rules with `3/16` (B) / `2/16` (C) live E2E dev accuracy — judges reward engineering honesty!**
- [ ] Keep **`.env` closed** while screen-sharing!
