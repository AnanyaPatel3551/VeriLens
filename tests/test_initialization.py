"""Offline checks for the editable development installation."""

import subprocess
import sys
import tempfile
import tomllib
import unittest
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class InitializationTests(unittest.TestCase):
    def test_installed_metadata_matches_project(self) -> None:
        with (ROOT / "pyproject.toml").open("rb") as config:
            project = tomllib.load(config)["project"]
        installed = metadata.metadata("verilens")
        self.assertEqual(installed["Name"], project["name"])
        self.assertEqual(installed["Version"], project["version"])

    def test_import_requires_installation_and_recovers(self) -> None:
        # -I excludes the current directory, PYTHONPATH and user site packages.
        # -S also skips the environment's installed packages for one process.
        command = "import verilens; print(verilens.__file__)"
        with tempfile.TemporaryDirectory() as outside_project:
            missing = subprocess.run(
                [sys.executable, "-I", "-S", "-c", command],
                cwd=outside_project,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("No module named 'verilens'", missing.stderr)
            recovered = subprocess.check_output(
                [sys.executable, "-I", "-c", command], cwd=outside_project, text=True
            )
        expected = ROOT / "src/verilens/__init__.py"
        self.assertEqual(Path(recovered.strip()).resolve(), expected)

    def test_environment_template_has_only_empty_values(self) -> None:
        template = (ROOT / ".env.example").read_text(encoding="utf-8")
        names = set()
        for line in template.splitlines():
            setting = line.strip()
            if not setting or setting.startswith("#"):
                continue
            # Avoid echoing a potential secret on failure.
            name, separator, value = setting.partition("=")
            self.assertTrue(name.isidentifier() and separator == "=" and not value)
            names.add(name)
        self.assertTrue({"AI_GATEWAY_API_KEY", "LANGFUSE_SECRET_KEY"} <= names)

    def test_private_paths_are_ignored(self) -> None:
        for path in (
            ".env",
            ".env.local",
            "app/.env.production",
            ".venv/Scripts/python.exe",
            "credentials.json",
            "secrets/service.key",
            "docs/references/VeriLens_Research_Reference.pdf",
            "private.PDF",
            "data/private.txt",
            "traces/export.json",
        ):
            with self.subTest(path=path):
                result = subprocess.run(
                    ["git", "check-ignore", "-q", path], cwd=ROOT, check=False
                )
                self.assertEqual(result.returncode, 0)

    def test_public_setup_files_are_visible_to_git(self) -> None:
        for path in (".env.example", "pyproject.toml", "src/verilens/__init__.py"):
            with self.subTest(path=path):
                result = subprocess.run(
                    ["git", "check-ignore", "-q", "--no-index", path],
                    cwd=ROOT,
                    check=False,
                )
                self.assertEqual(result.returncode, 1)
