# VeriLens

Team Alpha is building a research and fact-checking pipeline for the AI FDE
Fellowship. The current package validates configuration locally and provides a
one-attempt OpenAI-compatible AI Gateway adapter with fixture checks. Live
gateway routing, Langfuse tracing, research agents, and the research CLI are
planned in the upcoming milestones.

## Set up with Git Bash on Windows

Start in the repository root. Use Python 3.13. The initial setup was tested
with 3.13.1. The supported range in `pyproject.toml` is limited to this minor
series until we test other versions.

Create the environment only if it is missing.

```bash
test -d .venv || py -3.13 -m venv .venv
source .venv/Scripts/activate
python -c "import sys; print(sys.executable, sys.prefix != sys.base_prefix)"
python -m pip install -e . -r requirements-dev.txt
```

The interpreter path should end in `.venv\Scripts\python.exe` and print
`True`. Each new terminal needs the activation command. An editable install
points Python at `src/verilens/` so source edits take effect without a new
install. Reinstall after changing package metadata.

The build uses an exact setuptools version for reproducibility. Pip needs
access to the packages through a package index or local wheels. The package
uses pinned Pydantic for validation, python-dotenv for local file parsing,
and HTTPX for the OpenAI-compatible gateway adapter. Development tools are
pinned separately so they can be omitted from an application install. Docker,
Node.js and API keys are unnecessary for the offline checks.

## Verify the installation

```bash
python -I -c "import verilens; print(verilens.__file__)"
python -m pip check
python -m ruff format --check --no-cache src tests scripts
python -m ruff check --no-cache src tests scripts
ty check --error-on-warning src tests scripts
python scripts/run_tests.py -q
```

Expect the local package path, no broken requirements and exit 0 for each
check. Use `python -m ruff format --no-cache src tests scripts` to apply
formatting locally.
The [CI workflow](.github/workflows/ci.yml) runs the checks on pull requests
and pushes to main. The test suite uses local inputs. A passing suite does
not establish live integration or research quality.

Use `python scripts/run_tests.py` in place of direct pytest invocations.
It forwards pytest arguments, uses the active Python interpreter, and removes
its unique temporary and cache directories on exit. This avoids conflicts
when Windows users share a checkout with different directory owners. Each run
starts with an empty cache, so select a failing test by name instead of using
`--last-failed`. Leave any existing cache and system temporary directories
alone.

Ruff 0.16.9 handles lint and formatting. The extra import, bug and subprocess
rules catch unsorted imports, common mistakes and unchecked subprocess exit
behavior. The ty 1.5.0 type checker targets Python 3.13. Pytest 9.2.0 discovers
the original unittest cases and the new dataset tests. Pin changes should be
reviewed against both the local suite and CI.

## Project status

- [Implementation progress](docs/implementation-progress.md)
- [Evaluation rubric](docs/evaluation-rubric.md)
- [Evaluation inputs and review policy](evals/README.md)
- [Initialization acceptance](docs/acceptance/0.2.md)
- [Engineering standards acceptance](docs/acceptance/0.3.md)
- [Configuration acceptance](docs/acceptance/1.1.md)
- [Gateway client contract and acceptance](docs/acceptance/1.2.md)

See the [architecture notes](docs/architecture.md) for the package layout
and the planned research workflow.

## Configuration and private files

Run `python -m verilens.config` from the project root to validate the five
settings below. It exits 0 on valid input or 2 for configuration errors.
It does not contact either service. Tests use synthetic settings.

| Variable | Required value |
| --- | --- |
| `AI_GATEWAY_BASE_URL` | Assigned gateway endpoint, including any required path |
| `AI_GATEWAY_API_KEY` | Gateway-issued virtual key |
| `LANGFUSE_BASE_URL` | Base URL for the assigned Langfuse instance |
| `LANGFUSE_PUBLIC_KEY` | Public key for the Langfuse project |
| `LANGFUSE_SECRET_KEY` | Matching secret key for the same project |

Once credentials are available, run `git check-ignore .env` and expect
`.env`. Run `cp -n .env.example .env` in Git Bash, then edit the local file
in VS Code. Leave the tracked template blank. Never paste real credentials
into commands, logs or chat. For deployments inject variables from a secret
store. Environment values take precedence even when empty. Variable expansion
in the file is disabled. Keys must be nonempty and contain no whitespace.
Use HTTPS, except for local HTTP on localhost, 127.0.0.1 or [::1]. Keep
credentials, query strings and fragments out of base URLs.

The local project instructions in `AGENTS.md` are excluded from this public
repository. Keep private inputs under `data/`, reference materials under
`docs/references/`, and local exports under `snapshots/` or `traces/`.
These directories and PDF files are ignored. Ignore rules match names and
paths. Review changes for sensitive content before staging anything.
