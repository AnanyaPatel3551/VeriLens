"""Automated regression tests for Milestone E.3 recovery, caching, and claim focus."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from pydantic import BaseModel

from verilens.agents.fact_checker import extract_atomic_claims, verify_claim
from verilens.gateway import (
    EmbeddingRequest,
    EmbeddingResult,
    GatewayRequest,
    GatewayResult,
    Usage,
)
from verilens.gateway_resilience import ResilientGateway
from verilens.graph import PipelineDependencies, run_research
from verilens.retrieval.snapshots import SnapshotStore
from verilens.retrieval.web import WebRetriever
from verilens.schemas import (
    AtomicClaim,
    EvidencePassage,
    ResearchLimits,
    ResearchRequest,
    SourceSnapshot,
)
from verilens.tracing import InMemoryTraceSink, ResearchTracer


def _make_passage(pid: str, url: str, publisher: str, text: str) -> EvidencePassage:
    return EvidencePassage(
        passage_id=pid,
        source_id=f"src_{pid}",
        url=url,
        canonical_url=url,
        publisher=publisher,
        title=publisher,
        origin_type="web",
        text=text,
        location="p1",
        score=1.0,
        content_hash=pid * 8 if len(pid) == 8 else (pid + "x" * 64)[:64],
        retrieved_at="2026-12-23T00:00:00Z",
    )


class _ScriptedGateway:
    def __init__(self, handler) -> None:
        self._handler = handler

    async def complete(
        self,
        request: GatewayRequest,
        *,
        output_schema: type[BaseModel] | None = None,
    ) -> GatewayResult:
        return GatewayResult(
            request_id="req_test",
            gateway_request_id=None,
            requested_model=request.model,
            reported_model=request.model,
            project="verilens",
            agent=request.agent,
            text=json.dumps(self._handler(request)),
            usage=Usage(prompt_tokens=15, completion_tokens=15, total_tokens=30),
            latency_seconds=0.005,
        )

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        raise NotImplementedError


class _StaticRetriever:
    def __init__(self, by_round: list[list[EvidencePassage]]) -> None:
        self._by_round = by_round
        self.calls: list[str] = []
        self.last_sources: list[SourceSnapshot] = []

    async def retrieve(self, query: str, *, filters=None, top_k: int = 5):
        self.calls.append(query)
        idx = min(len(self.calls) - 1, len(self._by_round) - 1)
        passages = self._by_round[idx]
        self.last_sources = [
            SourceSnapshot(
                source_id=p.source_id,
                origin_type=p.origin_type,
                title=p.title,
                url=p.url,
                canonical_url=p.canonical_url,
                publisher=p.publisher,
                content_hash=p.content_hash,
            )
            for p in passages
        ]
        return passages


class TestClaimExtractorV3(unittest.IsolatedAsyncioTestCase):
    async def test_accepts_null_qualifiers_and_rejects_short_fragments(self) -> None:
        p = _make_passage(
            "p1",
            "https://example.org/sse",
            "example.org",
            "Server-Sent Events use the text/event-stream media type over HTTP/1.1.",
        )

        def handler(_req: GatewayRequest):
            return {
                "claims": [
                    {
                        "text": "text/event-stream",
                        "qualifiers": None,
                        "passage_ids": ["p1"],
                    },
                    {
                        "text": "Server-Sent Events use the text/event-stream media type.",
                        "qualifiers": None,
                        "passage_ids": ["p1"],
                    },
                ]
            }

        claims, _, _, fallback = await extract_atomic_claims(
            "What MIME type do Server-Sent Events use?",
            [p],
            ResilientGateway(_ScriptedGateway(handler)),
            model="verilens-fast",
            limits=ResearchLimits(max_claims=3),
        )
        self.assertFalse(fallback)
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0].qualifiers, "")
        self.assertIn("text/event-stream media type", claims[0].text)


class TestBoundedRecoveryLoop(unittest.IsolatedAsyncioTestCase):
    async def test_supported_claim_does_not_trigger_second_round(self) -> None:
        p1 = _make_passage(
            "p1",
            "https://nist.gov/binary",
            "nist.gov",
            "One mebibyte equals 1,048,576 bytes.",
        )
        p2 = _make_passage(
            "p2",
            "https://en.wikipedia.org/wiki/Byte",
            "en.wikipedia.org",
            "Under the IEC 80000-13 binary prefix convention, historians and standards bodies agree that One mebibyte equals 1,048,576 bytes. Powers of two distinguish it from decimal megabytes used on storage drives.",
        )
        web = _StaticRetriever([[p1]])
        doc = _StaticRetriever([[p2]])

        def handler(req: GatewayRequest):
            if req.agent == "planner":
                return {
                    "sub_questions": [{"id": "sq_1", "text": "MiB in bytes"}],
                    "web_queries": ["mebibyte bytes"],
                    "document_queries": ["mebibyte bytes"],
                }
            if req.agent == "claim_extractor":
                return {
                    "claims": [
                        {
                            "text": "One mebibyte equals 1,048,576 bytes.",
                            "qualifiers": "",
                            "passage_ids": ["p1"],
                        }
                    ]
                }
            return {
                "stance": "supports",
                "excerpt": "One mebibyte equals 1,048,576 bytes.",
                "relevance": 0.95,
                "reason": "Direct match.",
            }

        deps = PipelineDependencies(
            gateway=ResilientGateway(_ScriptedGateway(handler)),
            web_retriever=web,
            doc_retriever=doc,
            primary_model="verilens-fast",
            fast_model="verilens-fast",
        )
        report = await run_research(
            ResearchRequest(
                question="How many bytes are in one mebibyte?",
                limits=ResearchLimits(max_iterations=2, max_claims=2),
            ),
            deps,
        )
        self.assertEqual(report.iterations_used, 1)
        self.assertEqual(report.verdict_counts["supported"], 1)
        # Round 1 planner queries only — no round 2 follow-up triggered!
        self.assertEqual(
            sum(1 for m in report.agent_metrics if m.agent == "web_search"), 1
        )

    async def test_weak_claim_triggers_targeted_research_and_stops_at_limit(
        self,
    ) -> None:
        p1 = _make_passage(
            "p1",
            "https://docs.python.org/3/library/tomllib.html",
            "python.org",
            "tomllib loads binary TOML files opened in rb mode.",
        )
        p2 = _make_passage(
            "p2",
            "https://peps.python.org/pep-0680/",
            "python.org",
            "PEP 680 states tomllib loads binary TOML files opened in rb mode.",
        )
        # Same python.org origin in round 2 must NOT satisfy independence.
        web = _StaticRetriever([[p1], [p2]])
        doc = _StaticRetriever([[], []])
        sink = InMemoryTraceSink()
        tracer = ResearchTracer(sink=sink)

        def handler(req: GatewayRequest):
            if req.agent == "planner":
                return {
                    "sub_questions": [{"id": "sq_1", "text": "tomllib rb"}],
                    "web_queries": ["initial broad python query"],
                    "document_queries": ["initial broad doc query"],
                }
            if req.agent == "claim_extractor":
                return {
                    "claims": [
                        {
                            "text": "Python tomllib loads binary TOML files in rb mode.",
                            "qualifiers": "",
                            "passage_ids": ["p1"],
                        }
                    ]
                }
            return {
                "stance": "supports",
                "excerpt": "tomllib loads binary TOML files opened in rb mode.",
                "relevance": 0.9,
                "reason": "Direct match.",
            }

        deps = PipelineDependencies(
            gateway=ResilientGateway(_ScriptedGateway(handler)),
            web_retriever=web,
            doc_retriever=doc,
            primary_model="verilens-fast",
            fast_model="verilens-fast",
            tracer=tracer,
        )
        report = await run_research(
            ResearchRequest(
                question="Does Python tomllib load binary TOML files?",
                limits=ResearchLimits(max_iterations=2, max_claims=2),
            ),
            deps,
        )
        self.assertEqual(report.iterations_used, 2)
        self.assertEqual(
            sum(1 for m in report.agent_metrics if m.agent == "web_search"), 2
        )
        self.assertIn("tomllib", web.calls[-1])
        # Duplicate python.org subdomains still collapse to 1 origin -> unverified!
        self.assertEqual(report.verdict_counts["supported"], 0)
        self.assertEqual(report.verdict_counts["unverified"], 1)
        self.assertIn("1 independent origin", report.claim_ledger[0].missing_evidence)
        event_names = [
            ev.body.get("name") for ev in sink.events if ev.type == "event-create"
        ]
        self.assertIn("research_recovery_round", event_names)

    async def test_verify_claim_sets_missing_evidence_on_zero_hits(self) -> None:
        cv, _, _, _ = await verify_claim(
            AtomicClaim(claim_id="clm_x", text="Unverified claim text here."),
            [],
            ResilientGateway(_ScriptedGateway(lambda _r: {})),
            model="verilens-fast",
        )
        self.assertEqual(cv.verdict, "unverified")
        self.assertEqual(cv.independent_origin_count, 0)


class TestWebRetrieverResilience(unittest.IsolatedAsyncioTestCase):
    async def test_retries_429_does_not_retry_404_and_uses_ttl_cache(self) -> None:
        wiki_calls = 0
        oa_calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal wiki_calls, oa_calls
            if request.url.host == "en.wikipedia.org":
                wiki_calls += 1
                if "srsearch" in request.url.params:
                    if wiki_calls == 1:
                        return httpx.Response(
                            503, headers={"Retry-After": "0.05"}, json={}
                        )
                    return httpx.Response(
                        200, json={"query": {"search": [{"title": "Mebibyte"}]}}
                    )
                return httpx.Response(
                    200,
                    json={
                        "query": {
                            "pages": {
                                "1": {
                                    "title": "Mebibyte",
                                    "extract": "One mebibyte equals 1,048,576 bytes.",
                                }
                            }
                        }
                    },
                )
            if request.url.host == "api.openalex.org":
                oa_calls += 1
            return httpx.Response(404, json={})

        with TemporaryDirectory() as tmp:
            retriever = WebRetriever(
                snapshot_store=SnapshotStore(Path(tmp)),
                transport=httpx.MockTransport(handler),
                resolve_dns=False,
                retry_attempts=2,
                retry_base_delay=0.01,
            )
            first = await retriever.retrieve("mebibyte bytes", top_k=2)
            self.assertGreaterEqual(len(first), 1)
            self.assertEqual(oa_calls, 1)  # 404 is NOT retried!
            self.assertIn("openalex:http_404", retriever.last_errors)

            hits_before = retriever.cache_hits
            second = await retriever.retrieve("mebibyte bytes", top_k=2)
            self.assertGreaterEqual(len(second), 1)
            self.assertGreater(retriever.cache_hits, hits_before)

    async def test_429_triggers_cooldown_and_crossref_fallback(self) -> None:
        oa_calls = 0
        cr_calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal oa_calls, cr_calls
            if request.url.host == "en.wikipedia.org":
                return httpx.Response(200, json={"query": {"search": []}})
            if request.url.host == "api.openalex.org":
                oa_calls += 1
                return httpx.Response(
                    429, headers={"Retry-After": "30"}, json={"error": "rate limit"}
                )
            if request.url.host == "api.crossref.org":
                cr_calls += 1
                return httpx.Response(
                    200,
                    json={
                        "message": {
                            "items": [
                                {
                                    "title": ["Binary prefix and mebibyte bytes"],
                                    "DOI": "10.1000/test-mib",
                                    "publisher": "Test Society",
                                    "abstract": "<p>One mebibyte equals 1,048,576 bytes.</p>",
                                }
                            ]
                        }
                    },
                )
            return httpx.Response(404)

        with TemporaryDirectory() as tmp:
            retriever = WebRetriever(
                snapshot_store=SnapshotStore(Path(tmp)),
                transport=httpx.MockTransport(handler),
                resolve_dns=False,
                retry_attempts=2,
                retry_base_delay=0.01,
            )
            first = await retriever.retrieve("mebibyte bytes", top_k=2)
            self.assertGreaterEqual(len(first), 1)
            self.assertEqual(oa_calls, 1)  # Immediately cooled down on 429!
            self.assertGreaterEqual(cr_calls, 1)
            # Second query skips OpenAlex immediately via cooldown circuit-breaker.
            await retriever.retrieve("gigabyte bytes", top_k=2)
            self.assertEqual(oa_calls, 1)
            self.assertGreaterEqual(retriever.cooldown_skips, 1)


if __name__ == "__main__":
    unittest.main()
