"""Unit tests for Step 4 authoritative retrieval, chunk ranking, unit guards & judge_v2."""

from __future__ import annotations

import json
import unittest

from pydantic import BaseModel

from verilens.agents.fact_checker import (
    has_entity_unit_conflict,
    select_diverse_origin_passages,
)
from verilens.agents.judge_v2 import judge_excerpt_entailment
from verilens.gateway import (
    EmbeddingRequest,
    EmbeddingResult,
    GatewayRequest,
    GatewayResult,
    Usage,
)
from verilens.gateway_resilience import ResilientGateway
from verilens.retrieval.documents import passes_doc_relevance
from verilens.retrieval.snapshots import SnapshotStore, prepare_passages
from verilens.retrieval.web import _is_authoritative_extlink, _is_substantive_content
from verilens.schemas import EvidenceReference


class TestStep4RetrievalAndGuards(unittest.TestCase):
    def test_query_aware_chunk_ranking_finds_deep_sentence(self) -> None:
        filler = "Generic introductory background paragraph without key terms. " * 18
        decisive = (
            "Kernel Architecture: The Linux kernel is written primarily in C "
            "with architecture-specific assembly and Rust components."
        )
        long_doc = (filler + "\n\n") * 5 + decisive
        store = SnapshotStore(root_dir=None)
        snap, cleaned = store.save(
            origin_type="web",
            title="Linux kernel",
            url="https://en.wikipedia.org/wiki/Linux_kernel",
            canonical_url="https://en.wikipedia.org/wiki/Linux_kernel",
            publisher="en.wikipedia.org",
            content=long_doc,
        )
        passages = prepare_passages(
            snap,
            cleaned,
            query="What programming language is the Linux kernel written in C?",
            max_passages=2,
        )
        self.assertTrue(any("written primarily in C" in p.text for p in passages))

    def test_substantive_content_and_extlink_filters(self) -> None:
        self.assertFalse(
            _is_substantive_content(
                "RFC 9110 HTTP Semantics", "RFC 9110 HTTP Semantics"
            )
        )
        self.assertTrue(
            _is_substantive_content(
                "RFC 9110",
                "RFC 9110 defines HTTP/1.1 semantics including status code 404 Not Found and 204 No Content without body.",
            )
        )
        self.assertTrue(
            _is_authoritative_extlink(
                "https://web.stanford.edu/class/cs101/bits-bytes.html"
            )
        )
        self.assertTrue(
            _is_authoritative_extlink("https://datatracker.ietf.org/doc/html/rfc9110")
        )
        self.assertFalse(
            _is_authoritative_extlink(
                "https://web.archive.org/web/2020/https://nist.gov/x"
            )
        )
        self.assertFalse(_is_authoritative_extlink("https://nist.gov/paper.pdf"))
        self.assertFalse(
            _is_authoritative_extlink("https://en.wikipedia.org/wiki/Byte")
        )

    def test_doc_filter_blocks_tomllib_on_pathlib_query(self) -> None:
        self.assertFalse(
            passes_doc_relevance(
                "Does Python pathlib.Path provide cross-platform paths?",
                "Python 3.13 Standard Library tomllib Notes",
                "Python tomllib reads binary TOML files opened in rb mode.",
                0.62,
            )
        )

    def test_entity_unit_conflict_blocks_gib_vs_tib_and_version_mismatch(self) -> None:
        self.assertTrue(
            has_entity_unit_conflict(
                "One tebibyte (TiB) equals 1,099,511,627,776 bytes.",
                "One gibibyte (GiB) equals 1,073,741,824 bytes whereas GB is 1,000,000,000 bytes.",
            )
        )
        self.assertFalse(
            has_entity_unit_conflict(
                "One tebibyte (TiB) equals 1,099,511,627,776 bytes.",
                "One tebibyte (TiB) is 1,099,511,627,776 bytes.",
            )
        )
        self.assertTrue(
            has_entity_unit_conflict(
                "Python 3.12 added feature X.",
                "Python 3.11 added tomllib in the standard library.",
            )
        )

    def test_diverse_origin_selection_reserves_room_for_second_origin(self) -> None:
        store = SnapshotStore(root_dir=None)
        s1, c1 = store.save(
            origin_type="web",
            title="Python docs",
            url="https://docs.python.org/a",
            canonical_url="https://docs.python.org/a",
            publisher="docs.python.org",
            content="tomllib loads binary TOML files.",
        )
        s2, c2 = store.save(
            origin_type="web",
            title="PEP 680",
            url="https://peps.python.org/b",
            canonical_url="https://peps.python.org/b",
            publisher="peps.python.org",
            content="PEP 680 added tomllib for TOML files.",
        )
        s3, c3 = store.save(
            origin_type="web",
            title="Wikipedia",
            url="https://en.wikipedia.org/wiki/TOML",
            canonical_url="https://en.wikipedia.org/wiki/TOML",
            publisher="en.wikipedia.org",
            content="Python tomllib parses binary TOML files.",
        )
        p1 = prepare_passages(s1, c1, max_passages=1)[0]
        p2 = prepare_passages(s2, c2, max_passages=1)[0]
        p3 = prepare_passages(s3, c3, max_passages=1)[0]
        chosen = select_diverse_origin_passages(
            "Does Python tomllib parse binary TOML files?",
            [p1, p2, p3],
            top_k=2,
            required_ids=(p1.passage_id, p2.passage_id),
        )
        pubs = {p.publisher for p in chosen}
        self.assertIn("en.wikipedia.org", pubs)
        self.assertEqual(len(chosen), 2)

    def test_web_retriever_diversity_prevents_single_host_monopoly(self) -> None:
        import asyncio

        import httpx

        from verilens.retrieval.web import WebRetriever

        def handler(req: httpx.Request) -> httpx.Response:
            host = req.url.host
            if host == "developer.mozilla.org":
                if "/api/v1/search" in str(req.url):
                    return httpx.Response(
                        200,
                        json={
                            "documents": [
                                {
                                    "mdn_url": "/en-US/docs/Web/HTTP/Status/404",
                                    "title": "404 Not Found HTTP",
                                    "summary": "HTTP 404 Not Found indicates missing resource on server.",
                                },
                                {
                                    "mdn_url": "/en-US/docs/Web/HTTP/Status/410",
                                    "title": "410 Gone HTTP 404",
                                    "summary": "Related to HTTP 404 Not Found status codes.",
                                },
                            ]
                        },
                    )
                return httpx.Response(
                    200,
                    text="<html><body>HTTP 404 Not Found indicates the server cannot find the requested resource.</body></html>",
                    headers={"content-type": "text/html"},
                )
            if host == "en.wikipedia.org":
                if "list=search" in str(req.url):
                    return httpx.Response(
                        200, json={"query": {"search": [{"title": "HTTP 404"}]}}
                    )
                if "prop=extracts" in str(req.url):
                    return httpx.Response(
                        200,
                        json={
                            "query": {
                                "pages": {
                                    "1": {
                                        "title": "HTTP 404",
                                        "extract": "HTTP 404 Not Found means the requested resource could not be found.",
                                    }
                                }
                            }
                        },
                    )
                return httpx.Response(200, json={"query": {"pages": {}}})
            return httpx.Response(404)

        async def run() -> None:
            ret = WebRetriever(
                snapshot_store=SnapshotStore(root_dir=None),
                transport=httpx.MockTransport(handler),
            )
            await ret.retrieve("HTTP 404 Not Found", top_k=2)
            pubs = {s.publisher for s in ret.last_sources}
            self.assertEqual(len(pubs), 2)
            self.assertIn("developer.mozilla.org", pubs)
            self.assertIn("en.wikipedia.org", pubs)

        asyncio.run(run())


