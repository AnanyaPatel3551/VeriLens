"""Run pytest with isolated scratch space under the project root."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    """Forward pytest arguments and its exit status without sharing writable paths."""
    with TemporaryDirectory(dir=ROOT, prefix=".pytest-run-") as directory:
        run = Path(directory)
        # Pytest may clear its base directory. Only use a new, disposable child.
        command = [
            sys.executable,
            "-m",
            "pytest",
            *sys.argv[1:],
            f"--basetemp={run / 'tmp'}",
            "-o",
            f"cache_dir={run / 'cache'}",
        ]
        env = dict(os.environ, TMPDIR=directory, TMP=directory, TEMP=directory)
        return subprocess.run(command, cwd=ROOT, env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
