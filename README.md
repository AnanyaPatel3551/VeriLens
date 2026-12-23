# VeriLens

Team Alpha · Build Fast with AI FDE Fellowship · Week 5

VeriLens turns a research question into a report with inspectable evidence. Select a claim to see the excerpts, independent origins and reasons behind its verdict. Open the trace to see which agents ran, how long they took and how many tokens they used.

**Choose a path**

- **Try the offline example** with Git and Python 3.13. Complete steps 1 and 2. No Docker, accounts, GPU or API keys required.
- **Run the live app** with your own local models, database and tracing project. Complete steps 1–8. Public web search sends queries to external services. Use public, non-sensitive questions and documents.
- **Already set up?** Jump to [Restart and stop](#restart-and-stop) or [Testing](#testing).

## 1. Clone and install

The commands use Windows PowerShell from a normal user account. Start in the parent folder where you want the project. Install Git and **Python 3.13** with the Windows Python launcher. The package requires Python >=3.13 and <3.14. Internet access is needed to install dependencies.

~~~powershell
git --version
py -3.13 --version
git clone https://github.com/AnanyaPatel3551/VeriLens.git
Set-Location VeriLens
py -3.13 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -e . -r requirements-dev.txt
& $py -m pip check
~~~

Expect `No broken requirements found.` Keep this terminal in the repository root. If you open another, set `$py` again. Using the interpreter directly avoids activation policy changes.

**macOS/Linux adaptation** — use `python3.13 -m venv .venv`, then `source .venv/bin/activate`. Replace `& $py` with `python`, use `cd` for directory changes and forward slashes for paths. For the Python blocks below replace the opening `@'` with `python - <<'PY'` and the closing `'@ | & $py -` with `PY`. Docker must be able to reach the host Ollama service. These instructions target Docker Desktop on Windows.

## 2. Run a reproducible offline check

~~~powershell
& $py -m verilens.cli "How many bytes are in one MiB compared to one MB?" --fixture
& $py -m verilens.eval_runner --mode frozen --split all --gate 0.90 --out .venv/frozen-review.json
~~~

The first command uses prepared evidence and returns a report with verdicts and sources. The second checks deterministic rules across 32 frozen cases. Look for `mode: frozen_deterministic`, `total_cases: 32` and the pass count. At least 29 passes are required by this gate. **A perfect frozen score does not establish live research accuracy.** The offline path ends here.

## 3. Prepare the live stack

Install Docker Desktop with Linux containers and Compose v2 or later, Ollama on the host, and Node.js 22 with npm (the CI version). Start Docker Desktop and Ollama. Leave several GB free for models and container images. CPU-only inference can be slow.

~~~powershell
docker version
docker compose version
node --version
npm.cmd --version
ollama list
ollama pull llama3.2:3b
ollama pull nomic-embed-text:latest
ollama list
~~~

Check for a Docker **Server** section and both models. The default UI uses `verilens-fast` (3B). Only pull `ollama pull llama3:latest` if testing the larger `verilens-primary` route. Embeddings use `verilens-embed` with 768 dimensions. No paid provider key is needed for this configuration.

| Host port | Service | Where it runs |
| --- | --- | --- |
| 11434 | Ollama | Host |
| 5433 / 6380 | PostgreSQL with pgvector / Redis | Docker |
| 4000 / 3000 | LiteLLM / Langfuse | Docker |
| 8000 / 3001 | FastAPI / Next.js | Separate host terminals |

## 4. Create private settings and start infrastructure

For a **fresh clone only**, check that Git ignores the local file. Expect `.env` in the output. Keep existing installations and their database passwords intact.

~~~powershell
git check-ignore .env
~~~

Paste the entire next block together. It fills [.env.example](.env.example) with local addresses and random secrets, leaving three application keys for step 5. Exclusive creation prevents overwriting an existing file.

~~~powershell
@'
from pathlib import Path
from secrets import token_hex
import os

settings = {
    "POSTGRES_USER": "verilens", "POSTGRES_DB": "verilens",
    "POSTGRES_PASSWORD": token_hex(24), "POSTGRES_PORT": "5433", "REDIS_PORT": "6380",
    "LITELLM_MASTER_KEY": "sk-" + token_hex(32), "LITELLM_SALT_KEY": token_hex(32),
    "LANGFUSE_NEXTAUTH_SECRET": token_hex(32), "LANGFUSE_SALT": token_hex(32),
    "LANGFUSE_BASE_URL": "http://localhost:3000",
    "AI_GATEWAY_BASE_URL": "http://127.0.0.1:4000/v1",
    "AI_GATEWAY_MODEL": "verilens-fast", "AI_GATEWAY_FAST_MODEL": "verilens-fast",
    "AI_GATEWAY_EMBED_MODEL": "verilens-embed",
}
lines = Path(".env.example").read_text(encoding="utf-8").splitlines()
for name, value in settings.items():
    lines[lines.index(name + "=")] = name + "=" + value
template = "\n".join(lines) + "\n"
with open(".env", "x", encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600)) as out:
    out.write(template)
