"""Tests for Langfuse tracing, secret/PII redaction, and parallel context."""

import asyncio
import json

import httpx

from verilens.config import load_settings
from verilens.tracing import (
    InMemoryTraceSink,
    LangfuseHttpSink,
    ResearchTracer,
    redact_value,
    trace_url,
)

ENV = {
    "AI_GATEWAY_BASE_URL": "https://gateway.invalid/v1",
    "AI_GATEWAY_API_KEY": "gw-secret-value-1234",
    "LANGFUSE_BASE_URL": "http://localhost:3000",
    "LANGFUSE_PUBLIC_KEY": "pk-lf-synthetic-pub",
    "LANGFUSE_SECRET_KEY": "sk-lf-synthetic-sec",
}


def test_redact_value_scrubs_secrets_and_synthetic_pii() -> None:
    payload = {
        "Authorization": "Bearer supersecrettoken123",
        "nested": {
            "note": "Contact jane.doe@example.org or 555-123-4567, SSN 123-45-6789",
            "leaked": "key is sk-abcdefghijkl and gw-secret-value-1234",
        },
        "api_key": "should-never-appear",
    }
    cleaned = redact_value(payload, extra_secrets=("gw-secret-value-1234",))
    serialized = json.dumps(cleaned)
    for forbidden in (
        "supersecrettoken123",
        "jane.doe@example.org",
        "555-123-4567",
        "123-45-6789",
        "sk-abcdefghijkl",
        "gw-secret-value-1234",
        "should-never-appear",
    ):
        assert forbidden not in serialized
    assert cleaned["Authorization"] == "[REDACTED]"
    assert cleaned["api_key"] == "[REDACTED]"


def test_parallel_context_propagation_and_missing_cost() -> None:
    sink = InMemoryTraceSink()
    tracer = ResearchTracer(sink, secrets=("gw-secret-value-1234",), release="v0.1")

    async def worker(name: str) -> None:
        async with tracer.span(name, kind="agent") as sp:
            await asyncio.sleep(0.01)
            tracer.record_generation(
                name=f"{name}.llm",
                model="verilens-fast",
                input_data="Bearer secretvalue999",
                output_data="ok",
                prompt_tokens=4,
                completion_tokens=2,
                total_tokens=6,
                cost_usd=None,
            )
            sp.output = {"done": True}

    async def run() -> None:
        async with tracer.trace(
            "research", session_id="sess-1", input_data="q?"
        ) as root:
            await asyncio.gather(worker("web_search"), worker("doc_search"))
            tracer.record_score(name="citation_accuracy", value=1.0)
            root.output = {"status": "ok"}

    asyncio.run(run())

    spans = {e.body["name"]: e.body for e in sink.events if e.type == "span-create"}
    gens = {
        e.body["name"]: e.body for e in sink.events if e.type == "generation-create"
    }
    assert set(spans) == {"web_search", "doc_search"}
    assert gens["web_search.llm"]["parentObservationId"] == spans["web_search"]["id"]
    assert gens["doc_search.llm"]["parentObservationId"] == spans["doc_search"]["id"]
    assert gens["web_search.llm"]["traceId"] == gens["doc_search.llm"]["traceId"]
    assert "totalCost" not in gens["web_search.llm"]["usage"]
    assert gens["web_search.llm"]["metadata"]["cost_status"] == "unavailable"
    assert "secretvalue999" not in json.dumps(gens["web_search.llm"])
    assert any(e.type == "score-create" for e in sink.events)


def test_http_sink_posts_batch_and_survives_export_failure() -> None:
    captured: list[dict[str, object]] = []

    def ok_handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == "http://localhost:3000/api/public/ingestion"
        assert req.headers["Authorization"].startswith("Basic ")
        captured.append(json.loads(req.content))
        return httpx.Response(207, json={"successes": [], "errors": []})

    def fail_handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    settings = load_settings(None, environ=ENV)

    async def run() -> None:
        async with LangfuseHttpSink(
            settings, transport=httpx.MockTransport(ok_handler)
        ) as sink:
            tracer = ResearchTracer.from_settings(settings, sink)
            async with tracer.trace("t1", input_data="test"):
                pass
            assert tracer.export_failures == 0

        async with LangfuseHttpSink(
            settings, transport=httpx.MockTransport(fail_handler)
        ) as bad_sink:
            tracer = ResearchTracer.from_settings(settings, bad_sink)
            async with tracer.trace("t2", input_data="test"):
                pass
            assert tracer.export_failures == 1
            assert bad_sink.export_failures == 1

    asyncio.run(run())
    assert len(captured) == 1
    assert captured[0]["batch"]
    assert (
        trace_url("http://localhost:3000/", "abc") == "http://localhost:3000/trace/abc"
    )
