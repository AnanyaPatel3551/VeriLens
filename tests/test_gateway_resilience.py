"""Tests for retries, fallback routing, rate limiting, and parallel budgets."""

import asyncio

import pytest
from pydantic import BaseModel

from verilens.gateway import (
    EmbeddingRequest,
    EmbeddingResult,
    GatewayError,
    GatewayRequest,
    GatewayResult,
    Message,
    Usage,
)
from verilens.gateway_resilience import (
    AsyncRateLimiter,
    BudgetLimits,
    ResilientGateway,
    RetryPolicy,
    RunBudget,
)
from verilens.tracing import InMemoryTraceSink, ResearchTracer


def _req(model: str = "primary") -> GatewayRequest:
    return GatewayRequest(
        model=model,
        agent="planner",
        messages=(Message(role="user", content="synthetic"),),
    )


def _ok(model: str, *, tokens: int = 10, cost: float | None = None) -> GatewayResult:
    return GatewayResult(
        request_id="req-1",
        gateway_request_id="gw-1",
        requested_model=model,
        reported_model=model,
        project="verilens",
        agent="planner",
        text="OK",
        usage=Usage(prompt_tokens=6, completion_tokens=4, total_tokens=tokens),
        cost_usd=cost,
        latency_seconds=0.01,
    )


class FakeGateway:
    def __init__(self, script: list[GatewayResult | Exception]) -> None:
        self.script = list(script)
        self.calls: list[str] = []

    async def complete(
        self, request: GatewayRequest, *, output_schema: type[BaseModel] | None = None
    ) -> GatewayResult:
        self.calls.append(request.model)
        action = self.script.pop(0)
        if isinstance(action, Exception):
            raise action
        return action

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        self.calls.append(request.model)
        return EmbeddingResult(
            request_id="emb-1",
            gateway_request_id="gw-e1",
            requested_model=request.model,
            reported_model=request.model,
            project=request.project,
            agent=request.agent,
            vectors=((0.1, 0.2),),
            usage=Usage(prompt_tokens=3, total_tokens=3),
            cost_usd=None,
            latency_seconds=0.01,
        )


def test_retry_then_succeed_records_delays_and_trace() -> None:
    delays: list[float] = []
    sink = InMemoryTraceSink()
    tracer = ResearchTracer(sink)

    async def fake_sleep(seconds: float) -> None:
        delays.append(seconds)

    fake = FakeGateway(
        [
            GatewayError("server_error", "r1", retryable=True),
            GatewayError("timeout", "r2", retryable=True),
            _ok("primary"),
        ]
    )
    gw = ResilientGateway(
        fake,
        retry_policy=RetryPolicy(
            max_attempts=3,
            base_delay_seconds=0.1,
            max_delay_seconds=1.0,
            jitter_ratio=0,
        ),
        tracer=tracer,
        sleep=fake_sleep,
    )

    async def run() -> None:
        async with tracer.trace("run-1", session_id="s-1"):
            out = await gw.complete(_req())
            assert out.attempts == 3
            assert not out.fallback_used
            assert out.attempted_models == ("primary", "primary", "primary")
            assert delays == [0.1, 0.2]

    asyncio.run(run())
    event_names = [e.body["name"] for e in sink.events if e.type == "event-create"]
    assert event_names == ["gateway_retry", "gateway_retry"]


def test_permanent_error_does_not_retry_or_fallback() -> None:
    fake = FakeGateway([GatewayError("authentication", "r1", retryable=False)])
    gw = ResilientGateway(
        fake,
        retry_policy=RetryPolicy(
            max_attempts=3, base_delay_seconds=0.0, jitter_ratio=0
        ),
        fallback_models={"primary": ("fast",)},
    )

    async def run() -> None:
        with pytest.raises(GatewayError, match="authentication"):
            await gw.complete(_req())

    asyncio.run(run())
    assert fake.calls == ["primary"]


