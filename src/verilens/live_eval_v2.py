"""Claim-aligned live evaluation runner (eval_v2) with strict fingerprinting and isolation.

Preserves src/verilens/live_eval.py (eval_v1) and all historical results unchanged.
Runtime agents receive ONLY the user's question and permitted input documents.
"""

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
from verilens.agents.judge_v2 import JUDGE_V2_PROMPT_VERSION, judge_excerpt_entailment
from verilens.agents.planner import PLANNER_PROMPT_VERSION
from verilens.cli import _postgres_dsn
from verilens.config import load_settings
from verilens.eval_v2 import (
    EVALUATOR_VERSION,
    EvalRunFingerprint,
    aggregate_eval_v2,
    dataset_file_sha256,
    evaluate_claim_aligned_case,
    load_matching_checkpoint,
)
from verilens.eval_v2_2 import (
    EVALUATOR_V2_2_VERSION,
    aggregate_eval_v2_2,
    evaluate_claim_aligned_v2_2,
)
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
)
from verilens.retrieval.web import WebRetriever
from verilens.schemas import ResearchLimits, ResearchRequest
from verilens.tracing import LangfuseHttpSink, ResearchTracer

ASSESSOR_MAX_COMPLETION_TOKENS = 300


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


def build_runtime_request(
    case: dict[str, Any], *, limits: ResearchLimits
) -> ResearchRequest:
    """Construct runtime input containing ONLY the question (zero golden leakage)."""
    return ResearchRequest(question=str(case["question"]), limits=limits)


