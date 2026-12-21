"""Retry, fallback, rate-limit, and async-safe budget wrapper for the gateway."""

from __future__ import annotations

import asyncio
import random
import time
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from typing import Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from verilens.gateway import (
    EmbeddingRequest,
    EmbeddingResult,
    GatewayError,
    GatewayRequest,
    GatewayResult,
)
from verilens.tracing import ResearchTracer, _utc_now

SleepFn = Callable[[float], Awaitable[None]]


class GatewayClient(Protocol):
    async def complete(
        self, request: GatewayRequest, *, output_schema: type[BaseModel] | None = None
    ) -> GatewayResult: ...

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResult: ...


class RetryPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_attempts: int = Field(default=3, ge=1, le=5, strict=True)
    base_delay_seconds: float = Field(default=0.2, ge=0.0, le=10.0)
    max_delay_seconds: float = Field(default=2.0, ge=0.0, le=30.0)
    jitter_ratio: float = Field(default=0.1, ge=0.0, le=0.5)

    def delay_for_attempt(self, attempt_number: int) -> float:
        """Compute exponential backoff delay (1-indexed failed attempt)."""
        raw = min(
            self.max_delay_seconds,
            self.base_delay_seconds * (2 ** (attempt_number - 1)),
        )
        if self.jitter_ratio == 0 or raw == 0:
            return raw
        spread = raw * self.jitter_ratio
        return max(0.0, raw + random.uniform(-spread, spread))


class BudgetLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_requests: int | None = Field(default=None, ge=1, strict=True)
    max_total_tokens: int | None = Field(default=None, ge=1, strict=True)
    max_cost_usd: float | None = Field(default=None, gt=0.0)


class BudgetSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    requests_used: int
    in_flight_requests: int
    tokens_used: int
    cost_usd: float | None
    cost_unavailable_count: int


class ResilientGatewayResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    result: GatewayResult
    attempts: int
    fallback_used: bool
    fallback_from: str | None = None
    attempted_models: tuple[str, ...]
    retry_delays_seconds: tuple[float, ...]


class ResilientEmbeddingResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    result: EmbeddingResult
    attempts: int
    fallback_used: bool
    fallback_from: str | None = None
    attempted_models: tuple[str, ...]
    retry_delays_seconds: tuple[float, ...]


class RunBudget:
    """Async-safe request, token, and cost tracker safe for parallel calls."""

    def __init__(self, limits: BudgetLimits | None = None) -> None:
        self.limits = limits or BudgetLimits()
        self._lock = asyncio.Lock()
        self._requests_used = 0
        self._in_flight = 0
        self._tokens_used = 0
        self._cost_sum = 0.0
        self._cost_seen = False
        self._cost_unavailable_count = 0

    async def reserve(self) -> None:
        """Atomically reserve one request slot before starting a gateway call."""
        async with self._lock:
            if (
                self.limits.max_requests is not None
                and (self._requests_used + self._in_flight) >= self.limits.max_requests
            ):
                raise GatewayError("budget_exceeded", str(uuid4()), retryable=False)
            if (
                self.limits.max_total_tokens is not None
                and self._tokens_used >= self.limits.max_total_tokens
            ):
                raise GatewayError("budget_exceeded", str(uuid4()), retryable=False)
            if (
                self.limits.max_cost_usd is not None
                and self._cost_seen
                and self._cost_sum >= self.limits.max_cost_usd
            ):
                raise GatewayError("budget_exceeded", str(uuid4()), retryable=False)
            self._in_flight += 1

    async def release(
        self,
        *,
        consumed: bool,
        total_tokens: int | None = None,
        cost_usd: float | None = None,
    ) -> None:
        """Release a reserved slot and accumulate measured usage if completed."""
        async with self._lock:
            self._in_flight = max(0, self._in_flight - 1)
            if not consumed:
                return
            self._requests_used += 1
            if total_tokens is not None:
                self._tokens_used += total_tokens
            if cost_usd is None:
                self._cost_unavailable_count += 1
            else:
                self._cost_seen = True
                self._cost_sum += cost_usd

    async def snapshot(self) -> BudgetSnapshot:
        async with self._lock:
            return BudgetSnapshot(
                requests_used=self._requests_used,
                in_flight_requests=self._in_flight,
                tokens_used=self._tokens_used,
                cost_usd=round(self._cost_sum, 8) if self._cost_seen else None,
                cost_unavailable_count=self._cost_unavailable_count,
            )


