"""Synthetic transport tests. These do not demonstrate a live gateway."""

import asyncio
import json
import traceback

import httpx
import pytest
from pydantic import BaseModel, ConfigDict, ValidationError

from verilens.config import load_settings
from verilens.gateway import (
    EmbeddingRequest,
    GatewayError,
    GatewayRequest,
    Message,
    OpenAICompatibleGateway,
)

ENV = {
    "AI_GATEWAY_BASE_URL": "https://gateway.invalid/custom/v1",
    "AI_GATEWAY_API_KEY": "synthetic-secret",
    "LANGFUSE_BASE_URL": "https://trace.invalid",
    "LANGFUSE_PUBLIC_KEY": "synthetic-public",
    "LANGFUSE_SECRET_KEY": "synthetic-trace",
}


def request() -> GatewayRequest:
    return GatewayRequest(
        model="test-route",
        agent="planner",
        messages=(Message(role="user", content="Synthetic question"),),
    )


def response() -> dict[str, object]:
    return {
        "model": "reported-route",
        "choices": [
            {"finish_reason": "stop", "message": {"content": '{"answer": 42}'}}
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    answer: int


def test_success_metadata_and_parallel_calls() -> None:
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == "https://gateway.invalid/custom/v1/chat/completions"
        assert req.headers["Authorization"] == "Bearer synthetic-secret"
        data = json.loads(req.content)
        assert data["model"] == "test-route"
        assert data["max_completion_tokens"] == 512
        assert data["response_format"]["json_schema"]["strict"] is True
        seen.append(req.headers["X-Client-Request-Id"])
        return httpx.Response(200, json=response(), headers={"x-request-id": "gw-123"})

    async def run() -> None:
        async with OpenAICompatibleGateway(
            load_settings(None, environ=ENV),
            supports_json_schema=True,
            transport=httpx.MockTransport(handler),
        ) as client:
            results = await asyncio.gather(
                *[client.complete(request(), output_schema=Answer) for _ in range(2)]
            )
        assert len(set(seen)) == 2
        for result in results:
            assert result.request_id in seen
            assert result.gateway_request_id == "gw-123"
            assert result.structured == Answer(answer=42)
            assert result.usage.total_tokens == 15
            assert result.cost_usd is None
            assert result.project == "verilens" and result.agent == "planner"
            assert result.latency_seconds >= 0

    asyncio.run(run())


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [
        (401, "authentication", False),
        (403, "authorization", False),
        (429, "rate_limit", True),
        (503, "server_error", True),
        (400, "http_error", False),
        (302, "http_error", False),
    ],
)
def test_errors_then_recovery(status: int, code: str, retryable: bool) -> None:
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                status,
                text="synthetic-secret private prompt",
                headers={"location": "https://provider.invalid"},
            )
        return httpx.Response(200, json=response())

    async def run() -> None:
        async with OpenAICompatibleGateway(
            load_settings(None, environ=ENV), transport=httpx.MockTransport(handler)
        ) as client:
            with pytest.raises(GatewayError) as caught:
                await client.complete(request())
            assert caught.value.code == code and caught.value.retryable == retryable
            assert calls == 1  # No internal retry or redirect.
            assert "synthetic-secret" not in "".join(
                traceback.format_exception(caught.value)
            )
            assert caught.value.__context__ is None
            assert (await client.complete(request())).text

    asyncio.run(run())
    assert calls == 2


@pytest.mark.parametrize(
    "failure",
    ["timeout", "transport", "invalid", "large", "refused", "truncated", "schema"],
)
def test_failure_types(failure: str) -> None:
    async def handler(req: httpx.Request) -> httpx.Response:
        if failure == "timeout":
            await asyncio.sleep(0.05)
        if failure == "transport":
            raise httpx.ConnectError("synthetic-secret", request=req)
        if failure == "invalid":
            return httpx.Response(200, content=b"not-json synthetic-secret")
        if failure == "large":
            return httpx.Response(200, content=b"x" * 2_000_001)
        body = response()
        if failure == "refused":
            body["choices"] = [{"message": {"refusal": "cannot answer"}}]
        if failure == "truncated":
            body["choices"] = [{"message": {}, "finish_reason": "length"}]
        if failure == "schema":
            body["choices"] = [{"finish_reason": "stop", "message": {"content": "{}"}}]
        return httpx.Response(200, json=body)

    async def run() -> None:
        async with OpenAICompatibleGateway(
            load_settings(None, environ=ENV),
            timeout_seconds=0.01,
            supports_json_schema=True,
            transport=httpx.MockTransport(handler),
        ) as client:
            with pytest.raises(GatewayError) as caught:
                await client.complete(request(), output_schema=Answer)
        expected = {
            "invalid": "invalid_response",
            "large": "response_too_large",
            "truncated": "incomplete_response",
            "schema": "invalid_response",
        }
        assert caught.value.code == expected.get(failure, failure)
        assert caught.value.__context__ is None
        assert "synthetic-secret" not in str(caught.value)

    asyncio.run(run())


