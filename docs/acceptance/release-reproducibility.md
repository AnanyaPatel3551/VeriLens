# VeriLens — Release Reproducibility Report

**Date:** 2026-12-23  
**Operating System:** Windows 11  
**Python:** `3.13.1` · **Node.js / npm:** `v26.13.1` / `11.1.0` · **Git:** `2.50.1.windows.1` · **Docker Compose:** `v5.1.3` · **Ollama:** `0.40.24`  
**Tested Clean-Clone Commit SHA:** `e95ea5eb44fb2da753dda4b86d4cb3a1c43bf52a`  
**Host Resources Measured Before Test:** `11.92 GB` free disk (`C:`), `15.68 GB` total RAM (`1.28 GB` free while primary stack ran)

---

## 1. Isolated Fresh-Clone Verification (Clean Checkout)

Performed in a separate temporary directory (`.../scratch/verilens-clean-clone`) without touching `C:\verilens`, `.env`, or running Docker volumes.

| # | Step | Result | Evidence |
| --- | --- | --- | --- |
| 1 | `git clone https://github.com/AnanyaPatel3551/VeriLens.git` | **PASS** | Checked out `e95ea5eb44fb2da753dda4b86d4cb3a1c43bf52a` |
| 2 | Required public files present | **PASS** | `pyproject.toml`, `requirements-dev.txt`, `.env.example`, `docker-compose.yml`, `corpus/`, `evals/datasets/`, `infra/`, `scripts/`, `frontend/` |
| 3 | `py -3.13 -m venv .venv` | **PASS** | Isolated venv created |
| 4 | `pip install -e . -r requirements-dev.txt` + `pip check` | **PASS** | `No broken requirements found.` |
| 5 | Package imports & offline fixture CLI (`--fixture`) | **PASS** | Run `557da0bd-...`: `1 supported`, `S1`/`S2`, `Citation Check: PASS`, `0.02s` |
| 6 | Automated suite (`scripts/run_tests.py -q`) | **PASS** | **`179 passed, 34 subtests passed in 5.82s`** |
| 7 | Frozen deterministic eval (`--mode frozen --split all --gate 0.90`) | **PASS** | **`32/32` (`100%`)**, `0%` leaks (`release: e95ea5e`) |
| 8 | `scripts/setup_local.py --check-only` | **PASS** | All `8` toolchain/model checks `[PASS]` |
| 9 | Frontend `npm.cmd ci` | **PASS** | `49 packages` installed in `12s` |
| 10 | Frontend `npm.cmd run typecheck` | **PASS** | `tsc --noEmit` exit `0` |
| 11 | Frontend `npm.cmd run build` | **PASS** | Next.js `15.5.31`, `7/7` routes built cleanly |
| 12 | `docker compose config --quiet` (temporary shell vars only) | **PASS** | Exit `0`, no `.env` file created |

---

## 2. Live Stack Verification (Existing Local Environment — Separate From Clean Clone)

Because only **`1.28 GB` RAM** was free while the primary VeriLens Docker/Ollama stack was running, a *second* simultaneous Docker + Ollama stack was **not** launched. Instead, live end-to-end verification was executed against the existing local installation:

| Check | Result | Verified Evidence |
| --- | --- | --- |
| `scripts/check_setup.py` (all services + DB corpus) | **PASS** | FastAPI `/api/health`, LiteLLM, Langfuse `2.95.11`, Ollama models, `4` indexed docs |
| Live chat smoke (`verilens-fast`) | **PASS** | `35` tok, `8.71s`, `trace_export_ok: true` — trace `a5ceb3e8-7232-43b3-9da3-320478b5edfb` |
| Live embedding smoke (`verilens-embed`) | **PASS** | `768` dims, `8` tok, `5.31s`, `trace_export_ok: true` — trace `1da20a0d-5c7d-4fe6-802c-9cd948a9fd68` |
| Live controlled fallback (`verilens-broken-nofallback` → `verilens-fast`) | **PASS** | `3` attempts, `fallback_used: true`, `4.52s`, `trace_export_ok: true` — trace `27105def-7158-4e58-b399-bfe12c094e28` |
| Live E2E research (`"How many bits are in one byte?"`) | **PASS** | Run `93f5ef86-0e21-4fd7-b92a-f951e56f00f3`: `1 supported, 0 disputed, 3 unverified`, `3` sources, `2` independent origins, `9,269` tok, `61.1s`, `citation_validation_passed: true` |

---

## 3. Known Limitations & Remaining Manual Reviewer Steps

- **Not tested:** a fresh-machine second Docker/Ollama stack, macOS/Linux execution, and automated headless browser UI clicks (Chrome remote debugging disabled).
- **Manual steps required for a reviewer's first live run:** install Docker Desktop + Ollama, run `ollama pull llama3.2:3b` and `ollama pull nomic-embed-text:latest`, generate `AI_GATEWAY_API_KEY` via `/key/generate`, create a local Langfuse project and add `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` to `.env`, and run `--ingest-dir corpus` once.
- **Note on `eval_v2.2` live accuracy:** A completed pipeline does not equal high benchmark accuracy — see `README.md` and `docs/improvement-roadmap.md` for honest `3/16` (B) / `2/16` (C) dev measurements.
