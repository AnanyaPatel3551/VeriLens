"""Resumable live end-to-end evaluation runner executing the real VeriLens graph."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from verilens.agents.fact_checker import (
    CLAIM_ASSESSOR_PROMPT_VERSION,
    CLAIM_EXTRACTOR_PROMPT_VERSION,
)
from verilens.agents.judge import JUDGE_PROMPT_VERSION, judge_report
from verilens.agents.planner import PLANNER_PROMPT_VERSION
from verilens.cli import _postgres_dsn
from verilens.config import load_settings
from verilens.gateway import OpenAICompatibleGateway
from verilens.gateway_resilience import (
    BudgetLimits,
    ResilientGateway,
    RetryPolicy,
    RunBudget,
)
from verilens.graph import PipelineDependencies, run_research
from verilens.retrieval.documents import (
    DEFAULT_HIGH_SIMILARITY_BYPASS,
    DEFAULT_MIN_SIMILARITY,
    PgVectorDocumentStore,
    extract_content_tokens,
)
from verilens.retrieval.web import WebRetriever
from verilens.schemas import ResearchLimits, ResearchReport, ResearchRequest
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
    return round(ordered[idx], 3)


def _load_dotenv_if_needed() -> None:
    env_path = Path(".env")
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8-sig").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def _stem_tokens(tokens: set[str]) -> set[str]:
    stemmed: set[str] = set()
    for tok in tokens:
        stemmed.add(tok)
        if len(tok) >= 4 and tok.endswith("s"):
            stemmed.add(tok[:-1])
    return stemmed


def count_relevant_sources(question: str, criteria: str, report: ResearchReport) -> int:
    """Count retrieved sources sharing meaningful keywords with the question/criteria."""
    q_tokens = _stem_tokens(extract_content_tokens(f"{question} {criteria}"))
    if not q_tokens:
        return len(report.sources)
    excerpts_by_source: dict[str, list[str]] = {}
    for cv in report.claim_ledger:
        for ref in (
            *cv.supporting_evidence,
            *cv.contradicting_evidence,
            *cv.neutral_evidence,
        ):
            excerpts_by_source.setdefault(ref.source_id, []).append(ref.excerpt)
    relevant = 0
    for src in report.sources:
        snippet = " ".join(excerpts_by_source.get(src.source_id, ()))
        haystack = _stem_tokens(
            extract_content_tokens(f"{src.title} {src.publisher} {src.url} {snippet}")
        )
        if q_tokens & haystack:
            relevant += 1
    return relevant


def compute_live_metrics(
    records: list[dict[str, Any]],
    *,
    release: str,
    model: str,
    embed_model: str,
    split: str,
    dataset_versions: dict[str, str],
    retrieval_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Aggregate rigorous per-case & portfolio metrics with explicit denominators."""
    total = len(records)
    if total == 0:
        return {"total_cases": 0, "error": "No cases evaluated."}

    passed = sum(1 for r in records if r.get("passed"))
    completed = sum(1 for r in records if r.get("status") == "completed")
    retrieval_hits = sum(1 for r in records if r.get("sources_count", 0) > 0)
    relevant_hits = sum(1 for r in records if r.get("relevant_sources_count", 0) > 0)
    unsupported_leaks = sum(1 for r in records if r.get("unsupported_leak"))

    # Citation accuracy is only defined when at least one citation/evidence ref exists.
    cited_cases = [r for r in records if int(r.get("citations_count", 0)) > 0]
    citation_ok = sum(1 for r in cited_cases if r.get("citation_check"))
    total_claims = sum(int(r.get("claims_count", 0)) for r in records)
    claims_with_citations = sum(
        int(r.get("claims_with_citations_count", 0)) for r in records
    )

    total_supported_verdicts = sum(
        int((r.get("verdict_counts") or {}).get("supported", 0)) for r in records
    )
    independence_violations = sum(
        int(r.get("independence_violations", 0)) for r in records
    )

    # Precision / recall on cases expecting 'supported' vs non-supported.
    tp = sum(
        1
        for r in records
        if r["expected_verdict"] == "supported" and r["primary_verdict"] == "supported"
    )
    fp = sum(
        1
        for r in records
        if r["expected_verdict"] != "supported" and r["primary_verdict"] == "supported"
    )
    fn = sum(
        1
        for r in records
        if r["expected_verdict"] == "supported" and r["primary_verdict"] != "supported"
    )
    verdict_exact = sum(
        1 for r in records if r["primary_verdict"] == r["expected_verdict"]
    )
    expected_unverified = [r for r in records if r["expected_verdict"] == "unverified"]
    correct_abstention = sum(
        1 for r in expected_unverified if r["primary_verdict"] == "unverified"
    )
    expected_supported = [r for r in records if r["expected_verdict"] == "supported"]
    false_abstention = sum(
        1 for r in expected_supported if r["primary_verdict"] == "unverified"
    )

    latencies = [float(r["latency_seconds"]) for r in records]
    warm_latencies = [
        float(r["latency_seconds"]) for idx, r in enumerate(records) if idx > 0
    ]
    tokens = [int(r.get("total_tokens", 0)) for r in records]
    judge_records = [r["judge"] for r in records if r.get("judge")]
    judge_passes = sum(1 for j in judge_records if j.get("overall_pass"))
    fallback_count = sum(1 for r in records if r.get("fallback_used"))
    retry_count = sum(
        1 for r in records if r.get("retried") or int(r.get("iterations", 1)) > 1
    )

    return {
        "mode": "live_end_to_end",
        "executed_at": datetime.now(UTC)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z"),
        "release": release,
        "split": split,
        "dataset_versions": dataset_versions,
        "model": model,
        "embed_model": embed_model,
        "retrieval_config": retrieval_config
        or {
            "doc_min_similarity": DEFAULT_MIN_SIMILARITY,
            "doc_high_similarity_bypass": DEFAULT_HIGH_SIMILARITY_BYPASS,
            "doc_require_keyword_overlap": True,
            "web_query_reformulation": "bounded_2_step",
        },
        "prompt_versions": {
            "planner": PLANNER_PROMPT_VERSION,
            "claim_extractor": CLAIM_EXTRACTOR_PROMPT_VERSION,
            "claim_assessor": CLAIM_ASSESSOR_PROMPT_VERSION,
            "judge": JUDGE_PROMPT_VERSION,
        },
        "total_cases": total,
        "completed_runs": completed,
        "passed_cases": passed,
        "task_success_rate": round(passed / total, 4),
        "verdict_agreement_rate": round(verdict_exact / total, 4),
        "supported_precision": round(tp / (tp + fp), 4) if (tp + fp) > 0 else None,
        "supported_recall": round(tp / (tp + fn), 4) if (tp + fn) > 0 else None,
        "supported_tp_fp_fn": {"tp": tp, "fp": fp, "fn": fn},
        "citation_accuracy_rate": (
            round(citation_ok / len(cited_cases), 4) if cited_cases else None
        ),
        "citation_accuracy_denominator": len(cited_cases),
        "citation_coverage_rate": (
            round(claims_with_citations / total_claims, 4) if total_claims > 0 else None
        ),
        "citation_coverage_counts": {
            "claims_with_citations": claims_with_citations,
            "total_claims": total_claims,
        },
        "unsupported_claim_leak_rate": round(unsupported_leaks / total, 4),
        "retrieval_hit_rate": round(retrieval_hits / total, 4),
        "retrieval_relevance_rate": round(relevant_hits / total, 4),
        "independence_compliance_rate": (
            round(
                (total_supported_verdicts - independence_violations)
                / total_supported_verdicts,
                4,
            )
            if total_supported_verdicts > 0
            else None
        ),
        "independence_violations": independence_violations,
        "correct_abstention_rate": (
            round(correct_abstention / len(expected_unverified), 4)
            if expected_unverified
            else None
        ),
        "false_abstention_rate": (
            round(false_abstention / len(expected_supported), 4)
            if expected_supported
            else None
        ),
        "judge_pass_rate": (
            round(judge_passes / len(judge_records), 4) if judge_records else None
        ),
        "judge_sample_size": len(judge_records),
        "retry_rate": round(retry_count / total, 4),
        "fallback_rate": round(fallback_count / total, 4),
        "latency_seconds": {
            "sample_count": len(latencies),
            "mean": round(sum(latencies) / total, 3),
            "p50": _percentile(latencies, 0.50),
            "p95": _percentile(latencies, 0.95),
            "cold_first_case": round(latencies[0], 3),
            "warm_mean": (
                round(sum(warm_latencies) / len(warm_latencies), 3)
                if warm_latencies
                else None
            ),
        },
        "tokens": {
            "total": sum(tokens),
            "mean_per_run": round(sum(tokens) / total, 1),
        },
        "external_api_cash_spend_usd": 0.0,
        "model_inference_cost_usd": None,
        "cost_disclosure": "Local Ollama inference — gateway cost metadata unavailable; external API cash spend is $0.00.",
        "cases": records,
    }


