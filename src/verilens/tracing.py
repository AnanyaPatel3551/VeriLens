"""Langfuse tracing with redaction and parallel async context propagation."""

from __future__ import annotations

import base64
import contextvars
import logging
import re
import time
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, Protocol
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field

from verilens.config import Settings

logger = logging.getLogger(__name__)

_CURRENT_TRACE_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "verilens_trace_id", default=None
)
_CURRENT_PARENT_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "verilens_parent_observation_id", default=None
)

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{6,}"), "Bearer [REDACTED]"),
    (re.compile(r"\bsk-lf-[A-Za-z0-9_\-]{6,}"), "[REDACTED_LANGFUSE_SECRET]"),
    (re.compile(r"\bpk-lf-[A-Za-z0-9_\-]{6,}"), "[REDACTED_LANGFUSE_PUBLIC]"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"\btvly-[A-Za-z0-9_\-]{6,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bfc-[A-Za-z0-9_\-]{6,}"), "[REDACTED_API_KEY]"),
)

_PII_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    (
        re.compile(
            r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3}\)?[\s.-])\d{3}[\s.-]\d{4}\b"
        ),
        "[REDACTED_PHONE]",
    ),
)

_SENSITIVE_KEY_WORDS = frozenset(
    {"authorization", "api_key", "apikey", "secret", "password", "token", "cookie"}
)

TraceLevel = Literal["DEBUG", "DEFAULT", "WARNING", "ERROR"]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def redact_text(
    text: str, *, extra_secrets: tuple[str, ...] = (), redact_pii: bool = True
) -> str:
    """Remove known secret tokens and common PII patterns from free text."""
    cleaned = text
    for secret in extra_secrets:
        if secret and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    for pattern, replacement in _SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    if redact_pii:
        for pattern, replacement in _PII_PATTERNS:
            cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def redact_value(
    value: Any,
    *,
    extra_secrets: tuple[str, ...] = (),
    redact_pii: bool = True,
    max_string_length: int = 8_000,
) -> Any:
    """Recursively sanitize values before storing or exporting trace payloads."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        sanitized = redact_text(
            value, extra_secrets=extra_secrets, redact_pii=redact_pii
        )
        if len(sanitized) > max_string_length:
            return sanitized[:max_string_length] + "...[TRUNCATED]"
        return sanitized
    if isinstance(value, BaseModel):
        return redact_value(
            value.model_dump(mode="json"),
            extra_secrets=extra_secrets,
            redact_pii=redact_pii,
            max_string_length=max_string_length,
        )
    if isinstance(value, Mapping):
        sanitized_map: dict[str, Any] = {}
        for key, item in value.items():
            key_str = str(key)
            if any(word in key_str.lower() for word in _SENSITIVE_KEY_WORDS):
                sanitized_map[key_str] = "[REDACTED]"
            else:
                sanitized_map[key_str] = redact_value(
                    item,
                    extra_secrets=extra_secrets,
                    redact_pii=redact_pii,
                    max_string_length=max_string_length,
                )
        return sanitized_map
    if isinstance(value, (list, tuple)):
        return [
            redact_value(
                item,
                extra_secrets=extra_secrets,
                redact_pii=redact_pii,
                max_string_length=max_string_length,
            )
            for item in value
        ]
    return redact_text(str(value), extra_secrets=extra_secrets, redact_pii=redact_pii)


class TraceEvent(BaseModel):
    """Envelope matching Langfuse POST /api/public/ingestion batch items."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(default_factory=lambda: str(uuid4()))
    type: str
    timestamp: str = Field(default_factory=_utc_now)
    body: dict[str, Any]


class TraceSink(Protocol):
    """Destination for batched Langfuse trace events."""

    async def send(self, events: list[TraceEvent]) -> bool: ...


class InMemoryTraceSink:
    """Capture redacted trace events locally for tests and CLI inspection."""

    def __init__(self) -> None:
        self.events: list[TraceEvent] = []

    async def send(self, events: list[TraceEvent]) -> bool:
        self.events.extend(events)
        return True

    def clear(self) -> None:
        self.events.clear()


class LangfuseHttpSink:
    """Send batched events to Langfuse POST /api/public/ingestion via HTTPX."""

    def __init__(
        self,
        settings: Settings,
        *,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        token = base64.b64encode(
            (
                settings.langfuse_public_key.get_secret_value()
                + ":"
                + settings.langfuse_secret_key.get_secret_value()
            ).encode("utf-8")
        ).decode("ascii")
        self._base_url = str(settings.langfuse_base_url).rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=self._base_url + "/",
            headers={
                "Authorization": f"Basic {token}",
                "Content-Type": "application/json",
            },
            timeout=timeout_seconds,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )
        self.export_failures = 0

    async def __aenter__(self) -> LangfuseHttpSink:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def send(self, events: list[TraceEvent]) -> bool:
        if not events:
            return True
        payload = {"batch": [event.model_dump(mode="json") for event in events]}
        try:
            response = await self._client.post("api/public/ingestion", json=payload)
            if response.status_code in {200, 201, 207}:
                return True
            self.export_failures += 1
            logger.warning(
                "langfuse_export_failed",
                extra={"status_code": response.status_code, "count": len(events)},
            )
            return False
        except httpx.HTTPError:
            self.export_failures += 1
            logger.warning(
                "langfuse_export_error",
                extra={"count": len(events)},
            )
            return False


