"""One-attempt, OpenAI-compatible gateway adapter. No direct provider routes."""

import asyncio
import json
import logging
import math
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
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    json_mode: bool = False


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


class EmbeddingRequest(Contract):
    model: str = Field(min_length=1, max_length=200, pattern=r"^\S+$")
    inputs: tuple[str, ...] = Field(min_length=1, max_length=128, repr=False)
    project: str = Field(default="verilens", pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    agent: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")


class EmbeddingResult(Contract):
    request_id: str
    gateway_request_id: str | None
    requested_model: str
    reported_model: str
    project: str
    agent: str
    vectors: tuple[tuple[float, ...], ...] = Field(repr=False)
    usage: Usage
    cost_usd: float | None = None
    latency_seconds: float


class GatewayError(Exception):
    """Safe error metadata. Raw HTTP errors and bodies are deliberately omitted."""

    def __init__(self, code: str, request_id: str, retryable: bool = False) -> None:
        self.code = code
        self.request_id = request_id
        self.retryable = retryable
        super().__init__(f"Gateway request failed ({code}), request_id={request_id}")


def _parse_reported_cost(headers: httpx.Headers) -> float | None:
    """Parse an explicit gateway-reported cost header; leave None if absent."""
    raw = headers.get("x-litellm-response-cost")
    if raw is None or not raw.strip():
        return None
    try:
        cost = float(raw)
    except ValueError:
        return None
    if not math.isfinite(cost) or cost < 0:
        return None
    return cost


def _parse_remote_id(headers: httpx.Headers) -> str | None:
    remote_id = headers.get("x-request-id")
    if remote_id and not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", remote_id):
        return None
    return remote_id


def _parse_usage(raw_usage: object) -> Usage:
    if raw_usage is None:
        raw_usage = {}
    if not isinstance(raw_usage, dict):
        raise ValueError("Invalid usage")
    return Usage.model_validate(
        {key: raw_usage[key] for key in Usage.model_fields if key in raw_usage}
    )


def _status_to_error(status: int, request_id: str) -> GatewayError:
    code = {
        401: "authentication",
        403: "authorization",
        429: "rate_limit",
    }.get(status, "server_error" if status >= 500 else "http_error")
    return GatewayError(code, request_id, status in {408, 429} or status >= 500)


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
        payload = request.model_dump(
            mode="json",
            exclude={"project", "agent", "json_mode"},
            exclude_none=True,
        )
        if output_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "response",
                    "strict": True,
                    "schema": output_schema.model_json_schema(),
                },
            }
        elif request.json_mode:
            payload["response_format"] = {"type": "json_object"}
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
                        raise _status_to_error(status, request_id)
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
                    usage = _parse_usage(raw.get("usage"))
                    result = GatewayResult(
                        request_id=request_id,
                        gateway_request_id=_parse_remote_id(response.headers),
                        requested_model=request.model,
                        reported_model=raw["model"],
                        project=request.project,
                        agent=request.agent,
                        text=content,
                        structured=structured,
                        usage=usage,
                        cost_usd=_parse_reported_cost(response.headers),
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

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        """Request embeddings strictly through the configured AI Gateway."""
        request_id = str(uuid4())
        payload = {"model": request.model, "input": list(request.inputs)}
        start = time.perf_counter()
        error: GatewayError | None = None
        try:
            async with asyncio.timeout(self.timeout_seconds):
                async with self._client.stream(
                    "POST",
                    "embeddings",
                    json=payload,
                    headers={"X-Client-Request-Id": request_id},
                ) as response:
                    if response.status_code != 200:
                        raise _status_to_error(response.status_code, request_id)
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > 2_000_000:
                            raise GatewayError("response_too_large", request_id)
                    raw = json.loads(body)
                    data = raw["data"]
                    if not isinstance(data, list) or len(data) != len(request.inputs):
                        raise ValueError("Embedding count mismatch")
                    sorted_items = sorted(data, key=lambda item: int(item["index"]))
                    vectors: list[tuple[float, ...]] = []
                    for expected_idx, item in enumerate(sorted_items):
                        if int(item["index"]) != expected_idx:
                            raise ValueError("Non-contiguous embedding index")
                        vec = item["embedding"]
                        if (
                            not isinstance(vec, list)
                            or not vec
                            or not all(
                                isinstance(v, (int, float))
                                and not isinstance(v, bool)
                                and math.isfinite(float(v))
                                for v in vec
                            )
                        ):
                            raise ValueError("Invalid embedding vector")
                        vectors.append(tuple(float(v) for v in vec))
                    reported_model = raw.get("model", request.model)
                    if not isinstance(reported_model, str) or not reported_model:
                        raise ValueError("Invalid reported model")
                    result = EmbeddingResult(
                        request_id=request_id,
                        gateway_request_id=_parse_remote_id(response.headers),
                        requested_model=request.model,
                        reported_model=reported_model,
                        project=request.project,
                        agent=request.agent,
                        vectors=tuple(vectors),
                        usage=_parse_usage(raw.get("usage")),
                        cost_usd=_parse_reported_cost(response.headers),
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
            "gateway_embed",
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