class AsyncRateLimiter:
    """Sliding-window requests-per-minute limiter shared across parallel calls."""

    def __init__(
        self,
        max_requests_per_minute: int,
        *,
        sleep: SleepFn = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_requests_per_minute < 1:
            raise ValueError("max_requests_per_minute must be >= 1")
        self._limit = max_requests_per_minute
        self._sleep = sleep
        self._clock = clock
        self._timestamps: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        while True:
            async with self._lock:
                now = self._clock()
                while self._timestamps and now - self._timestamps[0] >= 60.0:
                    self._timestamps.popleft()
                if len(self._timestamps) < self._limit:
                    self._timestamps.append(now)
                    return
                wait_seconds = max(0.0, 60.0 - (now - self._timestamps[0]))
            await self._sleep(wait_seconds)


class ResilientGateway:
    """Add bounded retries, fallback routing, budgets, rate limits, and tracing."""

    def __init__(
        self,
        client: GatewayClient,
        *,
        retry_policy: RetryPolicy | None = None,
        fallback_models: Mapping[str, tuple[str, ...]] | None = None,
        fallback_on_codes: frozenset[str] = frozenset(),
        budget: RunBudget | None = None,
        rate_limiter: AsyncRateLimiter | None = None,
        tracer: ResearchTracer | None = None,
        sleep: SleepFn = asyncio.sleep,
    ) -> None:
        self._client = client
        self.retry_policy = retry_policy or RetryPolicy()
        self.fallback_models = dict(fallback_models or {})
        self.fallback_on_codes = fallback_on_codes
        self.budget = budget or RunBudget()
        self.rate_limiter = rate_limiter
        self.tracer = tracer
        self._sleep = sleep

    def _model_chain(self, primary: str) -> tuple[str, ...]:
        seen = [primary]
        for candidate in self.fallback_models.get(primary, ()):
            if candidate and candidate not in seen:
                seen.append(candidate)
        return tuple(seen)

    async def complete(
        self,
        request: GatewayRequest,
        *,
        output_schema: type[BaseModel] | None = None,
        prompt_version: str | None = None,
    ) -> ResilientGatewayResult:
        """Execute a chat completion through the gateway with retries and fallback."""
        chain = self._model_chain(request.model)
        attempted_models: list[str] = []
        delays: list[float] = []
        total_attempts = 0
        last_error: GatewayError | None = None

        for model_index, model_name in enumerate(chain):
            if model_index > 0 and self.tracer is not None:
                self.tracer.record_event(
                    name="gateway_fallback",
                    level="WARNING",
                    metadata={
                        "from_model": chain[model_index - 1],
                        "to_model": model_name,
                        "previous_error_code": last_error.code if last_error else None,
                        "agent": request.agent,
                    },
                )
            model_request = request.model_copy(update={"model": model_name})
            for attempt in range(1, self.retry_policy.max_attempts + 1):
                if self.rate_limiter is not None:
                    await self.rate_limiter.acquire()
                await self.budget.reserve()
                total_attempts += 1
                attempted_models.append(model_name)
                start_iso = _utc_now()
                try:
                    result = await self._client.complete(
                        model_request, output_schema=output_schema
                    )
                except asyncio.CancelledError:
                    await self.budget.release(consumed=False)
                    raise
                except GatewayError as exc:
                    await self.budget.release(consumed=True, cost_usd=None)
                    last_error = exc
                    if self.tracer is not None:
                        self.tracer.record_generation(
                            name=f"{request.agent}.complete",
                            model=model_name,
                            input_data=[
                                m.model_dump(mode="json") for m in request.messages
                            ],
                            start_time=start_iso,
                            end_time=_utc_now(),
                            prompt_version=prompt_version,
                            level="ERROR",
                            status_message=exc.code,
                            metadata={
                                "agent": request.agent,
                                "project": request.project,
                                "request_id": exc.request_id,
                                "attempt": attempt,
                                "retryable": exc.retryable,
                                "fallback_used": model_index > 0,
                            },
                        )
                    can_retry = (
                        exc.retryable and attempt < self.retry_policy.max_attempts
                    )
                    if can_retry:
                        delay = self.retry_policy.delay_for_attempt(attempt)
                        delays.append(delay)
                        if self.tracer is not None:
                            self.tracer.record_event(
                                name="gateway_retry",
                                level="WARNING",
                                metadata={
                                    "model": model_name,
                                    "attempt": attempt,
                                    "error_code": exc.code,
                                    "delay_seconds": round(delay, 4),
                                    "agent": request.agent,
                                },
                            )
                        await self._sleep(delay)
                        continue
                    should_fallback = model_index < len(chain) - 1 and (
                        exc.retryable or exc.code in self.fallback_on_codes
                    )
                    if should_fallback:
                        break
                    raise
                else:
                    await self.budget.release(
                        consumed=True,
                        total_tokens=result.usage.total_tokens,
                        cost_usd=result.cost_usd,
                    )
                    if self.tracer is not None:
                        self.tracer.record_generation(
                            name=f"{request.agent}.complete",
                            model=result.reported_model,
                            input_data=[
                                m.model_dump(mode="json") for m in request.messages
                            ],
                            output_data=result.text,
                            prompt_tokens=result.usage.prompt_tokens,
                            completion_tokens=result.usage.completion_tokens,
                            total_tokens=result.usage.total_tokens,
                            cost_usd=result.cost_usd,
                            start_time=start_iso,
                            end_time=_utc_now(),
                            latency_seconds=result.latency_seconds,
                            prompt_version=prompt_version,
                            metadata={
                                "agent": request.agent,
                                "project": request.project,
                                "request_id": result.request_id,
                                "gateway_request_id": result.gateway_request_id,
                                "requested_model": result.requested_model,
                                "attempt": attempt,
                                "total_attempts": total_attempts,
                                "fallback_used": model_index > 0,
                                "fallback_from": (
                                    request.model if model_index > 0 else None
                                ),
                            },
                        )
                    return ResilientGatewayResult(
                        result=result,
                        attempts=total_attempts,
                        fallback_used=model_index > 0,
                        fallback_from=request.model if model_index > 0 else None,
                        attempted_models=tuple(attempted_models),
                        retry_delays_seconds=tuple(delays),
                    )
        if last_error is not None:
            raise last_error
        raise GatewayError("invalid_response", str(uuid4()), retryable=False)

    async def embed(self, request: EmbeddingRequest) -> ResilientEmbeddingResult:
        """Execute an embeddings call through the gateway with retries and fallback."""
        chain = self._model_chain(request.model)
        attempted_models: list[str] = []
        delays: list[float] = []
        total_attempts = 0
        last_error: GatewayError | None = None

        for model_index, model_name in enumerate(chain):
            model_request = request.model_copy(update={"model": model_name})
            for attempt in range(1, self.retry_policy.max_attempts + 1):
                if self.rate_limiter is not None:
                    await self.rate_limiter.acquire()
                await self.budget.reserve()
                total_attempts += 1
                attempted_models.append(model_name)
                start_iso = _utc_now()
                try:
                    result = await self._client.embed(model_request)
                except asyncio.CancelledError:
                    await self.budget.release(consumed=False)
                    raise
                except GatewayError as exc:
                    await self.budget.release(consumed=True, cost_usd=None)
                    last_error = exc
                    if exc.retryable and attempt < self.retry_policy.max_attempts:
                        delay = self.retry_policy.delay_for_attempt(attempt)
                        delays.append(delay)
                        await self._sleep(delay)
                        continue
                    if model_index < len(chain) - 1 and (
                        exc.retryable or exc.code in self.fallback_on_codes
                    ):
                        break
                    raise
                else:
                    await self.budget.release(
                        consumed=True,
                        total_tokens=result.usage.total_tokens,
                        cost_usd=result.cost_usd,
                    )
                    if self.tracer is not None:
                        self.tracer.record_generation(
                            name=f"{request.agent}.embed",
                            model=result.reported_model,
                            input_data={"count": len(request.inputs)},
                            output_data={"dimensions": len(result.vectors[0])},
                            prompt_tokens=result.usage.prompt_tokens,
                            completion_tokens=result.usage.completion_tokens,
                            total_tokens=result.usage.total_tokens,
                            cost_usd=result.cost_usd,
                            start_time=start_iso,
                            end_time=_utc_now(),
                            latency_seconds=result.latency_seconds,
                            metadata={
                                "agent": request.agent,
                                "project": request.project,
                                "request_id": result.request_id,
                                "gateway_request_id": result.gateway_request_id,
                                "fallback_used": model_index > 0,
                            },
                        )
                    return ResilientEmbeddingResult(
                        result=result,
                        attempts=total_attempts,
                        fallback_used=model_index > 0,
                        fallback_from=request.model if model_index > 0 else None,
                        attempted_models=tuple(attempted_models),
                        retry_delays_seconds=tuple(delays),
                    )
        if last_error is not None:
            raise last_error
        raise GatewayError("invalid_response", str(uuid4()), retryable=False)