async def run_live_eval_v2(
    *,
    dataset_path: Path = Path("evals/datasets/dev_live_v2/dev_suite.json"),
    limit: int | None = None,
    model: str = "verilens-fast",
    embed_model: str = "verilens-embed",
    max_iterations: int = 1,
    max_claims: int = 3,
    use_judge: bool = True,
    evaluator_version: str = "v2.2",
    use_excerpt_judge: bool = False,
    checkpoint_path: Path = Path("evals/results/eval_v2_dev_checkpoint.jsonl"),
    out_path: Path = Path("evals/results/eval_v2_dev_baseline.json"),
    resume: bool = True,
) -> dict[str, Any]:
    """Execute real live LangGraph runs scored strictly with eval_v2."""
    _load_dotenv_if_needed()
    settings = load_settings()

    raw_text = dataset_path.read_text(encoding="utf-8")
    dataset = json.loads(raw_text)
    selected_cases: list[dict[str, Any]] = list(dataset["cases"])
    if limit is not None:
        selected_cases = selected_cases[:limit]

    retrieval_config = {
        "doc_min_similarity": DEFAULT_MIN_SIMILARITY,
        "doc_high_similarity_bypass": DEFAULT_HIGH_SIMILARITY_BYPASS,
        "doc_require_keyword_overlap": True,
        "web_providers": "wikipedia+extlinks+mdn+ietf+openalex+crossref_fallback",
        "web_query_reformulation": "bounded_2_step",
        "full_doc_query_ranked_chunks": True,
    }
    prompt_versions = {
        "planner": PLANNER_PROMPT_VERSION,
        "claim_extractor": CLAIM_EXTRACTOR_PROMPT_VERSION,
        "claim_assessor": CLAIM_ASSESSOR_PROMPT_VERSION,
        "judge": JUDGE_V2_PROMPT_VERSION if use_excerpt_judge else JUDGE_PROMPT_VERSION,
    }
    active_eval_ver = (
        EVALUATOR_V2_2_VERSION if evaluator_version == "v2.2" else EVALUATOR_VERSION
    )
    fingerprint = EvalRunFingerprint(
        evaluator_version=active_eval_ver,
        dataset_version=str(dataset["version"]),
        dataset_sha256=dataset_file_sha256(raw_text),
        release_sha=_git_sha(),
        prompt_versions=prompt_versions,
        model=model,
        embed_model=embed_model,
        retrieval_config=retrieval_config,
        max_iterations=max_iterations,
        max_claims=max_claims,
        assessor_max_completion_tokens=ASSESSOR_MAX_COMPLETION_TOKENS,
    )
    fp_digest = fingerprint.digest()

    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    reusable_by_id: dict[str, dict[str, Any]] = {}
    skipped_stale = 0
    if resume and checkpoint_path.is_file():
        rows: list[dict[str, Any]] = []
        for line in checkpoint_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                skipped_stale += 1
        reusable_by_id, stale_extra = load_matching_checkpoint(rows, fingerprint)
        skipped_stale += stale_extra

    case_results: list[dict[str, Any]] = []
    shared_web_ret = WebRetriever()

    async with (
        OpenAICompatibleGateway(settings, timeout_seconds=120) as raw_gw,
        LangfuseHttpSink(settings) as sink,
    ):
        for case in selected_cases:
            cid = str(case["id"])
            if cid in reusable_by_id:
                case_results.append(reusable_by_id[cid])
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
            tracer = ResearchTracer.from_settings(
                settings, sink, release=fingerprint.release_sha
            )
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
            deps = PipelineDependencies(
                gateway=resilient,
                web_retriever=shared_web_ret,
                doc_retriever=doc_store,
                primary_model=model,
                fast_model="verilens-fast",
                tracer=tracer,
                langfuse_base_url=str(settings.langfuse_base_url),
            )
            start = time.perf_counter()
            report = await run_research(
                build_runtime_request(case, limits=limits), deps
            )
            latency = time.perf_counter() - start

            judge_dict: dict[str, Any] | None = None
            judge_grounding_proxy: float | None = None
            excerpt_entailment_score: float | None = None
            excerpt_audits: list[dict[str, Any]] = []
            if use_excerpt_judge and report.claim_ledger:
                audits_ok = 0
                audits_total = 0
                for cv in report.claim_ledger:
                    for ref in (*cv.supporting_evidence, *cv.contradicting_evidence):
                        if audits_total >= 4:
                            break
                        ea = await judge_excerpt_entailment(
                            question=case["question"],
                            claim_text=cv.claim_text,
                            qualifiers=cv.qualifiers,
                            ref=ref,
                            passage=None,
                            gateway=resilient,
                            model="verilens-fast",
                        )
                        excerpt_audits.append(ea.model_dump(mode="json"))
                        if ea.error is None:
                            audits_total += 1
                            if ea.agrees_with_claimed_stance:
                                audits_ok += 1
                if audits_total > 0:
                    excerpt_entailment_score = round(audits_ok / audits_total, 4)
            elif use_judge:
                jres = await judge_report(
                    report,
                    str(case.get("acceptance_criteria", "")),
                    resilient,
                    model="verilens-fast",
                )
                judge_dict = jres.model_dump(mode="json")
                # judge_v1 sees only titles/summary/ledger (NOT raw excerpts), so this is a proxy.
                if jres.error is None and report.citations:
                    judge_grounding_proxy = round(jres.grounding / 5.0, 4)

            if evaluator_version == "v2.2":
                scored = evaluate_claim_aligned_v2_2(
                    case,
                    report,
                    excerpt_entailment_score=excerpt_entailment_score,
                )
            else:
                scored = evaluate_claim_aligned_case(
                    case,
                    report,
                    semantic_entailment_score=excerpt_entailment_score,
                )
            scored["judge_grounding_proxy"] = judge_grounding_proxy
            scored["excerpt_audits"] = excerpt_audits
            if not use_excerpt_judge:
                scored["excerpt_entailment_status"] = "unmeasured"
            scored["fingerprint"] = fp_digest
            scored["question"] = case["question"]
            scored["latency_seconds"] = round(latency, 3)
            scored["total_tokens"] = report.total_tokens
            scored["iterations"] = report.iterations_used
            scored["fallback_used"] = any(m.fallback_used for m in report.agent_metrics)
            scored["web_errors"] = list(shared_web_ret.last_errors)
            scored["judge"] = judge_dict
            scored["trace_url"] = report.trace_url
            scored["claim_ledger_summary"] = [
                {
                    "claim_id": cv.claim_id,
                    "claim_text": cv.claim_text,
                    "verdict": cv.verdict,
                    "independent_origins": cv.independent_origin_count,
                    "missing_evidence": cv.missing_evidence,
                }
                for cv in report.claim_ledger
            ]
            scored["source_summary"] = [
                {
                    "source_id": s.source_id,
                    "publisher": s.publisher,
                    "origin_type": s.origin_type,
                    "title": s.title[:120],
                }
                for s in report.sources
            ]

            with checkpoint_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(scored) + "\n")
            case_results.append(scored)

        summary = (
            aggregate_eval_v2_2(case_results, fingerprint=fingerprint)
            if evaluator_version == "v2.2"
            else aggregate_eval_v2(case_results, fingerprint=fingerprint)
        )
        latencies = [float(r["latency_seconds"]) for r in case_results]
        tokens = [int(r.get("total_tokens", 0)) for r in case_results]
        summary["executed_at"] = (
            datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        )
        summary["dataset_path"] = str(dataset_path).replace("\\", "/")
        summary["skipped_stale_checkpoint_rows"] = skipped_stale
        summary["fallback_rate"] = round(
            sum(1 for r in case_results if r.get("fallback_used"))
            / max(1, len(case_results)),
            4,
        )
        summary["retry_rate"] = round(
            sum(1 for r in case_results if int(r.get("iterations", 1)) > 1)
            / max(1, len(case_results)),
            4,
        )
        summary["latency_seconds"] = {
            "sample_count": len(latencies),
            "mean": round(sum(latencies) / max(1, len(latencies)), 3),
            "p50": _percentile(latencies, 0.50),
            "p95": _percentile(latencies, 0.95),
        }
        summary["tokens"] = {
            "total": sum(tokens),
            "mean_per_run": round(sum(tokens) / max(1, len(tokens)), 1),
        }
        summary["external_api_cash_spend_usd"] = 0.0
        summary["model_inference_cost_usd"] = None
        summary["cost_disclosure"] = (
            "Local Ollama inference — gateway cost metadata unavailable; "
            "external API cash spend is $0.00."
        )

        # Record real eval_v2 scores in Langfuse.
        lf_tracer = ResearchTracer.from_settings(
            settings, sink, release=fingerprint.release_sha
        )
        async with lf_tracer.trace(
            "live_eval_v2",
            session_id=f"eval-v2-{fingerprint.digest()}",
            input_data={
                "dataset": str(dataset_path).replace("\\", "/"),
                "fingerprint": fingerprint.digest(),
                "total_cases": summary["total_cases"],
            },
            tags=["evaluation", "eval_v2", str(dataset.get("suite", "live"))],
        ) as root:
            for key in (
                "task_success_rate",
                "answer_completeness_rate",
                "question_directly_answered_rate",
                "proposition_recall",
                "proposition_verdict_agreement",
                "supported_precision",
                "supported_recall",
                "true_unsupported_leak_rate",
                "structural_citation_validity_rate",
                "semantic_citation_entailment_rate",
                "fallback_rate",
            ):
                val = summary.get(key)
                if val is not None:
                    lf_tracer.record_score(name=f"eval_v2_{key}", value=float(val))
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
        "--dataset", default="evals/datasets/dev_live_v2/dev_suite.json"
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--model", default="verilens-fast")
    parser.add_argument("--max-iterations", type=int, default=1)
    parser.add_argument("--max-claims", type=int, default=3)
    parser.add_argument("--no-judge", action="store_true")
    parser.add_argument("--evaluator", choices=["v2.0", "v2.2"], default="v2.2")
    parser.add_argument("--excerpt-judge", action="store_true")
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument(
        "--checkpoint", default="evals/results/eval_v2_dev_checkpoint.jsonl"
    )
    parser.add_argument("--out", default="evals/results/eval_v2_dev_baseline.json")
    args = parser.parse_args()

    summary = asyncio.run(
        run_live_eval_v2(
            dataset_path=Path(args.dataset),
            limit=args.limit,
            model=args.model,
            max_iterations=args.max_iterations,
            max_claims=args.max_claims,
            use_judge=not args.no_judge,
            evaluator_version=args.evaluator,
            use_excerpt_judge=args.excerpt_judge,
            checkpoint_path=Path(args.checkpoint),
            out_path=Path(args.out),
            resume=not args.no_resume,
        )
    )
    print(json.dumps({k: v for k, v in summary.items() if k != "cases"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