print("Created .env locally.")
'@ | & $py -
~~~

Keep the database name `verilens`. The [initialization script](infra/postgres/init-dbs.sql) connects to that database to enable pgvector and creates separate LiteLLM and Langfuse databases on the first initialization of the volume.

~~~powershell
docker compose config --quiet
docker compose up -d
docker compose ps
~~~

Wait for all four services to become healthy. The first run downloads images and initializes databases. Repeat `docker compose ps` while services are starting. Compose alone does not start the UI, API or Ollama.

## 5. Connect the gateway and tracing

**LiteLLM** — run this block once after the proxy is healthy. It requests a restricted virtual key from the local proxy and saves it in the ignored file. The master key is for local administration only. The budget is a configured limit, not a payment or a measure of local electricity cost.

~~~powershell
@'
import httpx
from dotenv import dotenv_values, set_key

env = dotenv_values(".env", interpolate=False)
if env.get("AI_GATEWAY_API_KEY") or not env.get("LITELLM_MASTER_KEY"):
    raise SystemExit("Check .env first. No existing key will be replaced.")
body = {
    "models": ["verilens-fast", "verilens-embed", "verilens-primary",
               "verilens-broken-demo", "verilens-broken-nofallback"],
    "max_budget": 5.0, "rpm_limit": 60,
    "metadata": {"team": "alpha", "app": "verilens"}
}
r = httpx.post("http://127.0.0.1:4000/key/generate", json=body,
    headers={"Authorization": "Bearer " + env["LITELLM_MASTER_KEY"]},
    timeout=30, trust_env=False, follow_redirects=False)
r.raise_for_status()
key = r.json()["key"]
if not key.startswith("sk-") or any(c.isspace() for c in key):
    raise SystemExit("Unexpected key format.")
set_key(".env", "AI_GATEWAY_API_KEY", key, quote_mode="never")
print("Saved the local virtual key.")
'@ | & $py -
~~~

