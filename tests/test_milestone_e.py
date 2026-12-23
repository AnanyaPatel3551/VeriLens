"""Tests for JSON mode, Unicode verbatim checks, LLM judge, and live eval metrics."""

from __future__ import annotations

import asyncio
import json

import httpx
from pydantic import BaseModel

from verilens.agents.fact_checker import validate_excerpt_against_passage
from verilens.agents.judge import judge_report
from verilens.agents.synthesizer import assemble_report
from verilens.config import load_settings
from verilens.gateway import (
    EmbeddingRequest,
    EmbeddingResult,
    GatewayRequest,
    GatewayResult,
    Message,
    OpenAICompatibleGateway,
    Usage,
)
from verilens.gateway_resilience import ResilientGateway
from verilens.live_eval import compute_live_metrics
from verilens.retrieval.snapshots import SnapshotStore, prepare_passages

ENV = {
    "AI_GATEWAY_BASE_URL": "https://gateway.invalid/v1",
    "AI_GATEWAY_API_KEY": "synthetic-key",
    "LANGFUSE_BASE_URL": "https://trace.invalid",
    "LANGFUSE_PUBLIC_KEY": "synthetic-pub",
    "LANGFUSE_SECRET_KEY": "synthetic-sec",
}


def test_gateway_json_mode_and_temperature_payload() -> None:
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(json.loads(req.content))
        return httpx.Response(
            200,
            json={
                "model": "verilens-fast",
                "choices": [
                    {"finish_reason": "stop", "message": {"content": '{"ok":true}'}}
                ],
                "usage": {
                    "prompt_tokens": 5,
                    "completion_tokens": 3,
                    "total_tokens": 8,
                },
            },
        )

    async def run() -> None:
        async with OpenAICompatibleGateway(
            load_settings(None, environ=ENV), transport=httpx.MockTransport(handler)
        ) as gw:
            await gw.complete(
                GatewayRequest(
                    model="verilens-fast",
                    agent="planner",
                    messages=(Message(role="user", content="hi"),),
                    temperature=0.0,
                    json_mode=True,
                )
            )

    asyncio.run(run())
    assert seen["temperature"] == 0.0
    assert seen["response_format"] == {"type": "json_object"}
    assert "json_mode" not in seen


def test_unicode_punctuation_normalization_still_rejects_fabrication() -> None:
    store = SnapshotStore(root_dir=None)
    snap, content = store.save(
        origin_type="web",
        title="NIST",
        url="https://physics.nist.gov/binary",
        canonical_url="https://physics.nist.gov/binary",
        publisher="nist.gov",
        content="Python’s “tomllib” module reads — but does not write — TOML.",
    )
    psg = prepare_passages(snap, content)[0]
    assert validate_excerpt_against_passage(
        'Python\'s "tomllib" module reads - but does not write - TOML.', psg
    )
    assert not validate_excerpt_against_passage("tomllib writes TOML files fast.", psg)


def test_judge_report_structured_and_non_human_flag() -> None:
    class FakeJudgeGateway:
        async def complete(
            self,
            request: GatewayRequest,
            *,
            output_schema: type[BaseModel] | None = None,
        ) -> GatewayResult:
            return GatewayResult(
                request_id="r",
                gateway_request_id=None,
                requested_model=request.model,
                reported_model="verilens-fast",
                project="verilens",
                agent=request.agent,
                text=json.dumps(
                    {
                        "relevance": 5,
                        "completeness": 4,
                        "grounding": 5,
                        "verdict_reasonableness": 4,
                        "overall_pass": True,
                        "reason": "Grounded and transparent.",
                    }
                ),
                usage=Usage(prompt_tokens=30, completion_tokens=20, total_tokens=50),
                latency_seconds=0.02,
            )

        async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
            raise NotImplementedError

    report = assemble_report(
        run_id="r1",
        session_id="s1",
        trace_id=None,
        trace_url=None,
        status="completed",
        question="Test?",
        sources=[],
        passages=[],
        claim_verdicts=[],
        agent_metrics=[],
        total_tokens=0,
        total_cost_usd=None,
        cost_unavailable_count=0,
        total_latency_seconds=0.1,
        iterations_used=1,
        stop_reason="completed",
        prompt_versions={},
        models_used=["verilens-fast"],
    )

    async def run() -> None:
        res = await judge_report(
            report,
            "Check clarity",
            ResilientGateway(FakeJudgeGateway()),
            model="verilens-fast",
        )
        assert res.overall_pass is True
        assert res.is_human_ground_truth is False
        assert res.tokens_used == 50

    asyncio.run(run())


def test_compute_live_metrics_distinguishes_abstention_and_cost() -> None:
    records = [
        {
            "id": "a",
            "expected_verdict": "supported",
            "primary_verdict": "supported",
            "status": "completed",
            "citation_check": True,
            "unsupported_leak": False,
            "sources_count": 2,
            "total_tokens": 1000,
            "latency_seconds": 20.0,
            "fallback_used": False,
            "judge": {"overall_pass": True},
            "passed": True,
        },
        {
            "id": "b",
            "expected_verdict": "unverified",
            "primary_verdict": "unverified",
            "status": "completed",
            "citation_check": True,
            "unsupported_leak": False,
            "sources_count": 1,
            "total_tokens": 800,
            "latency_seconds": 10.0,
            "fallback_used": True,
            "judge": {"overall_pass": True},
            "passed": True,
        },
        {
            "id": "c",
            "expected_verdict": "supported",
            "primary_verdict": "unverified",
            "status": "completed",
            "citation_check": True,
            "unsupported_leak": False,
            "sources_count": 1,
            "total_tokens": 900,
            "latency_seconds": 12.0,
            "fallback_used": False,
            "judge": {"overall_pass": False},
            "passed": False,
        },
    ]
    m = compute_live_metrics(
        records,
        release="abc1234",
        model="verilens-fast",
        embed_model="verilens-embed",
        split="development",
        dataset_versions={"development": "1.0"},
    )
    assert m["supported_precision"] == 1.0
    assert m["supported_recall"] == 0.5
    assert m["correct_abstention_rate"] == 1.0
    assert m["false_abstention_rate"] == 0.5
    assert m["external_api_cash_spend_usd"] == 0.0
    assert m["model_inference_cost_usd"] is None
    assert m["latency_seconds"]["warm_mean"] == 11.0
