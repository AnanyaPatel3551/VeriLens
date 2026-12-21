"""End-to-end CLI for the VeriLens baseline research pipeline."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from verilens.config import ConfigurationError, load_settings
from verilens.gateway import OpenAICompatibleGateway
from verilens.gateway_resilience import (
    BudgetLimits,
    ResilientGateway,
    RetryPolicy,
    RunBudget,
)
from verilens.graph import PipelineDependencies, run_research
from verilens.retrieval.documents import (
    InMemoryDocumentRetriever,
    PgVectorDocumentStore,
)
from verilens.retrieval.snapshots import SnapshotStore, prepare_passages
from verilens.retrieval.web import WebRetriever
from verilens.schemas import ResearchLimits, ResearchReport, ResearchRequest
from verilens.tracing import InMemoryTraceSink, LangfuseHttpSink, ResearchTracer


def _postgres_dsn() -> str:
    user = os.getenv("POSTGRES_USER", "verilens")
    password = os.getenv("POSTGRES_PASSWORD", "")
    host = os.getenv("POSTGRES_HOST", "127.0.0.1")
    port = os.getenv("POSTGRES_PORT", "5433")
    db = os.getenv("POSTGRES_DB", "verilens")
    return f"postgresql://{user}:{password}@{host}:{port}/{db}"


def _build_fixture_report_deps() -> PipelineDependencies:
    from pydantic import BaseModel

    from verilens.gateway import (
        EmbeddingRequest,
        EmbeddingResult,
        GatewayRequest,
        GatewayResult,
        Usage,
    )

    class _FixtureGateway:
        async def complete(
            self,
            request: GatewayRequest,
            *,
            output_schema: type[BaseModel] | None = None,
        ) -> GatewayResult:
            if request.agent == "planner":
                text = json.dumps(
                    {
                        "sub_questions": [
                            {
                                "id": "sq_1",
                                "text": "How many bytes are in one MiB vs one MB?",
                            }
                        ],
                        "web_queries": ["MiB vs MB bytes IEC NIST"],
                        "document_queries": ["MiB MB binary decimal prefix"],
                    }
                )
            elif request.agent == "claim_extractor":
                text = json.dumps(
                    {
                        "claims": [
                            {
                                "text": "One mebibyte (MiB) equals 1,048,576 bytes.",
                                "qualifiers": "IEC 80000-13 binary prefix",
                                "passage_ids": [],
                            }
                        ]
                    }
                )
            else:
                # Extract real passage IDs present in prompt for realistic fixture.
                content = request.messages[-1].content
                assessments = []
                for line in content.splitlines():
                    if line.startswith("[psg_"):
                        pid = line.split("]", 1)[0][1:]
                        assessments.append(
                            {
                                "passage_id": pid,
                                "stance": "supports",
                                "excerpt": "One mebibyte (MiB) equals 1,048,576 bytes",
                                "relevance": 0.95,
                                "reason": "Direct binary prefix definition.",
                            }
                        )
                text = json.dumps({"assessments": assessments, "follow_up_query": None})
            return GatewayResult(
                request_id="fixture-req",
                gateway_request_id="fixture-gw",
                requested_model=request.model,
                reported_model=request.model,
                project="verilens",
                agent=request.agent,
                text=text,
                usage=Usage(prompt_tokens=20, completion_tokens=15, total_tokens=35),
                cost_usd=None,
                latency_seconds=0.005,
            )

        async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
            return EmbeddingResult(
                request_id="fixture-emb",
                gateway_request_id="fixture-gw",
                requested_model=request.model,
                reported_model=request.model,
                project="verilens",
                agent=request.agent,
                vectors=((0.1, 0.2),),
                usage=Usage(prompt_tokens=5, total_tokens=5),
                cost_usd=None,
                latency_seconds=0.001,
            )

    store = SnapshotStore(root_dir=None)
    snap1, c1 = store.save(
        origin_type="web",
        title="NIST Binary Prefixes",
        url="https://physics.nist.gov/cuu/Units/binary.html",
        canonical_url="https://physics.nist.gov/cuu/Units/binary.html",
        publisher="physics.nist.gov",
        content="One mebibyte (MiB) equals 1,048,576 bytes (2^20 bytes), while one megabyte (MB) equals 1,000,000 bytes (10^6 bytes).",
    )
    snap2, c2 = store.save(
        origin_type="document",
        title="IEC Binary Units Note",
        url="doc://corpus/units.md",
        canonical_url="doc://corpus/units.md",
        publisher="iec-standard-notes",
        content="Under IEC 80000-13, One mebibyte (MiB) equals 1,048,576 bytes. Decimal megabyte (MB) equals 1,000,000 bytes.",
    )
    web_passages = prepare_passages(snap1, c1)
    doc_passages = prepare_passages(snap2, c2)
    return PipelineDependencies(
        gateway=ResilientGateway(_FixtureGateway()),
        web_retriever=InMemoryDocumentRetriever(web_passages),
        doc_retriever=InMemoryDocumentRetriever(doc_passages),
        primary_model="fixture-primary",
        fast_model="fixture-fast",
        tracer=ResearchTracer(InMemoryTraceSink()),
    )


def _format_report_text(report: ResearchReport) -> str:
    lines = [
        f"# VeriLens Report ({report.status})",
        f"Question: {report.question}",
        f"Run ID: {report.run_id} | Trace ID: {report.trace_id or 'none'}",
        f"Trace URL: {report.trace_url or 'none'}",
        f"Iterations: {report.iterations_used} | Tokens: {report.total_tokens} | "
        f"Cost USD: {report.total_cost_usd if report.total_cost_usd is not None else 'unavailable'} | "
        f"Latency: {report.total_latency_seconds:.2f}s",
        f"Verdicts: {report.verdict_counts} | Citation Check: {'PASS' if report.citation_validation_passed else 'FAIL'}",
        "",
        "## Summary",
        report.summary,
        "",
        "## Claim Ledger",
    ]
    for cv in report.claim_ledger:
        lines.append(
            f"- [{cv.verdict.upper()}] (score={cv.confidence.score:.2f}, origins={cv.independent_origin_count}) {cv.claim_text}"
        )
        lines.append(f"  Reason: {cv.verdict_reason}")
    if report.citations:
        lines.append("\n## Sources")
        for c in report.citations:
            lines.append(f"- [{c.citation_id}] {c.title} — {c.url} ({c.origin_type})")
    if report.limitations:
        lines.append("\n## Limitations")
        for lim in report.limitations:
            lines.append(f"- {lim}")
    return "\n".join(lines)


async def _run_cli(args: argparse.Namespace) -> int:
    if args.fixture:
        deps = _build_fixture_report_deps()
        report = await run_research(
            ResearchRequest(
                question=args.question,
                use_web=not args.no_web,
                use_documents=not args.no_docs,
                limits=ResearchLimits(max_iterations=args.max_iterations),
            ),
            deps,
        )
    else:
        settings = load_settings()
        primary = args.model or os.getenv("AI_GATEWAY_MODEL", "verilens-primary")
        fast = os.getenv("AI_GATEWAY_FAST_MODEL", "verilens-fast")
        embed_model = os.getenv("AI_GATEWAY_EMBED_MODEL", "verilens-embed")
        limits = ResearchLimits(max_iterations=args.max_iterations)
        budget = RunBudget(
            BudgetLimits(
                max_requests=limits.max_requests,
                max_total_tokens=limits.max_total_tokens,
                max_cost_usd=limits.max_cost_usd,
            )
        )
        async with (
            OpenAICompatibleGateway(settings, timeout_seconds=120) as raw_gw,
            LangfuseHttpSink(settings) as sink,
        ):
            tracer = ResearchTracer.from_settings(settings, sink, release="milestone-b")
            resilient = ResilientGateway(
                raw_gw,
                retry_policy=RetryPolicy(max_attempts=2, base_delay_seconds=0.3),
                fallback_models={primary: (fast,)},
                budget=budget,
                tracer=tracer,
            )
            doc_store = PgVectorDocumentStore(
                _postgres_dsn(), resilient, embed_model=embed_model, tracer=tracer
            )
            if args.ingest_dir:
                ingested = await doc_store.ingest_directory(Path(args.ingest_dir))
                print(json.dumps({"ingested": ingested}))
            deps = PipelineDependencies(
                gateway=resilient,
                web_retriever=WebRetriever(tracer=tracer) if not args.no_web else None,
                doc_retriever=doc_store if not args.no_docs else None,
                primary_model=primary,
                fast_model=fast,
                tracer=tracer,
                langfuse_base_url=str(settings.langfuse_base_url),
            )
            report = await run_research(
                ResearchRequest(
                    question=args.question,
                    use_web=not args.no_web,
                    use_documents=not args.no_docs,
                    limits=limits,
                ),
                deps,
            )

    if args.out:
        Path(args.out).write_text(report.model_dump_json(indent=2), encoding="utf-8")
    if args.json:
        print(report.model_dump_json(indent=2))
    else:
        print(_format_report_text(report))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", help="Research question to verify")
    parser.add_argument(
        "--fixture", action="store_true", help="Run offline fixture pipeline"
    )
    parser.add_argument(
        "--model", default=None, help="Override primary gateway model alias"
    )
    parser.add_argument("--no-web", action="store_true")
    parser.add_argument("--no-docs", action="store_true")
    parser.add_argument("--max-iterations", type=int, default=2)
    parser.add_argument(
        "--ingest-dir",
        default=None,
        help="Ingest local .md/.txt directory into pgvector before running",
    )
    parser.add_argument("--out", default=None, help="Write JSON report to path")
    parser.add_argument(
        "--json", action="store_true", help="Print JSON report to stdout"
    )
    args = parser.parse_args()
    try:
        return asyncio.run(_run_cli(args))
    except (ConfigurationError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
