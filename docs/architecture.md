# VeriLens architecture

## Current package

Python 3.13 runs the editable package from `src/verilens/`. The package
initializer has no side effects. Importing it requires no credentials and
starts no services. The build configuration lives in `pyproject.toml`.

The `src/` layout keeps the package separate from repository files. The
installation test runs Python from a temporary directory with the working
directory and user packages excluded. That makes a missing installation
visible even when tests start in the project root.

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
No gateway or tracing integration is configured in Feature 0.2.