def _primary_verdict_from_report(verdict_counts: dict[str, int]) -> str:
    if verdict_counts.get("disputed", 0) > 0:
        return "disputed"
    if verdict_counts.get("supported", 0) > 0:
        return "supported"
    return "unverified"


async def run_live_suite(
    *,
    datasets_dir: Path = Path("evals/datasets"),
    split: str = "development",
    limit: int | None = None,
    model: str = "verilens-fast",
    embed_model: str = "verilens-embed",
    max_iterations: int = 1,
    max_claims: int = 3,
    use_judge: bool = True,
    checkpoint_path: Path = Path("evals/results/live_eval_checkpoint.jsonl"),
    out_path: Path = Path("evals/results/latest_live_eval.json"),
    resume: bool = True,
) -> dict[str, Any]:
    """Execute real live LangGraph runs with resumable JSONL checkpointing."""
    _load_dotenv_if_needed()
    settings = load_settings()

    files = (
        sorted(datasets_dir.glob("*.json"))
        if split == "all"
        else [datasets_dir / f"{split}.json"]
    )
    selected_cases: list[dict[str, Any]] = []
    versions: dict[str, str] = {}
    for path in files:
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        versions[data["split"]] = data["version"]
        for c in data["cases"]:
            selected_cases.append(c)

    if limit is not None:
        selected_cases = selected_cases[:limit]

    completed_by_id: dict[str, dict[str, Any]] = {}
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    if resume and checkpoint_path.is_file():
        for line in checkpoint_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                completed_by_id[str(rec["id"])] = rec
            except (ValueError, KeyError):
                continue

    records: list[dict[str, Any]] = []
    shared_web_ret = WebRetriever()
    async with (
        OpenAICompatibleGateway(settings, timeout_seconds=120) as raw_gw,
        LangfuseHttpSink(settings) as sink,
    ):
        for case in selected_cases:
            cid = str(case["id"])
            if cid in completed_by_id:
                records.append(completed_by_id[cid])
                continue

            limits = ResearchLimits(
                max_iterations=max_iterations,
                max_queries_per_side=2,
                max_sources=5,
                max_claims=max_claims,
                max_requests=24,
                max_wall_seconds=180.0,
            )
            budget = RunBudget(
                BudgetLimits(
                    max_requests=limits.max_requests,
                    max_total_tokens=limits.max_total_tokens,
                    max_cost_usd=limits.max_cost_usd,
                )
            )
            tracer = ResearchTracer.from_settings(settings, sink, release=_git_sha())
            resilient = ResilientGateway(
                raw_gw,
                retry_policy=RetryPolicy(max_attempts=2, base_delay_seconds=0.2),
                fallback_models={model: ("verilens-fast",)}
                if model != "verilens-fast"
                else {},
                budget=budget,
                tracer=tracer,
            )
            doc_store = PgVectorDocumentStore(
                _postgres_dsn(), resilient, embed_model=embed_model, tracer=tracer
            )
            shared_web_ret.tracer = tracer
            web_ret = shared_web_ret
            deps = PipelineDependencies(
                gateway=resilient,
                web_retriever=web_ret,
                doc_retriever=doc_store,
                primary_model=model,
                fast_model="verilens-fast",
                tracer=tracer,
                langfuse_base_url=str(settings.langfuse_base_url),
            )
            start = time.perf_counter()
            report = await run_research(
                ResearchRequest(question=case["question"], limits=limits),
                deps,
            )
            latency = time.perf_counter() - start
            primary_verdict = _primary_verdict_from_report(report.verdict_counts)
            expected = case["human_verdict"]
            unsupported_leak = (
                expected != "supported"
                and report.verdict_counts.get("supported", 0) > 0
            )
            judge_dict: dict[str, Any] | None = None
            if use_judge:
                jres = await judge_report(
                    report, case["criteria"], resilient, model="verilens-fast"
                )
                judge_dict = jres.model_dump(mode="json")

            citations_count = sum(
                len(cv.supporting_evidence)
                + len(cv.contradicting_evidence)
                + len(cv.neutral_evidence)
                for cv in report.claim_ledger
            ) + len(report.citations)
            claims_with_citations_count = sum(
                1
                for cv in report.claim_ledger
                if cv.supporting_evidence
                or cv.contradicting_evidence
                or cv.neutral_evidence
            )
            independence_violations = sum(
                1
                for cv in report.claim_ledger
                if cv.verdict == "supported" and cv.independent_origin_count < 2
            )
            relevant_sources_count = count_relevant_sources(
                case["question"], case.get("criteria", ""), report
            )
            passed = (
                report.status == "completed"
                and report.citation_validation_passed
                and not unsupported_leak
                and primary_verdict == expected
            )
            rec = {
                "id": cid,
                "category": case.get("category", "general"),
                "question": case["question"],
                "expected_verdict": expected,
                "primary_verdict": primary_verdict,
                "verdict_counts": report.verdict_counts,
                "status": report.status,
                "citation_check": report.citation_validation_passed,
                "citations_count": citations_count,
                "claims_with_citations_count": claims_with_citations_count,
                "unsupported_leak": unsupported_leak,
                "sources_count": len(report.sources),
                "relevant_sources_count": relevant_sources_count,
                "independence_violations": independence_violations,
                "claims_count": len(report.claim_ledger),
                "total_tokens": report.total_tokens,
                "latency_seconds": round(latency, 3),
                "iterations": report.iterations_used,
                "retried": report.iterations_used > 1,
                "fallback_used": any(m.fallback_used for m in report.agent_metrics),
                "trace_id": report.trace_id,
                "trace_url": report.trace_url,
                "judge": judge_dict,
                "passed": passed,
                "agent_metrics": [
                    m.model_dump(mode="json") for m in report.agent_metrics
                ],
            }
            with checkpoint_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")
            records.append(rec)

        summary = compute_live_metrics(
            records,
            release=_git_sha(),
            model=model,
            embed_model=embed_model,
            split=split,
            dataset_versions=versions,
        )
        # Push aggregate live evaluation trace & scores to Langfuse.
        lf_tracer = ResearchTracer.from_settings(settings, sink, release=_git_sha())
        async with lf_tracer.trace(
            "live_e2e_evaluation",
            session_id=f"live-eval-{summary['release']}",
            input_data={
                "split": split,
                "model": model,
                "total_cases": summary["total_cases"],
            },
            tags=["evaluation", "live_e2e"],
        ) as root:
            for metric_key in (
                "task_success_rate",
                "verdict_agreement_rate",
                "citation_accuracy_rate",
                "citation_coverage_rate",
                "unsupported_claim_leak_rate",
                "retrieval_hit_rate",
                "retrieval_relevance_rate",
                "independence_compliance_rate",
                "retry_rate",
                "fallback_rate",
            ):
                val = summary.get(metric_key)
                if val is not None:
                    lf_tracer.record_score(name=f"live_{metric_key}", value=float(val))
            if summary.get("judge_pass_rate") is not None:
                lf_tracer.record_score(
                    name="live_judge_pass_rate",
                    value=float(summary["judge_pass_rate"]),
                )
            root.output = {
                "passed_cases": summary["passed_cases"],
                "total_cases": summary["total_cases"],
                "task_success_rate": summary["task_success_rate"],
            }
            summary["langfuse_trace_id"] = root.trace_id

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split", choices=["development", "held_out", "all"], default="development"
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--model", default="verilens-fast")
    parser.add_argument("--max-iterations", type=int, default=1)
    parser.add_argument("--max-claims", type=int, default=3)
    parser.add_argument("--no-judge", action="store_true")
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument(
        "--checkpoint", default="evals/results/live_eval_checkpoint.jsonl"
    )
    parser.add_argument("--out", default="evals/results/latest_live_eval.json")
    args = parser.parse_args()

    summary = asyncio.run(
        run_live_suite(
            split=args.split,
            limit=args.limit,
            model=args.model,
            max_iterations=args.max_iterations,
            max_claims=args.max_claims,
            use_judge=not args.no_judge,
            checkpoint_path=Path(args.checkpoint),
            out_path=Path(args.out),
            resume=not args.no_resume,
        )
    )
    print(json.dumps({k: v for k, v in summary.items() if k != "cases"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
