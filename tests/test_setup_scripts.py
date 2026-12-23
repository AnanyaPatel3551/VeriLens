"""Unit tests for scripts/setup_local.py and scripts/check_setup.py."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.check_setup import evaluate_health_payload
from scripts.setup_local import create_env_if_missing


class SetupScriptTests(unittest.TestCase):
    def test_create_env_fills_template_and_preserves_existing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = root / ".env.example"
            env = root / ".env"
            tpl.write_text(
                "AI_GATEWAY_BASE_URL=\n"
                "AI_GATEWAY_API_KEY=\n"
                "POSTGRES_PASSWORD=\n"
                "LITELLM_MASTER_KEY=\n",
                encoding="utf-8",
            )
            self.assertEqual(create_env_if_missing(tpl, env), "created")
            text = env.read_text(encoding="utf-8")
            self.assertIn("AI_GATEWAY_BASE_URL=http://127.0.0.1:4000/v1", text)
            self.assertIn("LITELLM_MASTER_KEY=sk-", text)
            # Never overwrite an existing .env file.
            sentinel = "CUSTOM_EXISTING=keep-me\n"
            env.write_text(sentinel, encoding="utf-8")
            self.assertEqual(create_env_if_missing(tpl, env), "exists")
            self.assertEqual(env.read_text(encoding="utf-8"), sentinel)

    def test_missing_template_returns_explicit_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(
                create_env_if_missing(root / "missing.env", root / ".env"),
                "missing_template",
            )


class HealthCheckScriptTests(unittest.TestCase):
    def test_all_healthy_returns_zero(self) -> None:
        code, lines = evaluate_health_payload(
            api_health=(
                True,
                {
                    "services": {
                        "postgres": "healthy",
                        "ai_gateway": "healthy",
                        "langfuse": "healthy",
                    }
                },
                "HTTP 200",
            ),
            litellm_health=(True, "I'm alive!", "HTTP 200"),
            langfuse_health=(True, {"status": "OK"}, "HTTP 200"),
            ollama_tags=(
                True,
                {
                    "models": [
                        {"name": "llama3.2:3b"},
                        {"name": "nomic-embed-text:latest"},
                    ]
                },
                "HTTP 200",
            ),
            docs_payload=(True, {"available": True, "documents": [1, 2]}, "HTTP 200"),
        )
        self.assertEqual(code, 0)
        self.assertTrue(all(line.startswith("[PASS]") for line in lines))

    def test_degraded_api_returns_nonzero(self) -> None:
        code, lines = evaluate_health_payload(
            api_health=(
                True,
                {
                    "services": {
                        "postgres": "unavailable",
                        "ai_gateway": "healthy",
                        "langfuse": "healthy",
                    }
                },
                "HTTP 200",
            ),
            litellm_health=(True, "I'm alive!", "HTTP 200"),
            langfuse_health=(True, {"status": "OK"}, "HTTP 200"),
            ollama_tags=(False, None, "URLError"),
            docs_payload=(True, {"available": True, "documents": []}, "HTTP 200"),
        )
        self.assertEqual(code, 1)
        self.assertTrue(any("[FAIL]" in line for line in lines))
        self.assertTrue(any("[WARN]" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