def test_fallback_after_primary_exhausts_retries() -> None:
    sink = InMemoryTraceSink()
    tracer = ResearchTracer(sink)
    fake = FakeGateway(
        [
            GatewayError("server_error", "r1", retryable=True),
            GatewayError("rate_limit", "r2", retryable=True),
            _ok("fast", cost=0.001),
        ]
    )
    gw = ResilientGateway(
        fake,
        retry_policy=RetryPolicy(
            max_attempts=2, base_delay_seconds=0.0, jitter_ratio=0
        ),
        fallback_models={"primary": ("fast",)},
        tracer=tracer,
    )

    async def run() -> None:
        async with tracer.trace("fallback-demo"):
            out = await gw.complete(_req())
            assert out.fallback_used is True
            assert out.fallback_from == "primary"
            assert out.result.reported_model == "fast"
            assert out.attempted_models == ("primary", "primary", "fast")
        snap = await gw.budget.snapshot()
        assert snap.requests_used == 3
        assert snap.cost_usd == pytest.approx(0.001)
        assert snap.cost_unavailable_count == 2

    asyncio.run(run())
    assert any(
        e.type == "event-create" and e.body["name"] == "gateway_fallback"
        for e in sink.events
    )


def test_parallel_budget_prevents_oversubscription() -> None:
    budget = RunBudget(BudgetLimits(max_requests=2))

    async def run() -> None:
        results = await asyncio.gather(
            *[budget.reserve() for _ in range(5)], return_exceptions=True
        )
        ok = [r for r in results if r is None]
        blocked = [r for r in results if isinstance(r, GatewayError)]
        assert len(ok) == 2
        assert len(blocked) == 3
        assert all(err.code == "budget_exceeded" for err in blocked)
        await budget.release(consumed=True, total_tokens=50, cost_usd=None)
        snap = await budget.snapshot()
        assert snap.requests_used == 1
        assert snap.in_flight_requests == 1
        assert snap.cost_usd is None
        assert snap.cost_unavailable_count == 1

    asyncio.run(run())


def test_token_and_cost_budget_block_subsequent_calls() -> None:
    async def run() -> None:
        token_budget = RunBudget(BudgetLimits(max_total_tokens=10))
        await token_budget.reserve()
        await token_budget.release(consumed=True, total_tokens=10)
        with pytest.raises(GatewayError, match="budget_exceeded"):
            await token_budget.reserve()

        cost_budget = RunBudget(BudgetLimits(max_cost_usd=0.05))
        await cost_budget.reserve()
        await cost_budget.release(consumed=True, cost_usd=0.05)
        with pytest.raises(GatewayError, match="budget_exceeded"):
            await cost_budget.reserve()

    asyncio.run(run())


def test_cancellation_releases_inflight_reservation() -> None:
    class CancelGateway(FakeGateway):
        async def complete(
            self,
            request: GatewayRequest,
            *,
            output_schema: type[BaseModel] | None = None,
        ) -> GatewayResult:
            raise asyncio.CancelledError

    gw = ResilientGateway(CancelGateway([]))

    async def run() -> None:
        with pytest.raises(asyncio.CancelledError):
            await gw.complete(_req())
        snap = await gw.budget.snapshot()
        assert snap.in_flight_requests == 0
        assert snap.requests_used == 0

    asyncio.run(run())


def test_rate_limiter_sleeps_when_window_full() -> None:
    now = 0.0
    slept: list[float] = []

    def clock() -> float:
        return now

    async def sleep(dt: float) -> None:
        nonlocal now
        slept.append(dt)
        now += dt

    limiter = AsyncRateLimiter(2, sleep=sleep, clock=clock)

    async def run() -> None:
        await limiter.acquire()
        await limiter.acquire()
        await limiter.acquire()

    asyncio.run(run())
    assert slept == [60.0]


def test_embed_through_resilient_gateway_tracks_tokens() -> None:
    fake = FakeGateway([])
    sink = InMemoryTraceSink()
    tracer = ResearchTracer(sink)
    gw = ResilientGateway(fake, tracer=tracer)

    async def run() -> None:
        async with tracer.trace("embed-run"):
            res = await gw.embed(
                EmbeddingRequest(model="embed", agent="indexer", inputs=("hello",))
            )
        assert res.result.vectors == ((0.1, 0.2),)
        snap = await gw.budget.snapshot()
        assert snap.tokens_used == 3
        assert snap.cost_usd is None
        assert snap.cost_unavailable_count == 1

    asyncio.run(run())
    assert any(e.type == "generation-create" for e in sink.events)
