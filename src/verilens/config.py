"""Validate local configuration without contacting the configured services."""

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from dotenv import dotenv_values
from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
)


class ConfigurationError(ValueError):
    """Safe configuration diagnostic suitable for the CLI."""


class Settings(BaseModel):
    """Immutable settings shared by the gateway and tracing integrations."""

    model_config = ConfigDict(
        alias_generator=str.upper, frozen=True, hide_input_in_errors=True
    )

    ai_gateway_base_url: AnyHttpUrl
    ai_gateway_api_key: SecretStr = Field(repr=False, exclude=True)
    langfuse_base_url: AnyHttpUrl
    langfuse_public_key: SecretStr = Field(repr=False, exclude=True)
    langfuse_secret_key: SecretStr = Field(repr=False, exclude=True)

    @field_validator("ai_gateway_api_key", "langfuse_public_key", "langfuse_secret_key")
    @classmethod
    def _check_key(cls, key: SecretStr) -> SecretStr:
        value = key.get_secret_value()
        if not value or not value.isprintable() or any(c.isspace() for c in value):
            raise ValueError("Expected a nonempty key without whitespace")
        return key

    @field_validator("ai_gateway_base_url", "langfuse_base_url", mode="before")
    @classmethod
    def _check_url_syntax(cls, value: object) -> object:
        if isinstance(value, str):
            _, _, address = value.partition("://")
            if (
                not address
                or address.startswith("/")
                or "\\" in value
                or any(c.isspace() for c in value)
            ):
                raise ValueError("Expected a complete base URL")
        return value

    @field_validator("ai_gateway_base_url", "langfuse_base_url")
    @classmethod
    def _check_endpoint(cls, url: AnyHttpUrl) -> AnyHttpUrl:
        if any(
            part is not None
            for part in (url.username, url.password, url.query, url.fragment)
        ):
            raise ValueError("Use a base URL without credentials, query or fragment")
        if url.scheme != "https" and url.host not in {
            "localhost",
            "127.0.0.1",
            "[::1]",
        }:
            raise ValueError("Use HTTPS outside loopback")
        return url


def load_settings(
    env_file: Path | None = Path(".env"), *, environ: Mapping[str, str] | None = None
) -> Settings:
    """Load known variables, preferring the environment, without mutating it.

    Pass env_file=None to disable local files. Passing environ replaces the
    process environment for this call, including when it is empty.
    """
    source = os.environ if environ is None else environ
    values: dict[str, str | None] = {}
    if env_file is not None:
        try:
            with env_file.open(encoding="utf-8-sig") as stream:
                values.update(dotenv_values(stream=stream, interpolate=False))
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError):
            raise ConfigurationError(
                "Cannot read configuration file as UTF-8"
            ) from None

    names = [field.upper() for field in Settings.model_fields]
    values.update({name: source[name] for name in names if name in source})
    try:
        return Settings.model_validate(values)
    except ValidationError as exc:
        # Only field names cross the error boundary, never the input or context.
        invalid = sorted({str(e["loc"][0]) for e in exc.errors(include_input=False)})
        message = "Missing or invalid settings: " + ", ".join(invalid)
    raise ConfigurationError(message)


def main() -> int:
    """Check local configuration shape and return a shell exit status."""
    try:
        load_settings()
    except ConfigurationError as exc:
        print(exc, file=sys.stderr)
        return 2
    print("Configuration valid. No network requests made.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
