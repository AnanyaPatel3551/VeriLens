"""Explicit fixture or live smoke check for the OpenAI-compatible adapter."""

import argparse
import asyncio
import json
import os

import httpx

from verilens.config import ConfigurationError, load_settings
from verilens.gateway import (
    GatewayError,
    GatewayRequest,
    Message,
    OpenAICompatibleGateway,
)


async def run(fixture: bool, model: str, timeout: float) -> int:
    """Send a small probe and print usage only, excluding response content."""
    transport = None
    if fixture:
        settings = load_settings(
            None,
            environ={
                "AI_GATEWAY_BASE_URL": "https://gateway.example.invalid/v1",
                "AI_GATEWAY_API_KEY": "synthetic-key",
                "LANGFUSE_BASE_URL": "https://trace.example.invalid",
                "LANGFUSE_PUBLIC_KEY": "synthetic-public",
                "LANGFUSE_SECRET_KEY": "synthetic-secret",
            },
        )
        transport = httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "model": model,
                    "choices": [
                        {"finish_reason": "stop", "message": {"content": "OK"}}
                    ],
                    "usage": {
                        "prompt_tokens": 5,
                        "completion_tokens": 1,
                        "total_tokens": 6,
                    },
                },
                headers={"x-request-id": "fixture-request"},
            )
        )
    else:
        settings = load_settings()
    async with OpenAICompatibleGateway(
        settings, timeout_seconds=timeout, transport=transport
    ) as client:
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fixture", action="store_true")
    mode.add_argument("--live", action="store_true")
    parser.add_argument("--protocol", choices=["openai-chat"], required=True)
    parser.add_argument("--model", default=os.getenv("AI_GATEWAY_MODEL"))
    parser.add_argument("--timeout", type=float, default=30)
    args = parser.parse_args()
    model = args.model or ("fixture-route" if args.fixture else None)
    if not model or not 0 < args.timeout <= 300:
        parser.error("A model route and timeout between 0 and 300 are required")
    try:
        return asyncio.run(run(args.fixture, model, args.timeout))
    except (ConfigurationError, GatewayError) as exc:
        print(str(exc))
        return 2
    except ValueError:
        print("Invalid gateway request options")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