class TestJudgeV2ExcerptEntailment(unittest.IsolatedAsyncioTestCase):
    async def test_judge_v2_evaluates_excerpt_entailment(self) -> None:
        class FakeGW:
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
                    reported_model=request.model,
                    project="verilens",
                    agent=request.agent,
                    text=json.dumps(
                        {"label": "supports", "reason": "Direct confirmation."}
                    ),
                    usage=Usage(
                        prompt_tokens=10, completion_tokens=10, total_tokens=20
                    ),
                    latency_seconds=0.01,
                )

            async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
                raise NotImplementedError

        ref = EvidenceReference(
            passage_id="psg_1",
            source_id="src_1",
            canonical_url="https://ietf.org/rfc9110",
            publisher="ietf.org",
            origin_type="web",
            stance="supports",
            excerpt="404 Not Found indicates target resource missing.",
            relevance=0.9,
            reason="ok",
        )
        res = await judge_excerpt_entailment(
            question="What does HTTP 404 mean?",
            claim_text="HTTP 404 indicates resource not found.",
            qualifiers="RFC 9110",
            ref=ref,
            passage=None,
            gateway=ResilientGateway(FakeGW()),
            model="verilens-fast",
        )
        self.assertTrue(res.agrees_with_claimed_stance)
        self.assertEqual(res.judge_label, "supports")
        self.assertFalse(res.is_human_ground_truth)


if __name__ == "__main__":
    unittest.main()
