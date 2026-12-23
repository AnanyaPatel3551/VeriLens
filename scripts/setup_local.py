"""Safe local bootstrap helper for VeriLens (Python standard library only).

Never overwrites an existing .env file, never prints secret values, never installs
software globally, never downloads models, and never modifies Docker volumes.
"""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

REQUIRED_MODELS = ("llama3.2:3b", "nomic-embed-text")


def _tool_version(cmd: list[str]) -> str | None:
    exe = shutil.which(cmd[0])
    if exe is None:
        return None
    try:
        proc = subprocess.run(
            [exe, *cmd[1:]],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = (proc.stdout or proc.stderr or "").strip().splitlines()
    return out[0] if proc.returncode == 0 and out else None


def check_prerequisites() -> tuple[int, list[str]]:
    """Inspect local toolchain without making any changes."""
    lines: list[str] = []
    errors = 0

    py_ok = (3, 13) <= sys.version_info[:2] < (3, 14)
    py_ver = (
        f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    )
    if py_ok:
        lines.append(f"[PASS] Python {py_ver} (supported >=3.13,<3.14)")
    else:
        lines.append(f"[FAIL] Python {py_ver} (VeriLens requires >=3.13,<3.14)")
        errors += 1

    for label, cmd, required in (
        ("Git", ["git", "--version"], True),
        ("Docker", ["docker", "compose", "version"], False),
        ("Node.js", ["node", "--version"], False),
        ("npm", ["npm.cmd" if os.name == "nt" else "npm", "--version"], False),
        ("Ollama", ["ollama", "--version"], False),
    ):
        ver = _tool_version(cmd)
        if ver:
            lines.append(f"[PASS] {label}: {ver}")
        elif required:
            lines.append(f"[FAIL] {label}: not found on PATH")
            errors += 1
        else:
            lines.append(
                f"[WARN] {label}: not found on PATH (required for full live stack)"
            )

    ollama_list = shutil.which("ollama")
    if ollama_list is not None:
        try:
            proc = subprocess.run(
                [ollama_list, "list"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            listing = proc.stdout.lower() if proc.returncode == 0 else ""
            for model in REQUIRED_MODELS:
                if model in listing:
                    lines.append(f"[PASS] Ollama model present: {model}")
                else:
                    lines.append(
                        f"[WARN] Ollama model missing: {model} (run: ollama pull {model})"
                    )
        except (OSError, subprocess.TimeoutExpired):
            lines.append("[WARN] Could not query `ollama list` (is Ollama running?)")

    return errors, lines


def create_env_if_missing(template_path: Path, env_path: Path) -> str:
    """Create .env from template with random bootstrap secrets if it does not exist.

    Returns one of: 'exists', 'created', 'missing_template'. Never prints secret values.
    """
    if env_path.exists():
        return "exists"
    if not template_path.is_file():
        return "missing_template"

    generated = {
        "POSTGRES_USER": "verilens",
        "POSTGRES_DB": "verilens",
        "POSTGRES_PASSWORD": secrets.token_hex(24),
        "POSTGRES_PORT": "5433",
        "REDIS_PORT": "6380",
        "LITELLM_MASTER_KEY": "sk-" + secrets.token_hex(32),
        "LITELLM_SALT_KEY": secrets.token_hex(32),
        "LANGFUSE_NEXTAUTH_SECRET": secrets.token_hex(32),
        "LANGFUSE_SALT": secrets.token_hex(32),
        "LANGFUSE_BASE_URL": "http://localhost:3000",
        "AI_GATEWAY_BASE_URL": "http://127.0.0.1:4000/v1",
        "AI_GATEWAY_MODEL": "verilens-fast",
        "AI_GATEWAY_FAST_MODEL": "verilens-fast",
        "AI_GATEWAY_EMBED_MODEL": "verilens-embed",
    }

    output_lines: list[str] = []
    seen: set[str] = set()
    for raw in template_path.read_text(encoding="utf-8").splitlines():
        key, sep, val = raw.partition("=")
        k = key.strip()
        if sep and k in generated and not val.strip():
            output_lines.append(f"{k}={generated[k]}")
            seen.add(k)
        else:
            output_lines.append(raw)
    for k, v in generated.items():
        if k not in seen:
            output_lines.append(f"{k}={v}")

    content = "\n".join(output_lines) + "\n"

    def _opener(path: str, flags: int) -> int:
        return os.open(path, flags, 0o600)

    with open(env_path, "x", encoding="utf-8", opener=_opener) as handle:
        handle.write(content)
    return "created"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check VeriLens prerequisites and optionally bootstrap .env safely."
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Inspect prerequisites without creating .env.",
    )
    parser.add_argument(
        "--template", type=Path, default=Path(".env.example"), help="Template path."
    )
    parser.add_argument(
        "--env-file", type=Path, default=Path(".env"), help="Target .env path."
    )
    args = parser.parse_args(argv)

    errors, lines = check_prerequisites()
    for line in lines:
        print(line)

    if args.check_only:
        print(
            "[PASS] Check-only mode complete."
            if errors == 0
            else "[FAIL] Missing required prerequisites."
        )
        return 0 if errors == 0 else 1

    status = create_env_if_missing(args.template, args.env_file)
    if status == "created":
        print(
            f"[PASS] Created {args.env_file} with random local bootstrap secrets (values not printed)."
        )
        print(
            "Next: run `docker compose up -d`, generate AI_GATEWAY_API_KEY virtual key, "
            "create a local Langfuse project, and populate LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY."
        )
    elif status == "exists":
        print(
            f"[PASS] Existing {args.env_file} preserved (no values read, modified, or printed)."
        )
    else:
        print(f"[FAIL] Template file not found: {args.template}", file=sys.stderr)
        return 2

    return 0 if errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
