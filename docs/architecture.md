# VeriLens architecture

## Current package

Python 3.13 runs the editable package from `src/verilens/`. The package
initializer has no side effects. Importing it requires no credentials and
starts no services. The build configuration lives in `pyproject.toml`.

The `src/` layout keeps the package separate from repository files. The
installation test runs Python from a temporary directory with the working
directory and user packages excluded. That makes a missing installation
visible even when tests start in the project root.

## Configuration boundary

`load_settings()` in `src/verilens/config.py` reads an optional UTF-8
`.env` from the working directory and overlays the five known process
variables. Use `load_settings(None)` for environment-only deployments.
Tests can pass an explicit mapping via `environ=` to avoid real credentials.

The loader returns immutable `Settings` or raises `ConfigurationError`.
The CLI reports invalid field names only. Keys use Pydantic SecretStr and
are excluded from representations and model dumps. Never log raw input,
validation exceptions, or unwrapped keys. Future clients should unwrap only
their own credentials when creating authenticated requests. URL validation
does not establish endpoint trust, reachability, or authorization.

## Planned research workflow

The first usable research interface will be a Python CLI. It will pass a
question to a planner. LangGraph will run web and document searches in
parallel and merge their evidence before fact-checking. Both search paths
will return passages with stable identifiers and snapshot references.

The fact-checker will assess claims against independent evidence origins.
Deterministic limits on retries, time, and cost will bound follow-up searches.
The report will cite supported claims and retain disputed and unverified
claims in the full ledger.

Every future model and embedding request must use the AI Gateway. Langfuse
will record research runs, agent spans, tool calls, and model generations.
Feature 1.1 provides validated redacted settings (`src/verilens/config.py`),
and Feature 1.2 adds a one-attempt OpenAI-compatible gateway adapter
(`src/verilens/gateway.py`) with a local fixture probe
(`src/verilens/gateway_smoke.py`). Live gateway routing, retries, fallbacks,
and Langfuse tracing are next in Milestone A (using a zero-cost local LiteLLM
Proxy + Ollama + self-hosted Langfuse stack, since no fellowship gateway is
provided).