@dataclass
class SpanHandle:
    """Mutable handle allowing a caller to attach output, status, or metadata."""

    observation_id: str
    trace_id: str
    output: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)
    level: TraceLevel = "DEFAULT"
    status_message: str | None = None
    model: str | None = None
    usage: dict[str, int | float] | None = None
    latency_seconds: float | None = None


class ResearchTracer:
    """Manage Langfuse trace hierarchy with contextvars propagation."""

    def __init__(
        self,
        sink: TraceSink | None = None,
        *,
        secrets: tuple[str, ...] = (),
        redact_pii: bool = True,
        release: str | None = None,
    ) -> None:
        self._sink = sink
        self._secrets = secrets
        self._redact_pii = redact_pii
        self._release = release
        self._pending: list[TraceEvent] = []
        self.export_failures = 0

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        sink: TraceSink,
        *,
        redact_pii: bool = True,
        release: str | None = None,
    ) -> ResearchTracer:
        """Build a tracer configured to redact all known secret values."""
        secrets = (
            settings.ai_gateway_api_key.get_secret_value(),
            settings.langfuse_public_key.get_secret_value(),
            settings.langfuse_secret_key.get_secret_value(),
        )
        return cls(sink, secrets=secrets, redact_pii=redact_pii, release=release)

    @property
    def current_trace_id(self) -> str | None:
        return _CURRENT_TRACE_ID.get()

    @property
    def current_parent_id(self) -> str | None:
        return _CURRENT_PARENT_ID.get()

    def _clean(self, value: Any) -> Any:
        return redact_value(
            value, extra_secrets=self._secrets, redact_pii=self._redact_pii
        )

    def _enqueue(self, event_type: str, body: dict[str, Any]) -> None:
        self._pending.append(TraceEvent(type=event_type, body=body))

    async def flush(self) -> bool:
        """Flush buffered events to the sink without raising on export failure."""
        if not self._pending:
            return True
        batch = self._pending[:]
        self._pending.clear()
        if self._sink is None:
            return True
        ok = await self._sink.send(batch)
        if not ok:
            self.export_failures += 1
        return ok

    @asynccontextmanager
    async def trace(
        self,
        name: str,
        *,
        trace_id: str | None = None,
        session_id: str | None = None,
        user_id: str | None = None,
        input_data: Any = None,
        metadata: Mapping[str, Any] | None = None,
        tags: list[str] | None = None,
        version: str | None = None,
    ) -> AsyncGenerator[SpanHandle]:
        """Open a root trace bound to the active asyncio context."""
        tid = trace_id or str(uuid4())
        handle = SpanHandle(
            observation_id=tid,
            trace_id=tid,
            metadata=dict(metadata) if metadata else {},
        )
        start_iso = _utc_now()
        start_perf = time.perf_counter()
        create_body: dict[str, Any] = {
            "id": tid,
            "name": name,
            "timestamp": start_iso,
        }
        if session_id:
            create_body["sessionId"] = session_id
        if user_id:
            create_body["userId"] = user_id
        if input_data is not None:
            create_body["input"] = self._clean(input_data)
        if handle.metadata:
            create_body["metadata"] = self._clean(handle.metadata)
        if tags:
            create_body["tags"] = tags
        if self._release:
            create_body["release"] = self._release
        if version:
            create_body["version"] = version
        self._enqueue("trace-create", create_body)

        tok_trace = _CURRENT_TRACE_ID.set(tid)
        tok_parent = _CURRENT_PARENT_ID.set(None)
        try:
            yield handle
        except BaseException as exc:
            handle.level = "ERROR"
            handle.status_message = self._clean(type(exc).__name__)
            raise
        finally:
            _CURRENT_TRACE_ID.reset(tok_trace)
            _CURRENT_PARENT_ID.reset(tok_parent)
            handle.latency_seconds = time.perf_counter() - start_perf
            update_body: dict[str, Any] = {
                "id": tid,
                "name": name,
                "metadata": self._clean(
                    {
                        **handle.metadata,
                        "latency_seconds": round(handle.latency_seconds, 6),
                        "level": handle.level,
                    }
                ),
            }
            if handle.output is not None:
                update_body["output"] = self._clean(handle.output)
            if handle.status_message:
                update_body["metadata"]["status_message"] = self._clean(
                    handle.status_message
                )
            self._enqueue("trace-create", update_body)
            await self.flush()

    @asynccontextmanager
    async def span(
        self,
        name: str,
        *,
        input_data: Any = None,
        metadata: Mapping[str, Any] | None = None,
        kind: str = "agent",
    ) -> AsyncGenerator[SpanHandle]:
        """Create a nested span that propagates to child tasks and gather calls."""
        trace_id = _CURRENT_TRACE_ID.get()
        parent_id = _CURRENT_PARENT_ID.get()
        obs_id = str(uuid4())
        handle = SpanHandle(
            observation_id=obs_id,
            trace_id=trace_id or obs_id,
            metadata={"kind": kind, **(dict(metadata) if metadata else {})},
        )
        start_iso = _utc_now()
        start_perf = time.perf_counter()
        tok_parent = _CURRENT_PARENT_ID.set(obs_id)
        try:
            yield handle
        except BaseException as exc:
            handle.level = "ERROR"
            handle.status_message = self._clean(type(exc).__name__)
            raise
        finally:
            _CURRENT_PARENT_ID.reset(tok_parent)
            handle.latency_seconds = time.perf_counter() - start_perf
            if trace_id is not None:
                body: dict[str, Any] = {
                    "id": obs_id,
                    "traceId": trace_id,
                    "name": name,
                    "startTime": start_iso,
                    "endTime": _utc_now(),
                    "level": handle.level,
                    "metadata": self._clean(
                        {
                            **handle.metadata,
                            "latency_seconds": round(handle.latency_seconds, 6),
                        }
                    ),
                }
                if parent_id:
                    body["parentObservationId"] = parent_id
                if input_data is not None:
                    body["input"] = self._clean(input_data)
                if handle.output is not None:
                    body["output"] = self._clean(handle.output)
                if handle.status_message:
                    body["statusMessage"] = self._clean(handle.status_message)
                self._enqueue("span-create", body)

    def record_generation(
        self,
        *,
        name: str,
        model: str,
        input_data: Any = None,
        output_data: Any = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        total_tokens: int | None = None,
        cost_usd: float | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        latency_seconds: float | None = None,
        prompt_version: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        level: TraceLevel = "DEFAULT",
        status_message: str | None = None,
    ) -> str | None:
        """Record a single LLM or embedding generation under the active context."""
        trace_id = _CURRENT_TRACE_ID.get()
        if trace_id is None:
            return None
        obs_id = str(uuid4())
        parent_id = _CURRENT_PARENT_ID.get()
        usage: dict[str, int | float] = {}
        if prompt_tokens is not None:
            usage["promptTokens"] = prompt_tokens
        if completion_tokens is not None:
            usage["completionTokens"] = completion_tokens
        if total_tokens is not None:
            usage["totalTokens"] = total_tokens
        if cost_usd is not None:
            usage["totalCost"] = cost_usd

        meta = dict(metadata) if metadata else {}
        if latency_seconds is not None:
            meta["latency_seconds"] = round(latency_seconds, 6)
        if prompt_version:
            meta["prompt_version"] = prompt_version
        if cost_usd is None:
            meta["cost_status"] = "unavailable"

        body: dict[str, Any] = {
            "id": obs_id,
            "traceId": trace_id,
            "name": name,
            "model": model,
            "startTime": start_time or _utc_now(),
            "endTime": end_time or _utc_now(),
            "level": level,
            "metadata": self._clean(meta),
        }
        if parent_id:
            body["parentObservationId"] = parent_id
        if input_data is not None:
            body["input"] = self._clean(input_data)
        if output_data is not None:
            body["output"] = self._clean(output_data)
        if usage:
            body["usage"] = usage
        if status_message:
            body["statusMessage"] = self._clean(status_message)
        self._enqueue("generation-create", body)
        return obs_id

    def record_event(
        self,
        *,
        name: str,
        level: TraceLevel = "DEFAULT",
        metadata: Mapping[str, Any] | None = None,
        status_message: str | None = None,
    ) -> str | None:
        """Record a point-in-time event (retry, fallback, budget stop, etc.)."""
        trace_id = _CURRENT_TRACE_ID.get()
        if trace_id is None:
            return None
        obs_id = str(uuid4())
        parent_id = _CURRENT_PARENT_ID.get()
        body: dict[str, Any] = {
            "id": obs_id,
            "traceId": trace_id,
            "name": name,
            "startTime": _utc_now(),
            "level": level,
            "metadata": self._clean(dict(metadata) if metadata else {}),
        }
        if parent_id:
            body["parentObservationId"] = parent_id
        if status_message:
            body["statusMessage"] = self._clean(status_message)
        self._enqueue("event-create", body)
        return obs_id

    def record_score(
        self,
        *,
        name: str,
        value: float,
        trace_id: str | None = None,
        comment: str | None = None,
        data_type: Literal["NUMERIC", "BOOLEAN"] = "NUMERIC",
    ) -> str | None:
        """Record an evaluation or verification score linked to a trace."""
        tid = trace_id or _CURRENT_TRACE_ID.get()
        if tid is None:
            return None
        score_id = str(uuid4())
        body: dict[str, Any] = {
            "id": score_id,
            "traceId": tid,
            "name": name,
            "value": value,
            "dataType": data_type,
        }
        if comment:
            body["comment"] = self._clean(comment)
        self._enqueue("score-create", body)
        return score_id


def trace_url(base_url: str, trace_id: str) -> str:
    """Construct a deep link to a Langfuse trace without leaking credentials."""
    return f"{base_url.rstrip('/')}/trace/{trace_id}"
