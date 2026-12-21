"""Explicit fixture or live smoke check for the OpenAI-compatible adapter."""

import argparse
import asyncio
import json
import os

import httpx

from verilens.config import ConfigurationError, load_settings
from verilens.gateway import (
    EmbeddingRequest,
    GatewayError,
    GatewayRequest,
    Message,
    OpenAICompatibleGateway,
)
from verilens.gateway_resilience import (
    BudgetLimits,
    ResilientGateway,
    RetryPolicy,
    RunBudget,
)
from verilens.tracing import (
    InMemoryTraceSink,
    LangfuseHttpSink,
    ResearchTracer,
    trace_url,
)


async def run(
    fixture: bool,
    model: str,
    timeout: float,
    *,
    embed: bool = False,
    trace: bool = False,
    fallback_to: str | None = None,
    resilience_fixture: bool = False,
) -> int:
    """Send a small probe and print usage only, excluding response content."""
    transport = None
    settings = (
        load_settings()
        if not (fixture or resilience_fixture)
        else load_settings(
            None,
            environ={
                "AI_GATEWAY_BASE_URL": "https://gateway.example.invalid/v1",
                "AI_GATEWAY_API_KEY": "synthetic-key",
                "LANGFUSE_BASE_URL": "https://trace.example.invalid",
                "LANGFUSE_PUBLIC_KEY": "synthetic-public",
                "LANGFUSE_SECRET_KEY": "synthetic-secret",
            },
        )
    )
    if fixture:
        transport = httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json=(
                    {
                        "model": model,
                        "data": [{"index": 0, "embedding": [0.1, 0.2, 0.3]}],
                        "usage": {"prompt_tokens": 4, "total_tokens": 4},
                    }
                    if req.url.path.endswith("/embeddings")
                    else {
                        "model": model,
                        "choices": [
                            {"finish_reason": "stop", "message": {"content": "OK"}}
                        ],
                        "usage": {
                            "prompt_tokens": 5,
                            "completion_tokens": 1,
                            "total_tokens": 6,
                        },
                    }
                ),
                headers={"x-request-id": "fixture-request"},
            )
        )
    elif resilience_fixture:
        calls = 0

        def flaky(req: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            body = json.loads(req.content)
            if body.get("model") == model and calls <= 2:
                return httpx.Response(503, text="simulated outage")
            return httpx.Response(
                200,
                json={
                    "model": body.get("model", model),
                    "choices": [
                        {"finish_reason": "stop", "message": {"content": "OK"}}
                    ],
                    "usage": {
                        "prompt_tokens": 5,
                        "completion_tokens": 1,
                        "total_tokens": 6,
                    },
                },
                headers={"x-request-id": f"fixture-recovery-{calls}"},
            )

        transport = httpx.MockTransport(flaky)

    sink: InMemoryTraceSink | LangfuseHttpSink | None = None
    if trace and not (fixture or resilience_fixture):
        sink = LangfuseHttpSink(settings)
    elif trace or resilience_fixture:
        sink = InMemoryTraceSink()

    tracer = ResearchTracer.from_settings(settings, sink) if sink is not None else None
    fallbacks = {model: (fallback_to,)} if fallback_to else {}
    if resilience_fixture and not fallbacks:
        fallbacks = {model: ("fixture-fallback-route",)}

    budget = RunBudget(BudgetLimits(max_requests=5))
    try:
        async with OpenAICompatibleGateway(
            settings, timeout_seconds=timeout, transport=transport
        ) as client:
            if resilience_fixture or fallback_to or trace:
                resilient = ResilientGateway(
                    client,
                    retry_policy=RetryPolicy(
                        max_attempts=2,
                        base_delay_seconds=0.01,
                        max_delay_seconds=0.05,
                        jitter_ratio=0.0,
                    ),
                    fallback_models=fallbacks,
                    budget=budget,
                    tracer=tracer,
                )
                if tracer is not None:
                    async with tracer.trace(
                        "gateway_smoke",
                        session_id="smoke-session",
                        input_data={"model": model, "embed": embed},
                        tags=[
                            "smoke",
                            "fixture" if (fixture or resilience_fixture) else "live",
                        ],
                    ) as root:
                        async with tracer.span("smoke_agent", kind="agent"):
                            if embed:
                                emb = await resilient.embed(
                                    EmbeddingRequest(
                                        model=model,
                                        agent="smoke",
                                        inputs=("VeriLens smoke check.",),
                                    )
                                )
                                root.output = {"dimensions": len(emb.result.vectors[0])}
                                payload: dict[str, object] = {
                                    "mode": "fixture" if fixture else "live",
                                    "operation": "embed",
                                    "request_id": emb.result.request_id,
                                    "gateway_request_id": emb.result.gateway_request_id,
                                    "requested_model": emb.result.requested_model,
                                    "reported_model": emb.result.reported_model,
                                    "dimensions": len(emb.result.vectors[0]),
                                    "attempts": emb.attempts,
                                    "fallback_used": emb.fallback_used,
                                    "usage": emb.result.usage.model_dump(),
                                    "cost_usd": emb.result.cost_usd,
                                    "latency_seconds": emb.result.latency_seconds,
                                }
                            else:
                                wrapped = await resilient.complete(
                                    GatewayRequest(
                                        model=model,
                                        agent="smoke",
                                        messages=(
                                            Message(
                                                role="user", content="Reply with OK."
                                            ),
                                        ),
                                        max_completion_tokens=64,
                                    )
                                )
                                root.output = {
                                    "reported_model": wrapped.result.reported_model,
                                    "fallback_used": wrapped.fallback_used,
                                }
                                payload = {
                                    "mode": (
                                        "resilience-fixture"
                                        if resilience_fixture
                                        else ("fixture" if fixture else "live")
                                    ),
                                    "request_id": wrapped.result.request_id,
                                    "gateway_request_id": wrapped.result.gateway_request_id,
                                    "requested_model": wrapped.result.requested_model,
                                    "reported_model": wrapped.result.reported_model,
                                    "attempts": wrapped.attempts,
                                    "fallback_used": wrapped.fallback_used,
                                    "attempted_models": list(wrapped.attempted_models),
                                    "usage": wrapped.result.usage.model_dump(),
                                    "cost_usd": wrapped.result.cost_usd,
                                    "latency_seconds": wrapped.result.latency_seconds,
                                }
                        payload["trace_id"] = root.trace_id
                        if not (fixture or resilience_fixture):
                            payload["trace_url"] = trace_url(
                                str(settings.langfuse_base_url), root.trace_id
                            )
                    if isinstance(sink, InMemoryTraceSink):
                        payload["trace_events"] = [e.type for e in sink.events]
                    else:
                        payload["trace_export_ok"] = tracer.export_failures == 0
                else:
                    wrapped = await resilient.complete(
                        GatewayRequest(
                            model=model,
                            agent="smoke",
                            messages=(Message(role="user", content="Reply with OK."),),
                            max_completion_tokens=64,
                        )
                    )
                    payload = {
                        "mode": "fixture" if fixture else "live",
                        "request_id": wrapped.result.request_id,
                        "gateway_request_id": wrapped.result.gateway_request_id,
                        "requested_model": wrapped.result.requested_model,
                        "reported_model": wrapped.result.reported_model,
                        "attempts": wrapped.attempts,
                        "fallback_used": wrapped.fallback_used,
                        "usage": wrapped.result.usage.model_dump(),
                        "cost_usd": wrapped.result.cost_usd,
                        "latency_seconds": wrapped.result.latency_seconds,
                    }
                print(json.dumps(payload))
                return 0

            if embed:
                emb_result = await client.embed(
                    EmbeddingRequest(
                        model=model,
                        agent="smoke",
                        inputs=("VeriLens smoke check.",),
                    )
                )
                print(
                    json.dumps(
                        {
                            "mode": "fixture" if fixture else "live",
                            "operation": "embed",
                            "request_id": emb_result.request_id,
                            "gateway_request_id": emb_result.gateway_request_id,
                            "dimensions": len(emb_result.vectors[0]),
                            "usage": emb_result.usage.model_dump(),
                            "cost_usd": emb_result.cost_usd,
                            "latency_seconds": emb_result.latency_seconds,
                        }
                    )
                )
                return 0

            result = await client.complete(
                GatewayRequest(
                    model=model,
                    agent="smoke",
                    messages=(Message(role="user", content="Reply with OK."),),
                    max_completion_tokens=64,
                )
            )
        print(
            json.dumps(
                {
                    "mode": "fixture" if fixture else "live",
                    "request_id": result.request_id,
                    "gateway_request_id": result.gateway_request_id,
                    "usage": result.usage.model_dump(),
                    "cost_usd": result.cost_usd,
                    "latency_seconds": result.latency_seconds,
                }
            )
        )
        return 0
    finally:
        if isinstance(sink, LangfuseHttpSink):
            await sink.aclose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fixture", action="store_true")
    mode.add_argument("--resilience-fixture", action="store_true")
    mode.add_argument("--live", action="store_true")
    parser.add_argument("--protocol", choices=["openai-chat"], required=True)
    parser.add_argument("--model", default=os.getenv("AI_GATEWAY_MODEL"))
    parser.add_argument("--embed", action="store_true")
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--fallback-to", default=None)
    parser.add_argument("--timeout", type=float, default=30)
    args = parser.parse_args()
    default_model = (
        "fixture-route" if (args.fixture or args.resilience_fixture) else None
    )
    model = args.model or default_model
    if not model or not 0 < args.timeout <= 300:
        parser.error("A model route and timeout between 0 and 300 are required")
    try:
        return asyncio.run(
            run(
                args.fixture,
                model,
                args.timeout,
                embed=args.embed,
                trace=args.trace,
                fallback_to=args.fallback_to,
                resilience_fixture=args.resilience_fixture,
            )
        )
    except (ConfigurationError, GatewayError) as exc:
        print(str(exc))
        return 2
    except ValueError:
        print("Invalid gateway request options")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
