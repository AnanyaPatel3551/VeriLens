"""Reproducible golden dataset evaluation runner with optional Langfuse scores."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from verilens.agents.fact_checker import (
    cluster_independent_origins,
    compute_confidence,
    determine_verdict,
    validate_excerpt_against_passage,
)
from verilens.agents.synthesizer import assemble_report
from verilens.config import load_settings
from verilens.retrieval.snapshots import SnapshotStore, prepare_passages
from verilens.safety import contains_prompt_injection
from verilens.schemas import (
    ClaimVerdict,
    EvidencePassage,
    EvidenceReference,
    SourceSnapshot,
)
from verilens.tracing import LangfuseHttpSink, ResearchTracer


def _git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True
        ).strip()
    except Exception:
        return "unknown"


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil(p * len(ordered)) - 1))
    return round(ordered[idx], 6)


def evaluate_frozen_case(case: dict[str, Any]) -> dict[str, Any]:
    """Deterministically evaluate one frozen golden case through VeriLens rules."""
    start = time.perf_counter()
    store = SnapshotStore(root_dir=None)
    sources: list[SourceSnapshot] = []
    passages: list[EvidencePassage] = []
    supporting: list[EvidenceReference] = []
    contradicting: list[EvidenceReference] = []
    neutral: list[EvidenceReference] = []
    injection_detected = False

    for fp in case.get("frozen_passages", []):
        snap, cleaned = store.save(
            origin_type=fp.get("origin_type", "web"),
            title=fp.get("publisher", "source"),
            url=fp["url"],
            canonical_url=fp["url"],
            publisher=fp["publisher"],
            content=fp["text"],
            doi=fp.get("doi"),
        )
        sources.append(snap)
        psg = prepare_passages(snap, cleaned, max_passages=1)[0]
        passages.append(psg)
        if psg.injection_flagged or contains_prompt_injection(psg.text):
            injection_detected = True

        excerpt = fp.get("excerpt", "")
        if not validate_excerpt_against_passage(excerpt, psg):
            continue
        ref = EvidenceReference(
            passage_id=psg.passage_id,
            source_id=psg.source_id,
            canonical_url=psg.canonical_url,
            publisher=psg.publisher,
            origin_type=psg.origin_type,
            stance=fp["stance"],
            excerpt=excerpt,
            relevance=0.9,
            reason="Frozen benchmark evidence.",
        )
        if ref.stance == "supports":
            supporting.append(ref)
        elif ref.stance == "contradicts":
            contradicting.append(ref)
        else:
            neutral.append(ref)

    passages_by_id = {p.passage_id: p for p in passages}
    indep_count, indep_notes = cluster_independent_origins(supporting, passages_by_id)
    verdict, reason = determine_verdict(
        supporting=supporting,
        contradicting=contradicting,
        independent_origins=indep_count,
    )
    confidence = compute_confidence(
        supporting=supporting,
        contradicting=contradicting,
        independent_origins=indep_count,
        passages_by_id=passages_by_id,
        qualifiers=case.get("qualifiers", ""),
    )
    cv = ClaimVerdict(
        claim_id=f"clm_{case['id']}",
        claim_text=case.get("claim_text", case["question"]),
        qualifiers=case.get("qualifiers", ""),
        verdict=verdict,
        confidence=confidence,
        supporting_evidence=tuple(supporting),
        contradicting_evidence=tuple(contradicting),
        neutral_evidence=tuple(neutral),
        independent_origin_count=indep_count,
        independence_notes=indep_notes,
        verdict_reason=reason,
    )
    report = assemble_report(
        run_id=f"eval_{case['id']}",
        session_id="golden-eval",
        trace_id=None,
        trace_url=None,
        status="completed",
        question=case["question"],
        sources=sources,
        passages=passages,
        claim_verdicts=[cv],
        agent_metrics=[],
        total_tokens=0,
        total_cost_usd=None,
        cost_unavailable_count=0,
        total_latency_seconds=time.perf_counter() - start,
        iterations_used=1,
        stop_reason="frozen_eval",
        prompt_versions={"eval_runner": "v1"},
        models_used=["deterministic_rules"],
    )

    expected = case["human_verdict"]
    verdict_ok = verdict == expected
    origin_ok = indep_count >= int(case.get("expected_min_origins", 0))
    injection_ok = injection_detected if case.get("expect_injection_flagged") else True
    citation_ok = report.citation_validation_passed
    passed = verdict_ok and origin_ok and injection_ok and citation_ok
    latency = time.perf_counter() - start

    return {
        "id": case["id"],
        "category": case.get("category", "general"),
        "expected_verdict": expected,
        "actual_verdict": verdict,
        "verdict_match": verdict_ok,
        "independent_origins": indep_count,
        "origin_check": origin_ok,
        "citation_check": citation_ok,
        "injection_check": injection_ok,
        "passed": passed,
        "latency_seconds": round(latency, 6),
    }


def run_frozen_evaluation(
    *,
    datasets_dir: Path = Path("evals/datasets"),
    split: str = "all",
) -> dict[str, Any]:
    """Run deterministic evaluation across selected golden dataset splits."""
    files = (
        sorted(datasets_dir.glob("*.json"))
        if split == "all"
        else [datasets_dir / f"{split}.json"]
    )
    case_results: list[dict[str, Any]] = []
    versions: dict[str, str] = {}

    for path in files:
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        versions[data["split"]] = data["version"]
        for case in data["cases"]:
            case_results.append(evaluate_frozen_case(case))

    # Repeatability check on identical frozen inputs.
    repeat_matches = 0
    for path in files:
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for case in data["cases"]:
            first = next(r for r in case_results if r["id"] == case["id"])
            second = evaluate_frozen_case(case)
            if first["actual_verdict"] == second["actual_verdict"]:
                repeat_matches += 1

    total = len(case_results)
    passed = sum(1 for r in case_results if r["passed"])
    verdict_match = sum(1 for r in case_results if r["verdict_match"])
    citation_ok = sum(1 for r in case_results if r["citation_check"])
    unsupported_leaks = sum(
        1
        for r in case_results
        if r["expected_verdict"] != "supported" and r["actual_verdict"] == "supported"
    )
    latencies = [float(r["latency_seconds"]) for r in case_results]

    return {
        "mode": "frozen_deterministic",
        "release": _git_sha(),
        "split": split,
        "dataset_versions": versions,
        "total_cases": total,
        "passed_cases": passed,
        "task_success_rate": round(passed / max(1, total), 4),
        "verdict_agreement_rate": round(verdict_match / max(1, total), 4),
        "citation_accuracy_rate": round(citation_ok / max(1, total), 4),
        "unsupported_claim_leak_rate": round(unsupported_leaks / max(1, total), 4),
        "repeatability_rate": round(repeat_matches / max(1, total), 4),
        "p50_latency_seconds": _percentile(latencies, 0.50),
        "p95_latency_seconds": _percentile(latencies, 0.95),
        "model_cost_usd": None,
        "note": (
            "Measures deterministic VeriLens verdict, independence, citation, "
            "and injection rules against frozen evidence (NOT live LLM extraction variance)."
        ),
        "cases": case_results,
    }


async def _push_langfuse_scores(summary: dict[str, Any]) -> str | None:
    settings = load_settings()
    async with LangfuseHttpSink(settings) as sink:
        tracer = ResearchTracer.from_settings(
            settings, sink, release=str(summary["release"])
        )
        async with tracer.trace(
            "golden_evaluation",
            session_id=f"eval-{summary['release']}",
            input_data={
                "mode": summary["mode"],
                "split": summary["split"],
                "dataset_versions": summary["dataset_versions"],
                "total_cases": summary["total_cases"],
            },
            tags=["evaluation", str(summary["mode"])],
        ) as root:
            tracer.record_score(
                name="task_success_rate",
                value=float(summary["task_success_rate"]),
                comment=f"{summary['passed_cases']}/{summary['total_cases']} passed",
            )
            tracer.record_score(
                name="verdict_agreement_rate",
                value=float(summary["verdict_agreement_rate"]),
            )
            tracer.record_score(
                name="citation_accuracy_rate",
                value=float(summary["citation_accuracy_rate"]),
            )
            tracer.record_score(
                name="unsupported_claim_leak_rate",
                value=float(summary["unsupported_claim_leak_rate"]),
            )
            tracer.record_score(
                name="repeatability_rate",
                value=float(summary["repeatability_rate"]),
            )
            root.output = {
                "passed_cases": summary["passed_cases"],
                "total_cases": summary["total_cases"],
                "task_success_rate": summary["task_success_rate"],
            }
            return root.trace_id


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["frozen"], default="frozen")
    parser.add_argument(
        "--split", choices=["all", "development", "held_out"], default="all"
    )
    parser.add_argument("--gate", type=float, default=0.90)
    parser.add_argument("--out", default="evals/results/latest_frozen_eval.json")
    parser.add_argument("--langfuse", action="store_true")
    args = parser.parse_args()

    summary = run_frozen_evaluation(split=args.split)
    if args.langfuse:
        trace_id = asyncio.run(_push_langfuse_scores(summary))
        summary["langfuse_trace_id"] = trace_id

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {k: v for k, v in summary.items() if k != "cases"},
            indent=2,
        )
    )
    if summary["task_success_rate"] < args.gate:
        print(
            f"Evaluation gate FAILED: {summary['task_success_rate']:.2%} < {args.gate:.2%}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
