"""Offline configuration checks using synthetic credentials only."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from verilens.config import ConfigurationError, load_settings

VALID = {
    "AI_GATEWAY_BASE_URL": "https://gateway.example.invalid/v1",
    "AI_GATEWAY_API_KEY": "synthetic-gateway",
    "LANGFUSE_BASE_URL": "http://localhost:3000",
    "LANGFUSE_PUBLIC_KEY": "synthetic-public",
    "LANGFUSE_SECRET_KEY": "synthetic-secret",
}


def test_immutable_and_redacted() -> None:
    settings = load_settings(None, environ=VALID)
    assert settings.ai_gateway_base_url.path == "/v1"
    assert settings.langfuse_base_url.port == 3000
    for output in (repr(settings), str(settings), settings.model_dump_json()):
        assert "synthetic-" not in output
    assert set(settings.model_dump()) == {"ai_gateway_base_url", "langfuse_base_url"}
    for field in type(settings).model_fields:
        with pytest.raises(ValidationError, match="frozen_instance"):
            setattr(settings, field, getattr(settings, field))


@pytest.mark.parametrize("name", VALID)
def test_each_setting_is_required(name: str) -> None:
    incomplete = VALID.copy()
    del incomplete[name]
    with pytest.raises(ConfigurationError) as error:
        load_settings(None, environ=incomplete)
    assert str(error.value) == f"Missing or invalid settings: {name}"
    assert error.value.__context__ is None


@pytest.mark.parametrize(
    "url",
    [
        "not-a-url",
        "https:example.com",
        "https:///example.com",
        "https://host.invalid/a b",
        "ftp://host.invalid",
        "http://localhost.example.invalid",
        "https://synthetic-user:synthetic-password@example.invalid",
        "https://host.invalid/?key=synthetic-query",
        "https://host.invalid/#synthetic-fragment",
    ],
)
def test_reject_unsafe_or_malformed_endpoints(url: str) -> None:
    with pytest.raises(ConfigurationError) as error:
        load_settings(None, environ={**VALID, "LANGFUSE_BASE_URL": url})
    assert str(error.value) == "Missing or invalid settings: LANGFUSE_BASE_URL"


@pytest.mark.parametrize("value", ["", "   ", "synthetic-\nkey", "synthetic key"])
def test_invalid_key_is_never_echoed(value: str) -> None:
    with pytest.raises(ConfigurationError) as error:
        load_settings(None, environ={**VALID, "LANGFUSE_SECRET_KEY": value})
    assert str(error.value) == "Missing or invalid settings: LANGFUSE_SECRET_KEY"


def test_file_precedence_and_isolation(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text(
        "AI_GATEWAY_API_KEY=synthetic-file\nLANGFUSE_SECRET_KEY='synthetic-${HOME}'\n",
        encoding="utf-8-sig",
    )
    source = VALID.copy()
    del source["LANGFUSE_SECRET_KEY"]
    before = dict(os.environ)
    settings = load_settings(path, environ=source)
    assert settings.ai_gateway_api_key.get_secret_value() == "synthetic-gateway"
    assert settings.langfuse_secret_key.get_secret_value() == "synthetic-${HOME}"
    assert dict(os.environ) == before
    with pytest.raises(ConfigurationError, match="AI_GATEWAY_API_KEY"):
        load_settings(path, environ={**source, "AI_GATEWAY_API_KEY": ""})


def test_unreadable_file(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_bytes(b"\xffsynthetic-secret")
    with pytest.raises(ConfigurationError, match="UTF-8") as error:
        load_settings(path, environ={})
    assert "synthetic" not in str(error.value)


def test_cli_missing_then_recover(tmp_path: Path) -> None:
    def run(overrides: dict[str, str]) -> subprocess.CompletedProcess[str]:
        clean = {k: v for k, v in os.environ.items() if k.upper() not in VALID}
        return subprocess.run(
            [sys.executable, "-m", "verilens.config"],
            env={**clean, **overrides},
            cwd=tmp_path,
            text=True,
            capture_output=True,
            check=False,
        )

    missing = run({})
    assert missing.returncode == 2
    assert all(name in missing.stderr for name in VALID)
    invalid = run(
        {**VALID, "AI_GATEWAY_BASE_URL": "https://synthetic-user@bad.invalid"}
    )
    assert invalid.returncode == 2
    assert "synthetic" not in invalid.stderr + invalid.stdout
    assert "Traceback" not in invalid.stderr
    (tmp_path / ".env").write_text(
        "\n".join(f"{key}={value}" for key, value in VALID.items()), encoding="utf-8"
    )
    recovered = run({})
    assert recovered.returncode == 0
    assert recovered.stdout.strip() == "Configuration valid. No network requests made."
    assert not recovered.stderr
