"""One-attempt, OpenAI-compatible gateway adapter. No direct provider routes."""

import asyncio
import json
import logging
import re
import time
from typing import Literal
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from verilens.config import Settings

logger = logging.getLogger(__name__)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class Message(Contract):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=100_000, repr=False)


class GatewayRequest(Contract):
    model: str = Field(min_length=1, max_length=200, pattern=r"^\S+$")
    messages: tuple[Message, ...] = Field(min_length=1, max_length=50, repr=False)
    project: str = Field(default="verilens", pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    agent: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    max_completion_tokens: int = Field(default=512, ge=1, le=32768, strict=True)


class Usage(Contract):
    prompt_tokens: int | None = Field(default=None, ge=0, strict=True)
    completion_tokens: int | None = Field(default=None, ge=0, strict=True)
    total_tokens: int | None = Field(default=None, ge=0, strict=True)


class GatewayResult(Contract):
    request_id: str
    gateway_request_id: str | None
    requested_model: str
    reported_model: str
    project: str
    agent: str
    text: str = Field(repr=False)
    usage: Usage
    cost_usd: float | None = None
    latency_seconds: float
    structured: BaseModel | None = Field(default=None, repr=False)


class GatewayError(Exception):
    """Safe error metadata. Raw HTTP errors and bodies are deliberately omitted."""

    def __init__(self, code: str, request_id: str, retryable: bool = False) -> None:
        self.code = code
        self.request_id = request_id
        self.retryable = retryable
        super().__init__(f"Gateway request failed ({code}), request_id={request_id}")


class OpenAICompatibleGateway:
    """Own the HTTP client and close it with an async context manager.

    Base URL must be the gateway's API prefix, e.g. its documented /v1 path.
    Selecting this adapter explicitly declares the expected wire protocol.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        timeout_seconds: float = 30,
        supports_json_schema: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not 0 < timeout_seconds <= 300:
            raise ValueError("Timeout must be between 0 and 300 seconds")
        self.timeout_seconds = timeout_seconds
        self.supports_json_schema = supports_json_schema
        self._client = httpx.AsyncClient(
            base_url=str(settings.ai_gateway_base_url).rstrip("/") + "/",
            headers={
                "Authorization": "Bearer "
                + settings.ai_gateway_api_key.get_secret_value()
            },
            timeout=timeout_seconds,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )

    async def __aenter__(self) -> "OpenAICompatibleGateway":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._client.aclose()

    async def complete(
        self, request: GatewayRequest, *, output_schema: type[BaseModel] | None = None
    ) -> GatewayResult:
        """Perform one gateway call. Caller cancellation propagates unchanged."""
        request_id = str(uuid4())
        if output_schema is not None and not self.supports_json_schema:
            raise GatewayError("structured_output_unsupported", request_id)
        payload = request.model_dump(mode="json", exclude={"project", "agent"})
        if output_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "response",
                    "strict": True,
                    "schema": output_schema.model_json_schema(),
                },
            }
        start = time.perf_counter()
        error: GatewayError | None = None
        try:
            async with asyncio.timeout(self.timeout_seconds):
                async with self._client.stream(
                    "POST",
                    "chat/completions",
                    json=payload,
                    headers={"X-Client-Request-Id": request_id},
                ) as response:
                    status = response.status_code
                    if status != 200:
                        code = {
                            401: "authentication",
                            403: "authorization",
                            429: "rate_limit",
                        }.get(status, "server_error" if status >= 500 else "http_error")
                        raise GatewayError(
                            code, request_id, status in {408, 429} or status >= 500
                        )
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > 2_000_000:
                            raise GatewayError("response_too_large", request_id)
                    raw = json.loads(body)
                    choice = raw["choices"][0]
                    if choice["message"].get("refusal"):
                        raise GatewayError("refused", request_id)
                    if choice["finish_reason"] != "stop":
                        raise GatewayError("incomplete_response", request_id)
                    content = choice["message"]["content"]
                    if not isinstance(content, str) or not content.strip():
                        raise ValueError("Missing text")
                    structured = (
                        output_schema.model_validate_json(content)
                        if output_schema
                        else None
                    )
                    usage_raw = raw.get("usage")
                    if usage_raw is None:
                        usage_raw = {}
                    if not isinstance(usage_raw, dict):
                        raise ValueError("Invalid usage")
                    usage = Usage.model_validate(
                        {
                            key: usage_raw[key]
                            for key in Usage.model_fields
                            if key in usage_raw
                        }
                    )
                    remote_id = response.headers.get("x-request-id")
                    if remote_id and not re.fullmatch(
                        r"[A-Za-z0-9_.:-]{1,128}", remote_id
                    ):
                        remote_id = None
                    result = GatewayResult(
                        request_id=request_id,
                        gateway_request_id=remote_id,
                        requested_model=request.model,
                        reported_model=raw["model"],
                        project=request.project,
                        agent=request.agent,
                        text=content,
                        structured=structured,
                        usage=usage,
                        latency_seconds=time.perf_counter() - start,
                    )
        except GatewayError as exc:
            error = exc
        except (TimeoutError, httpx.TimeoutException):
            error = GatewayError("timeout", request_id, True)
        except httpx.HTTPError:
            error = GatewayError("transport", request_id, True)
        except (
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
            ValidationError,
        ):
            error = GatewayError("invalid_response", request_id)
        logger.info(
            "gateway_call",
            extra={
                "request_id": request_id,
                "project": request.project,
                "agent": request.agent,
                "latency_seconds": time.perf_counter() - start,
                "status": error.code if error else "success",
            },
        )
        if error is not None:
            raise GatewayError(error.code, request_id, error.retryable)
        return result
