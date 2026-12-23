"""Live service health check for VeriLens (Python standard library only).

Checks FastAPI, LiteLLM, Langfuse, Ollama models, and document library readiness.
Never reads or prints credentials.
"""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request

REQUIRED_OLLAMA_MODELS = ("llama3.2:3b", "nomic-embed-text")


def _get_json(url: str, timeout: float = 3.0) -> tuple[bool, object, str]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            if resp.status != 200:
                return False, None, f"HTTP {resp.status}"
            try:
                return True, json.loads(body), "HTTP 200"
            except ValueError:
                return True, body, "HTTP 200"
    except urllib.error.HTTPError as exc:
        return False, None, f"HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return False, None, f"{type(exc).__name__}"


def evaluate_health_payload(
    *,
    api_health: tuple[bool, object, str],
    litellm_health: tuple[bool, object, str],
    langfuse_health: tuple[bool, object, str],
    ollama_tags: tuple[bool, object, str],
    docs_payload: tuple[bool, object, str],
) -> tuple[int, list[str]]:
    """Evaluate endpoint responses into readable PASS/WARN/FAIL lines and exit code."""
    lines: list[str] = []
    failures = 0

    ok, data, note = api_health
    if ok and isinstance(data, dict):
        services = data.get("services") or {}
        if all(
            services.get(k) == "healthy" for k in ("postgres", "ai_gateway", "langfuse")
        ):
            lines.append("[PASS] FastAPI /api/health: all core services healthy")
        else:
            lines.append(f"[FAIL] FastAPI /api/health degraded: services={services}")
            failures += 1
    else:
        lines.append(f"[FAIL] FastAPI /api/health unreachable ({note})")
        failures += 1

    for label, res in (
        ("LiteLLM /health/liveliness", litellm_health),
        ("Langfuse /api/public/health", langfuse_health),
    ):
        ok, _, note = res
        if ok:
            lines.append(f"[PASS] {label}: {note}")
        else:
            lines.append(f"[FAIL] {label}: {note}")
            failures += 1

    ok, data, note = ollama_tags
    if ok and isinstance(data, dict):
        names = [
            str(m.get("name", "")).lower()
            for m in (data.get("models") or [])
            if isinstance(m, dict)
        ]
        missing = [m for m in REQUIRED_OLLAMA_MODELS if not any(m in n for n in names)]
        if not missing:
            lines.append(
                f"[PASS] Ollama /api/tags: required models present ({', '.join(REQUIRED_OLLAMA_MODELS)})"
            )
        else:
            lines.append(
                f"[WARN] Ollama /api/tags missing model(s): {', '.join(missing)}"
            )
    else:
        lines.append(f"[FAIL] Ollama /api/tags unreachable ({note})")
        failures += 1

    ok, data, note = docs_payload
    if ok and isinstance(data, dict) and data.get("available"):
        count = len(data.get("documents") or [])
        if count > 0:
            lines.append(f"[PASS] Document library: {count} document(s) indexed")
        else:
            lines.append(
                "[WARN] Document library: 0 documents indexed (run CLI with --ingest-dir corpus)"
            )
    else:
        lines.append(f"[WARN] Document library check unavailable ({note})")

    return (0 if failures == 0 else 1), lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check running VeriLens local services."
    )
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--litellm-url", default="http://127.0.0.1:4000")
    parser.add_argument("--langfuse-url", default="http://localhost:3000")
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--timeout", type=float, default=3.0)
    args = parser.parse_args(argv)

    code, lines = evaluate_health_payload(
        api_health=_get_json(f"{args.api_url.rstrip('/')}/api/health", args.timeout),
        litellm_health=_get_json(
            f"{args.litellm_url.rstrip('/')}/health/liveliness", args.timeout
        ),
        langfuse_health=_get_json(
            f"{args.langfuse_url.rstrip('/')}/api/public/health", args.timeout
        ),
        ollama_tags=_get_json(f"{args.ollama_url.rstrip('/')}/api/tags", args.timeout),
        docs_payload=_get_json(
            f"{args.api_url.rstrip('/')}/api/documents", args.timeout
        ),
    )
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
