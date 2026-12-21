# VeriLens

Team Alpha is building a research and fact-checking pipeline for the AI FDE
Fellowship. The current package supports installation and environment checks.
Research agents, external integrations, and the CLI are planned for later phases.

## Set up with Git Bash on Windows

Start in the repository root. Use Python 3.13. The initial setup was tested
with 3.13.1. The supported range in `pyproject.toml` is limited to this minor
series until we test other versions.

Create the environment only if it is missing.

```bash
test -d .venv || py -3.13 -m venv .venv
source .venv/Scripts/activate
python -c "import sys; print(sys.executable, sys.prefix != sys.base_prefix)"
python -m pip install -e .
```

The interpreter path should end in `.venv\Scripts\python.exe` and print
`True`. Each new terminal needs the activation command. An editable install
points Python at `src/verilens/` so source edits take effect without a new
install. Reinstall after changing package metadata.

The build uses an exact setuptools version for reproducibility. Pip needs
access to that build wheel through a package index or a local wheel directory.
There are no runtime dependencies. Docker, Node.js and API keys are unnecessary
for these checks.

## Verify the installation

```bash
python -I -c "import verilens; print(verilens.__file__)"
python -m pip check
python -m unittest discover -s tests -v
```

Expect the local package path, no broken requirements, and a passing suite.
The [Feature 0.2 acceptance notes](docs/acceptance/0.2.md) include the
failure and recovery checks.

See the [architecture notes](docs/architecture.md) for the package layout
and the planned research workflow.

## Configuration and private files

`.env.example` lists proposed settings with empty values. No component reads
them yet. When configuration is introduced, keep real values in an ignored
local `.env` or a secret store. Never enter credentials into the template,
terminal history, or test output.

The local project instructions in `AGENTS.md` are excluded from this public
repository. Keep private inputs under `data/`, reference materials under
`docs/references/`, and local exports under `snapshots/` or `traces/`.
These directories and PDF files are ignored. Ignore rules match names and
paths. Review changes for sensitive content before staging anything.
