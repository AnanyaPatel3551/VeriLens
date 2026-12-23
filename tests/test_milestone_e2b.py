"""Targeted regression tests for Milestone E.2b retrieval, selection, and metrics."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from pydantic import BaseModel

from verilens.agents.fact_checker import select_diverse_origin_passages, verify_claim
from verilens.gateway import (
    EmbeddingRequest,
    EmbeddingResult,
    GatewayRequest,
    GatewayResult,
    Usage,
)
from verilens.gateway_resilience import ResilientGateway
from verilens.live_eval import compute_live_metrics, count_relevant_sources
from verilens.retrieval.documents import passes_doc_relevance
from verilens.retrieval.snapshots import SnapshotStore
from verilens.retrieval.web import WebRetriever, shorten_query
from verilens.schemas import (
    AtomicClaim,
    EvidencePassage,
    ResearchReport,
    SourceSnapshot,
)
from verilens.tracing import InMemoryTraceSink, ResearchTracer


def _passage(
    pid: str,
    url: str,
    publisher: str,
    title: str,
    text: str,
) -> EvidencePassage:
    return EvidencePassage(
        passage_id=pid,
        source_id=f"src_{pid}",
        url=url,
        canonical_url=url,
        publisher=publisher,
        title=title,
        origin_type="web",
        text=text,
        location="p1",
        score=1.0,
        content_hash="a" * 64,
        retrieved_at="2026-12-23T00:00:00Z",
    )


class TestDocumentRelevanceFiltering(unittest.TestCase):
    def test_rejects_low_similarity_irrelevant_docs(self) -> None:
        self.assertFalse(
            passes_doc_relevance(
                "How many bytes are in one mebibyte (MiB)?",
                "Source Independence",
                "A claim with only one independent origin remains unverified.",
                0.47,
            )
        )

    def test_rejects_mid_similarity_without_keyword_overlap(self) -> None:
        self.assertFalse(
            passes_doc_relevance(
                "How many bytes are in one mebibyte (MiB)?",
                "Server-Sent Events",
                "SSE streams unidirectional events over HTTP.",
                0.59,
            )
        )

    def test_keeps_relevant_supporting_and_contradicting_docs(self) -> None:
        self.assertTrue(
            passes_doc_relevance(
                "Does HTTP 429 indicate rate limiting?",
                "Retry Policy",
                "HTTP 429 indicates the client hit rate limiting and should back off.",
                0.57,
            )
        )
        self.assertTrue(
            passes_doc_relevance(
                "Does HTTP 429 indicate rate limiting?",
                "Contradicting Note",
                "Some legacy proxies return HTTP 429 for misconfigured quotas rather than rate limits.",
                0.56,
            )
        )

    def test_high_similarity_bypass_works(self) -> None:
        self.assertTrue(
            passes_doc_relevance(
                "What does IEC 80000-13 specify?",
                "Binary Prefix Standard",
                "Powers of two use mebi and gibi prefixes.",
                0.68,
            )
        )


class TestWebQueryReformulation(unittest.IsolatedAsyncioTestCase):
    def test_shorten_query_preserves_entities_numbers_and_versions(self) -> None:
        short = shorten_query(
            "Does Python 3.13 include tomllib in the standard library for reading TOML files?",
            max_terms=4,
        )
        self.assertIn("tomllib", short)
        self.assertIn("TOML", short)

        short_two = shorten_query(
            "Python 3.13 tomllib binary file objects", max_terms=2
        )
        self.assertIn("tomllib", short_two)

        short2 = shorten_query("How many bytes are in one mebibyte (MiB)?", max_terms=2)
        self.assertIn("mebibyte", short2)
        self.assertIn("MiB", short2)

    async def test_rejects_off_topic_single_keyword_openalex_hit(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "en.wikipedia.org":
                return httpx.Response(200, json={"query": {"search": []}})
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Metaheuristic optimization graphs",
                            "doi": "https://doi.org/10.1234/unrelated",
                            "abstract_inverted_index": {
                                "Executed": [0],
                                "in": [1],
                                "Rust": [2],
                                "with": [3],
                                "Python": [4],
                                "frontends.": [5],
                            },
                        }
                    ]
                },
            )

        with TemporaryDirectory() as tmp:
            retriever = WebRetriever(
                snapshot_store=SnapshotStore(Path(tmp)),
                transport=httpx.MockTransport(handler),
                resolve_dns=False,
            )
            passages = await retriever.retrieve(
                "tomllib Python 3.13 TOML",
                top_k=2,
            )
        self.assertEqual(passages, [])

    async def test_bounded_reformulation_recovers_and_traces(self) -> None:
        calls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "en.wikipedia.org":
                if "srsearch" in request.url.params:
                    q = request.url.params["srsearch"]
                    calls.append(f"wiki:{q}")
                    if q.lower().startswith("does python"):
                        return httpx.Response(200, json={"query": {"search": []}})
                    return httpx.Response(
                        200,
                        json={"query": {"search": [{"title": "TOML"}]}},
                    )
                return httpx.Response(
                    200,
                    json={
                        "query": {
                            "pages": {
                                "1": {
                                    "title": "TOML",
                                    "fullurl": "https://en.wikipedia.org/wiki/TOML",
                                    "extract": "Python 3.11+ includes tomllib in the standard library.",
                                }
                            }
                        }
                    },
                )
            calls.append(f"oa:{request.url.params.get('search', '')}")
            return httpx.Response(200, json={"results": []})

        sink = InMemoryTraceSink()
        tracer = ResearchTracer(sink=sink)
        with TemporaryDirectory() as tmp:
            retriever = WebRetriever(
                snapshot_store=SnapshotStore(Path(tmp)),
                transport=httpx.MockTransport(handler),
                resolve_dns=False,
                tracer=tracer,
            )
            async with tracer.trace("web_reform_test"):
                passages = await retriever.retrieve(
                    "Does Python 3.11 include tomllib in the standard library for reading TOML files?",
                    top_k=2,
                )

        self.assertGreaterEqual(len(passages), 1)
        self.assertIn("TOML", passages[0].title)
        self.assertGreaterEqual(len(calls), 3)
        event_names = [
            ev.body.get("name") for ev in sink.events if ev.type == "event-create"
        ]
        self.assertIn("web_query_reformulated", event_names)

    async def test_reformulation_does_not_fabricate_on_zero_results(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "en.wikipedia.org":
                return httpx.Response(200, json={"query": {"search": []}})
            return httpx.Response(200, json={"results": []})

        with TemporaryDirectory() as tmp:
            retriever = WebRetriever(
                snapshot_store=SnapshotStore(Path(tmp)),
                transport=httpx.MockTransport(handler),
                resolve_dns=False,
            )
            passages = await retriever.retrieve(
                "Completely nonexistent fictional entity xyzzy 999999",
                top_k=2,
            )
        self.assertEqual(passages, [])
        self.assertEqual(retriever.last_sources, [])


class TestDistinctOriginSelection(unittest.TestCase):
    def test_prioritizes_distinct_origins_and_keeps_required(self) -> None:
        passages = [
            _passage(
                "p1",
                "https://docs.python.org/3/library/tomllib.html",
                "python.org",
                "tomllib",
                "Python includes tomllib for parsing TOML files.",
            ),
            _passage(
                "p2",
                "https://peps.python.org/pep-0680/",
                "python.org",
                "PEP 680",
                "PEP 680 added tomllib to the Python standard library.",
            ),
            _passage(
                "p3",
                "https://en.wikipedia.org/wiki/TOML",
                "en.wikipedia.org",
                "TOML",
                "Python 3.11 added tomllib for parsing TOML.",
            ),
            _passage(
                "p4",
                "https://realpython.com/python-toml/",
                "realpython.com",
                "Python and TOML",
                "Note: tomllib is read-only and does not write TOML.",
            ),
        ]
        chosen = select_diverse_origin_passages(
            "Does Python include tomllib for reading TOML?",
            passages,
            top_k=3,
            required_ids=("p1",),
        )
        self.assertEqual(len(chosen), 3)
        chosen_ids = [p.passage_id for p in chosen]
        self.assertIn("p1", chosen_ids)
        self.assertIn("p3", chosen_ids)
        self.assertIn("p4", chosen_ids)


class TestHonestLiveMetrics(unittest.TestCase):
    def test_citation_accuracy_is_none_when_zero_citations_exist(self) -> None:
        metrics = compute_live_metrics(
            [
                {
                    "id": "case-1",
                    "expected_verdict": "unverified",
                    "primary_verdict": "unverified",
                    "verdict_counts": {"supported": 0, "disputed": 0, "unverified": 1},
                    "status": "completed",
                    "citation_check": True,
                    "citations_count": 0,
                    "claims_count": 1,
                    "claims_with_citations_count": 0,
                    "unsupported_leak": False,
                    "sources_count": 2,
                    "relevant_sources_count": 0,
                    "independence_violations": 0,
                    "total_tokens": 1000,
                    "latency_seconds": 10.0,
                    "iterations": 1,
                    "retried": False,
                    "fallback_used": False,
                    "passed": True,
                }
            ],
            release="test",
            model="verilens-fast",
            embed_model="verilens-embed",
            split="development",
            dataset_versions={"development": "1.0"},
        )
        self.assertIsNone(metrics["citation_accuracy_rate"])
        self.assertEqual(metrics["citation_accuracy_denominator"], 0)
        self.assertEqual(metrics["citation_coverage_rate"], 0.0)
        self.assertEqual(metrics["retrieval_hit_rate"], 1.0)
        self.assertEqual(metrics["retrieval_relevance_rate"], 0.0)
        self.assertIsNone(metrics["independence_compliance_rate"])

    def test_count_relevant_sources_distinguishes_off_topic_hits(self) -> None:
        report = ResearchReport(
            run_id="r1",
            session_id="s1",
            status="completed",
            question="How many bytes are in one mebibyte (MiB)?",
            summary="",
            verified_findings=(),
            claim_ledger=(),
            citations=(),
            sources=(
                SourceSnapshot(
                    source_id="src1",
                    origin_type="document",
                    title="Server-Sent Events",
                    url="https://example.com/sse",
                    canonical_url="https://example.com/sse",
                    publisher="local",
                    content_hash="a" * 64,
                ),
                SourceSnapshot(
                    source_id="src2",
                    origin_type="web",
                    title="Mebibyte IEC standard",
                    url="https://en.wikipedia.org/wiki/Byte",
                    canonical_url="https://en.wikipedia.org/wiki/Byte",
                    publisher="en.wikipedia.org",
                    content_hash="b" * 64,
                ),
            ),
            verdict_counts={"supported": 0, "disputed": 0, "unverified": 0},
            independent_origins_total=2,
            limitations=(),
            agent_metrics=(),
            total_tokens=0,
            total_cost_usd=None,
            cost_unavailable_count=0,
            total_latency_seconds=1.0,
            iterations_used=1,
            stop_reason="test",
            prompt_versions={},
            models_used=(),
            citation_validation_passed=True,
        )
        self.assertEqual(
            count_relevant_sources(
                "How many bytes are in one mebibyte (MiB)?",
                "Require 1,048,576 bytes.",
                report,
            ),
            1,
        )


class TestLowRelevanceStanceGuard(unittest.IsolatedAsyncioTestCase):
    async def test_low_relevance_contradicts_downgraded_to_neutral(self) -> None:
        passage = _passage(
            "p_irrel",
            "https://doi.org/10.1234/rust",
            "doi.org",
            "Rust optimization",
            "Executed by a Rust core with Python frontends and tomllib mentioned in passing.",
        )

        class LowRelGateway:
            async def complete(
                self,
                request: GatewayRequest,
                *,
                output_schema: type[BaseModel] | None = None,
            ) -> GatewayResult:
                payload = {
                    "stance": "contradicts",
                    "excerpt": "Executed by a Rust core with Python frontends",
                    "relevance": 0.0,
                    "reason": "off-topic",
                }
                return GatewayResult(
                    request_id="req_1",
                    gateway_request_id=None,
                    requested_model=request.model,
                    reported_model=request.model,
                    project="verilens",
                    agent=request.agent,
                    text=json.dumps(payload),
                    usage=Usage(
                        prompt_tokens=10, completion_tokens=10, total_tokens=20
                    ),
                    latency_seconds=0.01,
                )

            async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
                raise NotImplementedError

        verdict, _, _, _ = await verify_claim(
            AtomicClaim(
                claim_id="clm_1",
                text="Python tomllib supports reading TOML files.",
            ),
            [passage],
            ResilientGateway(LowRelGateway()),
            model="verilens-fast",
        )
        self.assertEqual(verdict.verdict, "unverified")
        self.assertEqual(len(verdict.contradicting_evidence), 0)
        self.assertEqual(len(verdict.neutral_evidence), 1)
        self.assertEqual(verdict.neutral_evidence[0].stance, "neutral")


if __name__ == "__main__":
    _ = json.dumps({})
    unittest.main()
