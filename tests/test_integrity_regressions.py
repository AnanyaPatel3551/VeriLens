"""Offline checks of origin grouping and claim-to-passage citation binding."""

from itertools import permutations
from unittest import TestCase

from verilens.agents.fact_checker import cluster_independent_origins
from verilens.agents.synthesizer import assemble_report, validate_report_citations
from verilens.schemas import (
    ClaimVerdict,
    ConfidenceBreakdown,
    EvidencePassage,
    EvidenceReference,
    ResearchReport,
    SourceSnapshot,
)


def _source(sid: str, domain: str, doi: str) -> SourceSnapshot:
    url = f"https://{domain}/{sid}"
    return SourceSnapshot(
        source_id=sid,
        origin_type="web",
        title=sid,
        publisher=domain,
        url=url,
        canonical_url=url,
        content_hash=sid * 64,
        doi=doi,
    )


def _passage(s: SourceSnapshot, text: str) -> EvidencePassage:
    return EvidencePassage(
        **s.model_dump(
            include={
                "source_id",
                "origin_type",
                "title",
                "publisher",
                "url",
                "canonical_url",
                "content_hash",
                "doi",
                "retrieved_at",
            }
        ),
        passage_id=f"p{s.source_id}",
        text=text,
        location="intro",
    )


def _ref(p: EvidencePassage) -> EvidenceReference:
    return EvidenceReference(
        passage_id=p.passage_id,
        source_id=p.source_id,
        canonical_url=p.canonical_url,
        publisher=p.publisher,
        origin_type=p.origin_type,
        stance="supports",
        excerpt=p.text,
        relevance=0.95,
        reason="Synthetic test passage",
    )


class TestEvidenceIntegrity(TestCase):
    def setUp(self) -> None:
        self.sources = [
            _source("a", "alpha.example", "10.1000/one"),
            _source("b", "beta.example", "10.1000/two"),
            _source("c", "alpha.example", "10.1000/two"),
        ]
        texts = (
            "Orion listens for incoming requests on port 1234.",
            "The default Orion port is 1234.",
            "The release notes mention the Orion license.",
        )
        self.ps = [_passage(s, t) for s, t in zip(self.sources, texts, strict=True)]
        self.index = {p.passage_id: p for p in self.ps}
        self.refs = tuple(_ref(p) for p in self.ps)

    def _report(self, refs: tuple[EvidenceReference, ...]) -> ResearchReport:
        entry = ClaimVerdict(
            claim_id="orion",
            claim_text="Orion uses port 1234.",
            verdict="supported",
            independent_origin_count=2,
            independence_notes="synthetic",
            verdict_reason="synthetic",
            supporting_evidence=refs,
            confidence=ConfidenceBreakdown(
                relevance=1.0,
                credibility=1.0,
                independence=1.0,
                agreement=1.0,
                contradiction_penalty=0.0,
                qualifier_coverage=1.0,
                score=1.0,
                explanation="test",
            ),
        )
        return assemble_report(
            run_id="r",
            session_id="s",
            trace_id=None,
            trace_url=None,
            status="completed",
            question="Which port does Orion use?",
            sources=self.sources,
            passages=self.ps,
            claim_verdicts=[entry],
            agent_metrics=[],
            total_tokens=0,
            total_cost_usd=None,
            cost_unavailable_count=0,
            total_latency_seconds=0.0,
            iterations_used=1,
            stop_reason="completed",
            prompt_versions={},
            models_used=[],
        )

    def test_bridge_across_domain_and_doi_is_order_invariant(self) -> None:
        outcomes = {
            cluster_independent_origins(order, self.index)
            for order in permutations(self.refs)
        }
        self.assertEqual({n for n, _ in outcomes}, {1})
        self.assertEqual(len(outcomes), 1)

    def test_distinct_origins_still_pass(self) -> None:
        report = self._report(self.refs[:2])
        self.assertEqual(report.status, "completed")
        self.assertTrue(report.citation_validation_passed)
        self.assertEqual(report.verified_findings[0].citation_ids, ("S1", "S2"))

    def test_unrelated_registered_or_missing_citation_fails(self) -> None:
        report = self._report(self.refs[:2])
        for ids in (("S3",), (), ("S1",), ("S1", "S2", "S3")):
            with self.subTest(ids=ids):
                bad = report.verified_findings[0].model_copy(
                    update={"citation_ids": ids}
                )
                edited = report.model_copy(update={"verified_findings": (bad,)})
                self.assertFalse(validate_report_citations(edited, self.index)[0])

    def test_misbound_passage_with_real_excerpt_fails_closed(self) -> None:
        ref = self.refs[0].model_copy(update={"source_id": "c"})
        report = self._report((ref, self.refs[1]))
        self.assertFalse(report.citation_validation_passed)
        self.assertFalse(report.verified_findings)
        self.assertNotIn("1234", report.summary)
        self.assertEqual(report.status, "failed")

    def test_overstated_origin_count_fails_closed(self) -> None:
        report = self._report(self.refs)
        self.assertFalse(report.citation_validation_passed)
        self.assertFalse(report.verified_findings)
