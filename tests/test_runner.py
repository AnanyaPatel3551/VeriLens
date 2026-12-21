"""Exercise the launcher with unusable shared pytest paths."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("exit_code", [0, 1])
def test_isolated_run(tmp_path: Path, exit_code: int) -> None:
    # A regular file safely simulates a path that cannot hold directories.
    blocked = tmp_path / "blocked"
    blocked.write_text("preserve", encoding="utf-8")
    probe = tmp_path / "test_probe.py"
    probe.write_text(
        "from pathlib import Path\n"
        "def test_probe(tmp_path, pytestconfig):\n"
        "    root = tmp_path.parent.parent\n"
        "    assert root.name.startswith('.pytest-run-')\n"
        "    assert pytestconfig.getini('cache_dir') == str(root / 'cache')\n"
        "    pytestconfig.cache.set('probe/value', 1)\n"
        "    Path(__file__).with_suffix('.txt').write_text(str(root), encoding='utf-8')\n"
        f"    assert {exit_code} == 0\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "scripts/run_tests.py", "-q", "-W", "error", str(probe)],
        cwd=ROOT,
        env=dict(os.environ, PYTEST_DEBUG_TEMPROOT=str(blocked)),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == exit_code, result.stdout + result.stderr
    run = Path(probe.with_suffix(".txt").read_text(encoding="utf-8"))
    assert run.parent == ROOT
    assert not run.exists()
    assert blocked.read_text(encoding="utf-8") == "preserve"
