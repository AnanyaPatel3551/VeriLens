"""Regression tests for 2e95a175 (Round-2 retention) & 4f73fd08 (answer relevance)."""

from __future__ import annotations

import unittest

from verilens.agents.synthesizer import (
    _is_directly_relevant,
    assemble_report,
)
from verilens.schemas import (
    ClaimVerdict,
    ConfidenceBreakdown,
    EvidencePassage,
    EvidenceReference,
    SourceSnapshot,
)


def _conf(score: float, ind: float = 1.0) -> ConfidenceBreakdown:
    return ConfidenceBreakdown(
        relevance=0.9,
        credibility=0.85,
        independence=ind,
        agreement=1.0,
        contradiction_penalty=0.0,
        qualifier_coverage=0.7,
        score=score,
        explanation="test",
    )


class AnswerRelevanceTests(unittest.TestCase):
    def test_distinguishes_direct_answer_from_generic_context(self) -> None:
        q = "Are Server-Sent Events full-duplex like WebSockets?"
        direct = "Server-Sent Events are unidirectional (server to client), unlike full-duplex WebSockets."
        generic = (
            "The advent of HTML5 technologies are re-standardizing the web and paving "
            "the way for a new breed of real-time web applications that use Server-Sent Events."
        )
        self.assertTrue(_is_directly_relevant(q, direct))
        self.assertFalse(_is_directly_relevant(q, generic))

    def test_report_flags_when_supported_claim_is_context_only(self) -> None:
        s1 = SourceSnapshot(
            source_id="src_1",
            origin_type="web",
            title="Source 1",
            url="https://example.org/a",
            canonical_url="https://example.org/a",
            publisher="example.org",
            content_hash="h1",
        )
        s2 = SourceSnapshot(
            source_id="src_2",
            origin_type="web",
            title="Source 2",
            url="https://other.edu/b",
            canonical_url="https://other.edu/b",
            publisher="other.edu",
            content_hash="h2",
        )
        text = "The advent of HTML5 technologies are re-standardizing the web for real-time apps."
        alt_text = "Modern browser standards make push notifications and live feeds practical in web browsers."
        p1 = EvidencePassage(
            passage_id="psg_1",
            source_id="src_1",
            origin_type="web",
            title=s1.title,
            url=s1.url,
            canonical_url=s1.canonical_url,
            publisher=s1.publisher,
            content_hash=s1.content_hash,
            retrieved_at=s1.retrieved_at,
            text=text,
            location="body",
        )
        p2 = EvidencePassage(
            passage_id="psg_2",
            source_id="src_2",
            origin_type="web",
            title=s2.title,
            url=s2.url,
            canonical_url=s2.canonical_url,
            publisher=s2.publisher,
            content_hash=s2.content_hash,
            retrieved_at=s2.retrieved_at,
            text=alt_text,
            location="body",
        )
        cv = ClaimVerdict(
            claim_id="clm_ctx",
            claim_text=text,
            verdict="supported",
            supporting_evidence=(
                EvidenceReference(
                    passage_id="psg_1",
                    source_id="src_1",
                    origin_type="web",
                    canonical_url=s1.canonical_url,
                    publisher=s1.publisher,
                    excerpt=text,
                    stance="supports",
                    relevance=0.9,
                    reason="context",
                ),
                EvidenceReference(
                    passage_id="psg_2",
                    source_id="src_2",
                    origin_type="web",
                    canonical_url=s2.canonical_url,
                    publisher=s2.publisher,
                    excerpt=alt_text,
                    stance="supports",
                    relevance=0.9,
                    reason="context",
                ),
            ),
            independent_origin_count=2,
            independence_notes="2 distinct origins",
            verdict_reason="supported context",
            confidence=_conf(0.9),
        )
        report = assemble_report(
            run_id="r1",
            session_id="s1",
            trace_id=None,
            trace_url=None,
            status="completed",
            question="Are Server-Sent Events full-duplex like WebSockets?",
            sources=[s1, s2],
            passages=[p1, p2],
            claim_verdicts=[cv],
            agent_metrics=[],
            total_tokens=100,
            total_cost_usd=None,
            cost_unavailable_count=0,
            total_latency_seconds=1.0,
            iterations_used=1,
            stop_reason="completed",
            prompt_versions={},
            models_used=["verilens-fast"],
        )
        self.assertTrue(report.citation_validation_passed)
        self.assertIn("related context only", report.summary.lower())
        self.assertTrue(
            any(
                "directly answer the primary question" in lim.lower()
                for lim in report.limitations
            )
        )


if __name__ == "__main__":
    unittest.main()