**Langfuse** — open [local Langfuse](http://localhost:3000), sign up on this local instance, create an organization if prompted and create a project called VeriLens. In the project settings, open API Keys and create a key pair. Save the secret when it appears.

~~~powershell
notepad .env
~~~

Fill the two existing lines for `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` with the matching values. Use plain values without quotes, spaces or duplicate lines. Save as UTF-8. Close the file before sharing your screen. Never commit it or paste keys into an issue.

## 6. Verify live connectivity and index the sample documents

~~~powershell
& $py -m verilens.config
& $py -m verilens.gateway_smoke --live --protocol openai-chat --model verilens-fast --trace --timeout 120
& $py -m verilens.gateway_smoke --live --protocol openai-chat --model verilens-embed --embed --trace --timeout 120
~~~

The configuration check validates format only. The next two checks actually call the gateway. Look for a successful response, 768 embedding dimensions and new traces in your project. Allow time for the first model load.

The CLI reads database credentials from the process environment. This wrapper loads the local file for one process, indexes the bundled Markdown documents and runs a single document-only query. Run it once on a new database.

~~~powershell
& $py -c "from dotenv import load_dotenv; load_dotenv('.env'); from verilens.cli import main; raise SystemExit(main())" "What media type is used for Server-Sent Events?" --ingest-dir corpus --model verilens-fast --no-web --max-iterations 1
~~~

Look for a nonempty `ingested` list and a report. A single document can yield an unverified answer. The next step enables web corroboration.

## 7. Start the application

**Terminal A** — keep this process running at the repository root.

~~~powershell
.\.venv\Scripts\python.exe -m uvicorn verilens.api:app --host 127.0.0.1 --port 8000
~~~

Open [API health](http://127.0.0.1:8000/api/health). Check the individual PostgreSQL, AI gateway and Langfuse statuses. The [interactive API docs](http://127.0.0.1:8000/docs) list request schemas.

**Terminal B** — open another PowerShell at the repository root.

~~~powershell
Set-Location frontend
npm.cmd ci
npm.cmd run typecheck
npm.cmd run build
npm.cmd run start -- -H 127.0.0.1
~~~

Open [VeriLens](http://localhost:3001). For frontend development use `npm.cmd run dev -- -H 127.0.0.1` instead of the build and start commands. Keep this local demo private.

## 8. Test a real report

1. Open **Document library** and confirm the sample documents are present. You can also upload a small public UTF-8 Markdown or text file (up to 2 MB).
2. Choose **New research**, select live mode, enable web and document search, and start with one round. Ask **How many bits are in one byte?**
3. Watch progress, then inspect **Claims**. Check whether the claim answering the question has two independent supporting origins. A supported background fact alone is insufficient.
4. In **Sources**, inspect a snapshot. Compare the quoted text with the actual claim, including units and qualifiers. Five retrieved URLs can still yield only one supporting origin.
5. Open **Trace & cost** and **Open in Langfuse**. Inspect the planner, parallel search steps, fact checking and synthesis. Check tokens and latency. Missing inference pricing is shown as unavailable.
6. Try **What media type is used for Server-Sent Events?** and **Exactly how many downloads will Python have worldwide in 2035?** For the future count, check that the report avoids inventing a precise figure. Reopen a result from **Research runs** to check persistence.

Live web results vary. An unverified answer means the pipeline did not establish enough evidence. A citation check alone cannot prove the quoted passage answers the question.

## Testing

Run from the repository root in a separate terminal.

~~~powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m ruff format --check --no-cache src tests scripts
& $py -m ruff check --no-cache src tests scripts
.\.venv\Scripts\ty.exe check --error-on-warning src tests scripts
& $py scripts/run_tests.py -q -W error
~~~

**Live recovery check** — the first route deliberately fails. Inspect the attempted models, fallback status and trace for recovery through the fast model. This exercises the gateway client independently of a full research run.

~~~powershell
& $py -m verilens.gateway_smoke --live --protocol openai-chat --model verilens-broken-nofallback --fallback-to verilens-fast --trace
~~~

**Live development evaluation** — start small. Remove `--limit 2` for the full development suite. These paths keep local results separate from historical repository artifacts.

~~~powershell
& $py -m verilens.live_eval_v2 --evaluator v2.2 --excerpt-judge --model verilens-fast --max-iterations 1 --limit 2 --no-resume --checkpoint .venv/review.jsonl --out .venv/review.json
~~~

Read the output file and matching Langfuse trace. Report the evaluator, model, dataset, sample size and pass count together. The Evaluations page may show older saved results.

## Restart and stop

Stop the frontend and API with Ctrl+C in their terminals. At the repository root run `docker compose stop`. Keep the volumes and original local settings. Avoid `docker compose down -v` because it removes stored data.

To resume, start Ollama and Docker Desktop, run `docker compose up -d`, wait for healthy services and restart Terminal A and B from step 7. Reuse the existing frontend build unless the code changed. Do not regenerate keys or re-index unchanged documents on every restart.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| No matching Python distribution | Check Python 3.13 and the package index. Compare pins in pyproject.toml with CI before changing versions. |
| PowerShell blocks npm scripts | Use `npm.cmd` as shown. The Python commands also work without activating the virtual environment. |
| Docker cannot connect | Start Docker Desktop, switch to Linux containers and wait for the server in `docker version`. |
| Service remains unhealthy | Run `docker compose logs --tail 60 postgres litellm langfuse` locally. Redact secrets before sharing logs. Check for occupied ports and old credentials on existing volumes. |
| Proxy healthy but model calls fail | Check `ollama list` and the model names in [gateway routes](infra/litellm/config.yaml). Test `docker compose exec litellm python3 -c "import urllib.request; print(urllib.request.urlopen('http://host.docker.internal:11434/api/tags', timeout=5).status)"`. Expect 200. Check host networking and firewall permissions without exposing Ollama publicly. |
| 401 or 403 | Check the virtual key, allowed model routes and project key pair. Restart FastAPI after editing local settings. Shell variables override file values. |
| Health succeeds but no traces appear | Confirm both Langfuse keys belong to the open project. Repeat the traced smoke test and inspect local export warnings. |
| No documents or web sources | Check ingestion output and library contents. Inspect search events for provider errors, rate limits or filtered passages. |
| Frontend has no production build | Run the build in the frontend directory before start, or use dev mode. |

## Architecture and verdicts

FastAPI records the research run in PostgreSQL and streams progress to Next.js using Server-Sent Events. LangGraph coordinates the planner and parallel web and pgvector retrievers. The fact-checker extracts atomic claims, checks quotations and groups shared origins. Weak claims can trigger another targeted search within the configured limits. The synthesizer assembles the report and preserves unresolved claims for inspection.

- **Supported** requires corroborating evidence from at least two independent origins under the verdict rules.
- **Disputed** indicates conflicting or contrary evidence under those rules.
- **Unverified** means the evidence did not meet the threshold. The evidence score is a heuristic, not a probability.

Chat and embedding requests go through LiteLLM to host Ollama. Langfuse records agent spans and model calls. Public search and local document snapshots are separate from model inference. Use non-sensitive data even when models run locally.

## Documentation & Evidence

- [Implementation progress](docs/implementation-progress.md)
- [Evaluation rubric tracker](docs/evaluation-rubric.md)
- [Demo playbook & failure recovery](docs/demo-playbook.md)
- [Architecture notes](docs/architecture.md)
- Acceptance reports: [0.2](docs/acceptance/0.2.md) · [0.3](docs/acceptance/0.3.md) · [1.1](docs/acceptance/1.1.md) · [1.2](docs/acceptance/1.2.md) · [Milestone A](docs/acceptance/milestone-a.md) · [Milestone B](docs/acceptance/milestone-b.md) · [Milestone C](docs/acceptance/milestone-c.md) · [Milestone D](docs/acceptance/milestone-d.md)

## Security & Ignored Local Files

`.env`, `AGENTS.md`, `docs/references/`, `*.pdf`, `data/`, `snapshots/`, `traces/`, `.venv/`, `node_modules/`, and `.next/` are git-ignored. Never commit credentials or real PII.

