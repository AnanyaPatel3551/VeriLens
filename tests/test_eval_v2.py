"""Regression tests for Phase 1 & 2 claim-aligned evaluation (eval_v2) and suite isolation."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from verilens.eval_runner import run_frozen_evaluation
from verilens.eval_v2 import (
    EVALUATOR_VERSION,
    EvalRunFingerprint,
    aggregate_eval_v2,
    evaluate_claim_aligned_case,
    load_matching_checkpoint,
)
from verilens.schemas import (
    ClaimVerdict,
    ConfidenceBreakdown,
    EvidenceReference,
    ResearchReport,
    SourceSnapshot,
)


def _conf(score: float = 0.85) -> ConfidenceBreakdown:
    return ConfidenceBreakdown(
        relevance=score,
        credibility=score,
        independence=score,
        agreement=score,
        contradiction_penalty=0.0,
        qualifier_coverage=score,
        score=score,
        explanation="test",
    )


def _ref(source_id: str, url: str, publisher: str, excerpt: str) -> EvidenceReference:
    return EvidenceReference(
        passage_id=f"psg_{source_id}",
        source_id=source_id,
        canonical_url=url,
        publisher=publisher,
        origin_type="web",
        stance="supports",
        excerpt=excerpt,
        relevance=0.9,
        reason="test",
    )


def _report(
    claims: list[ClaimVerdict],
    sources: list[SourceSnapshot],
    *,
    citation_ok: bool = True,
) -> ResearchReport:
    return ResearchReport(
        run_id="r1",
        session_id="s1",
        status="completed",
        question="test question",
        summary="",
        verified_findings=(),
        claim_ledger=tuple(claims),
        citations=(),
        sources=tuple(sources),
        verdict_counts={
            "supported": sum(1 for c in claims if c.verdict == "supported"),
            "disputed": sum(1 for c in claims if c.verdict == "disputed"),
            "unverified": sum(1 for c in claims if c.verdict == "unverified"),
        },
        independent_origins_total=len(sources),
        limitations=(),
        agent_metrics=(),
        total_tokens=100,
        total_cost_usd=None,
        cost_unavailable_count=1,
        total_latency_seconds=1.0,
        iterations_used=1,
        stop_reason="completed",
        prompt_versions={},
        models_used=("verilens-fast",),
        citation_validation_passed=citation_ok,
    )


def _src(sid: str, pub: str) -> SourceSnapshot:
    return SourceSnapshot(
        source_id=sid,
        origin_type="web",
        title=pub,
        url=f"https://{pub}/page",
        canonical_url=f"https://{pub}/page",
        publisher=pub,
        content_hash="a" * 64,
    )


class TestClaimAlignedEvaluatorV2(unittest.TestCase):
    def test_sse_002_off_target_true_facts_not_mislabelled_as_leak_but_still_fails(
        self,
    ) -> None:
        case = {
            "id": "sse-002",
            "category": "established_fact",
            "question": "Are Server-Sent Events bidirectional like WebSockets?",
            "claim_text": "Server-Sent Events provide full-duplex client-to-server streaming.",
            "human_verdict": "disputed",
            "expected_min_origins": 0,
        }
        # Two genuinely true corroborated facts that do NOT match the negated target premise.
        off_target = ClaimVerdict(
            claim_id="clm_1",
            claim_text="Mobile browsers support both WebSocket and SSE protocols for push updates.",
            verdict="supported",
            confidence=_conf(),
            supporting_evidence=(
                _ref("s1", "https://mdn.org/sse", "mdn.org", "mobile browsers"),
                _ref(
                    "s2", "https://en.wikipedia.org/wiki/SSE", "en.wikipedia.org", "SSE"
                ),
            ),
            independent_origin_count=2,
            independence_notes="2 distinct origins",
            verdict_reason="supported",
        )
        res = evaluate_claim_aligned_case(
            case,
            _report(
                [off_target], [_src("s1", "mdn.org"), _src("s2", "en.wikipedia.org")]
            ),
        )
        self.assertFalse(res["unsupported_claim_leak"])
        self.assertEqual(res["supported_claim_breakdown"]["valid_off_target_fact"], 1)
        self.assertEqual(res["supported_claim_breakdown"]["unsupported_assertion"], 0)
        # MUST still fail honestly because the target proposition was NOT matched & disputed!
        self.assertFalse(res["passed"])
        self.assertFalse(res["question_directly_answered"])

    def test_empty_report_never_passes_unverified_case(self) -> None:
        case = {
            "id": "ho-012",
            "category": "citation_integrity",
            "question": "Drop hallucinated quote.",
            "claim_text": "Python lists use 1-based indexing by default.",
            "human_verdict": "unverified",
            "expected_min_origins": 0,
        }
        res = evaluate_claim_aligned_case(case, _report([], []))
        self.assertFalse(res["answer_completeness_ok"])
        self.assertFalse(res["passed"])
        self.assertIsNone(res["structural_citation_valid"])
        self.assertIsNone(res["semantic_citation_entailment"])

    def test_true_unsupported_assertion_is_caught(self) -> None:
        case = {
            "id": "units-001",
            "question": "How many bytes are in one mebibyte (MiB)?",
            "claim_text": "One mebibyte (MiB) equals 1,048,576 bytes.",
            "human_verdict": "supported",
            "expected_min_origins": 2,
        }
        bad_claim = ClaimVerdict(
            claim_id="clm_bad",
            claim_text="One mebibyte (MiB) equals 1,048,576 bytes.",
            verdict="supported",
            confidence=_conf(),
            supporting_evidence=(_ref("s1", "https://a.org/1", "a.org", "1 MiB"),),
            independent_origin_count=1,  # Violation: < 2 origins!
            independence_notes="1 origin",
            verdict_reason="bad promotion",
        )
        res = evaluate_claim_aligned_case(
            case, _report([bad_claim], [_src("s1", "a.org")])
        )
        self.assertTrue(res["unsupported_claim_leak"])
        self.assertEqual(res["supported_claim_breakdown"]["unsupported_assertion"], 1)
        self.assertFalse(res["passed"])

    def test_mixed_verdict_report_still_matches_supported_target(self) -> None:
        case = {
            "id": "units-002",
            "question": "How many bytes are in one SI decimal megabyte (MB)?",
            "claim_text": "One SI megabyte (MB) equals 1,000,000 bytes.",
            "human_verdict": "supported",
            "expected_min_origins": 2,
        }
        good = ClaimVerdict(
            claim_id="clm_ok",
            claim_text="One SI megabyte (MB) equals 1,000,000 bytes.",
            verdict="supported",
            confidence=_conf(),
            supporting_evidence=(
                _ref("s1", "https://bipm.org/si", "bipm.org", "1,000,000 bytes"),
                _ref("s2", "https://nist.gov/si", "nist.gov", "1,000,000 bytes"),
            ),
            independent_origin_count=2,
            independence_notes="2 distinct origins",
            verdict_reason="corroborated",
        )
        unrelated_disputed = ClaimVerdict(
            claim_id="clm_other",
            claim_text="Hard drive vendors historically marketed binary capacities differently.",
            verdict="disputed",
            confidence=_conf(0.4),
            independent_origin_count=0,
            independence_notes="disputed",
            verdict_reason="conflict",
        )
        res = evaluate_claim_aligned_case(
            case,
            _report(
                [good, unrelated_disputed],
                [_src("s1", "bipm.org"), _src("s2", "nist.gov")],
            ),
        )
        self.assertTrue(res["passed"])
        self.assertEqual(res["supported_claim_breakdown"]["direct_target_support"], 1)

    def test_fingerprint_rejects_stale_checkpoint_entries(self) -> None:
        fp1 = EvalRunFingerprint(
            evaluator_version=EVALUATOR_VERSION,
            dataset_version="2.0",
            dataset_sha256="abc",
            release_sha="e89dd71",
            prompt_versions={"claim_assessor": "v5"},
            model="verilens-fast",
            embed_model="verilens-embed",
            retrieval_config={"doc_min_similarity": 0.55},
            max_iterations=1,
            max_claims=3,
            assessor_max_completion_tokens=200,
        )
        fp2 = EvalRunFingerprint(
            evaluator_version=EVALUATOR_VERSION,
            dataset_version="2.0",
            dataset_sha256="abc",
            release_sha="e89dd71",
            prompt_versions={"claim_assessor": "v5"},
            model="verilens-fast",
            embed_model="verilens-embed",
            retrieval_config={"doc_min_similarity": 0.55},
            max_iterations=1,
            max_claims=3,
            assessor_max_completion_tokens=300,  # Different token limit!
        )
        rows = [{"id": "c1", "fingerprint": fp1.digest(), "passed": True}]
        reused, skipped = load_matching_checkpoint(rows, fp2)
        self.assertEqual(reused, {})
        self.assertEqual(skipped, 1)

        reused_ok, skipped_ok = load_matching_checkpoint(rows, fp1)
        self.assertIn("c1", reused_ok)
        self.assertEqual(skipped_ok, 0)

        agg = aggregate_eval_v2([], fingerprint=fp2)
        self.assertEqual(agg["total_cases"], 0)


class TestSuiteSeparationAndDraftDataset(unittest.TestCase):
    def test_manifest_covers_all_32_legacy_cases_and_frozen_stays_32_of_32(
        self,
    ) -> None:
        manifest = json.loads(
            Path("evals/suites/suite_manifest.json").read_text(encoding="utf-8")
        )
        suites = manifest["suites"]
        non_frozen = (
            suites["valid_real_world_live_seeds"]["case_ids"]
            + suites["controlled_duplicate_origin_traps"]["case_ids"]
            + suites["controlled_reliability_synthetic"]["case_ids"]
            + suites["adversarial_safety_and_integrity"]["case_ids"]
        )
        self.assertEqual(len(non_frozen), 32)
        self.assertEqual(len(set(non_frozen)), 32)

        # Confirm eval_runner.py ignores subdirectories and stays exactly 32/32!
        summary = run_frozen_evaluation(split="all")
        self.assertEqual(summary["total_cases"], 32)
        self.assertEqual(summary["passed_cases"], 32)

    def test_live_v2_draft_has_32_real_world_cases_no_synthetic_domains(self) -> None:
        draft = json.loads(
            Path("evals/datasets/live_v2/candidates_draft.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(draft["status"], "DRAFT_PENDING_TEAMMATE_REVIEW")
        cases = draft["cases"]
        self.assertEqual(len(cases), 32)
        ids = [c["id"] for c in cases]
        self.assertEqual(len(set(ids)), 32)
        cats: dict[str, int] = {}
        for c in cases:
            self.assertGreaterEqual(len(c["target_propositions"]), 1)
            self.assertEqual(c["review_status"], "PENDING_INDEPENDENT_REVIEW")
            for url in c["reference_urls"]:
                self.assertNotIn("example.org", url)
                self.assertNotIn("example.net", url)
            cats[c["category"]] = cats.get(c["category"], 0) + 1
        self.assertEqual(len(cats), 8)


if __name__ == "__main__":
    unittest.main()