def test_missing_usage_and_schema_capability() -> None:
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        data = response()
        del data["usage"]
        return httpx.Response(200, json=data)

    async def run() -> None:
        async with OpenAICompatibleGateway(
            load_settings(None, environ=ENV), transport=httpx.MockTransport(handler)
        ) as client:
            with pytest.raises(GatewayError, match="structured_output_unsupported"):
                await client.complete(request(), output_schema=Answer)
            assert calls == 0
            result = await client.complete(request())
            assert result.usage.total_tokens is None
            assert result.cost_usd is None

    asyncio.run(run())


def test_invalid_request() -> None:
    with pytest.raises(ValidationError):
        GatewayRequest(model="", agent="planner", messages=())
    with pytest.raises(ValueError):
        OpenAICompatibleGateway(load_settings(None, environ=ENV), timeout_seconds=0)


def test_cancellation() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError

    async def run() -> None:
        async with OpenAICompatibleGateway(
            load_settings(None, environ=ENV), transport=httpx.MockTransport(handler)
        ) as client:
            with pytest.raises(asyncio.CancelledError):
                await client.complete(request())

    asyncio.run(run())


@pytest.mark.parametrize("usage", [{"total_tokens": -1}, {"total_tokens": "15"}, "bad"])
def test_invalid_usage_is_rejected(usage: object) -> None:
    async def run() -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            body = response()
            body["usage"] = usage
            return httpx.Response(200, json=body)

        async with OpenAICompatibleGateway(
            load_settings(None, environ=ENV), transport=httpx.MockTransport(handler)
        ) as client:
            with pytest.raises(GatewayError, match="invalid_response"):
                await client.complete(request())

    asyncio.run(run())


def test_log_contains_only_safe_metadata(caplog: pytest.LogCaptureFixture) -> None:
    import logging

    caplog.set_level(logging.INFO, logger="verilens.gateway")

    async def run() -> None:
        async with OpenAICompatibleGateway(
            load_settings(None, environ=ENV),
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json=response())
            ),
        ) as client:
            await client.complete(request())

    asyncio.run(run())
    record = next(r for r in caplog.records if r.name == "verilens.gateway")
    assert record.__dict__["agent"] == "planner"
    serialized = str(record.__dict__)
    assert "synthetic-secret" not in serialized
    assert "Synthetic question" not in serialized
    assert "answer" not in serialized


def test_embed_success_and_cost_header() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == "https://gateway.invalid/custom/v1/embeddings"
        body = json.loads(req.content)
        assert body == {"model": "embed-route", "input": ["alpha", "beta"]}
        return httpx.Response(
            200,
            json={
                "model": "embed-route",
                "data": [
                    {"index": 1, "embedding": [0.3, 0.4]},
                    {"index": 0, "embedding": [0.1, 0.2]},
                ],
                "usage": {"prompt_tokens": 6, "total_tokens": 6},
            },
            headers={"x-request-id": "emb-1", "x-litellm-response-cost": "0.00025"},
        )

    async def run() -> None:
        async with OpenAICompatibleGateway(
            load_settings(None, environ=ENV),
            transport=httpx.MockTransport(handler),
        ) as client:
            result = await client.embed(
                EmbeddingRequest(
                    model="embed-route", agent="indexer", inputs=("alpha", "beta")
                )
            )
        assert result.vectors == ((0.1, 0.2), (0.3, 0.4))
        assert result.usage.total_tokens == 6
        assert result.cost_usd == pytest.approx(0.00025)
        assert result.gateway_request_id == "emb-1"

    asyncio.run(run())


@pytest.mark.parametrize("bad_cost", ["", "not-a-number", "-0.1", "nan", "inf"])
def test_invalid_cost_header_stays_none(bad_cost: str) -> None:
    async def run() -> None:
        async with OpenAICompatibleGateway(
            load_settings(None, environ=ENV),
            transport=httpx.MockTransport(
                lambda _: httpx.Response(
                    200,
                    json=response(),
                    headers={"x-litellm-response-cost": bad_cost},
                )
            ),
        ) as client:
            result = await client.complete(request())
        assert result.cost_usd is None

    asyncio.run(run())


def test_embed_rejects_mismatched_count_and_nonfinite() -> None:
    async def run(data: list[dict[str, object]]) -> None:
        async with OpenAICompatibleGateway(
            load_settings(None, environ=ENV),
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"model": "e", "data": data})
            ),
        ) as client:
            with pytest.raises(GatewayError, match="invalid_response"):
                await client.embed(
                    EmbeddingRequest(model="e", agent="indexer", inputs=("a",))
                )

    asyncio.run(run([]))
    asyncio.run(run([{"index": 0, "embedding": ["bad"]}]))
    asyncio.run(run([{"index": 2, "embedding": [0.1]}]))
