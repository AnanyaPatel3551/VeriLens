"""LangGraph orchestration with parallel retrieval and bounded re-search loops."""

from __future__ import annotations

import operator
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from verilens.agents.fact_checker import (
    CLAIM_ASSESSOR_PROMPT_VERSION,
    CLAIM_EXTRACTOR_PROMPT_VERSION,
    extract_atomic_claims,
    verify_claim,
)
from verilens.agents.planner import PLANNER_PROMPT_VERSION, plan_research
from verilens.agents.synthesizer import assemble_report
from verilens.gateway_resilience import ResilientGateway
from verilens.retrieval.base import Retriever
from verilens.safety import normalize_query
from verilens.schemas import (
    AgentMetric,
    ClaimVerdict,
    EvidencePassage,
    ResearchPlan,
    ResearchReport,
    ResearchRequest,
    RunStatus,
    SearchQuery,
    SourceSnapshot,
)
from verilens.tracing import ResearchTracer, trace_url

EventCallback = Callable[[dict[str, Any]], Awaitable[None]]


def _merge_sources(
    existing: list[SourceSnapshot], incoming: list[SourceSnapshot]
) -> list[SourceSnapshot]:
    by_id = {s.source_id: s for s in existing}
    for src in incoming:
        if src.source_id not in by_id:
            by_id[src.source_id] = src
    return list(by_id.values())


def _merge_passages(
    existing: list[EvidencePassage], incoming: list[EvidencePassage]
) -> list[EvidencePassage]:
    by_hash = {p.content_hash: p for p in existing}
    for p in incoming:
        if p.content_hash not in by_hash:
            by_hash[p.content_hash] = p
    return list(by_hash.values())


def _merge_unique_strings(existing: list[str], incoming: list[str]) -> list[str]:
    return list(dict.fromkeys([*existing, *incoming]))


class ResearchState(TypedDict, total=False):
    request: ResearchRequest
    plan: ResearchPlan | None
    iteration: int
    active_web_queries: list[SearchQuery]
    active_doc_queries: list[SearchQuery]
    executed_queries: Annotated[list[str], _merge_unique_strings]
    sources: Annotated[list[SourceSnapshot], _merge_sources]
    passages: Annotated[list[EvidencePassage], _merge_passages]
    claim_verdicts: list[ClaimVerdict]
    agent_metrics: Annotated[list[AgentMetric], operator.add]
    errors: Annotated[list[str], operator.add]
    stop_reason: str
    status: RunStatus
    report: ResearchReport | None


@dataclass
class PipelineDependencies:
    gateway: ResilientGateway
    web_retriever: Retriever | None
    doc_retriever: Retriever | None
    primary_model: str
    fast_model: str
    tracer: ResearchTracer | None = None
    langfuse_base_url: str | None = None
    on_event: EventCallback | None = None
    started_at: float = field(default_factory=time.perf_counter)


async def _emit(deps: PipelineDependencies, event_type: str, **data: Any) -> None:
    if deps.on_event is None:
        return
    await deps.on_event({"type": event_type, **data})


def _bound_bundle(
    sources: list[SourceSnapshot],
    passages: list[EvidencePassage],
    max_sources: int,
    *,
    protected_source_ids: set[str] | None = None,
) -> tuple[list[SourceSnapshot], list[EvidencePassage]]:
    """Cap sources and passages together so every retained passage has a snapshot."""
    unique_sources: dict[str, SourceSnapshot] = {}
    for src in sources:
        if src.source_id not in unique_sources:
            unique_sources[src.source_id] = src
    protected = protected_source_ids or set()
    kept_ids: list[str] = []
    # Always preserve sources already referenced by existing claim verdicts first.
    for sid in unique_sources:
        if sid in protected and sid not in kept_ids:
            kept_ids.append(sid)
    for sid in unique_sources:
        if len(kept_ids) >= max(len(protected), max_sources):
            break
        if sid not in kept_ids:
            kept_ids.append(sid)
    kept_set = set(kept_ids)
    kept_sources = [unique_sources[sid] for sid in kept_ids]
    kept_passages = [p for p in passages if p.source_id in kept_set]
    return kept_sources, kept_passages


def _collect_sources(retriever: Retriever | None) -> list[SourceSnapshot]:
    if retriever is None:
        return []
    last = getattr(retriever, "last_sources", None)
    if isinstance(last, list):
        return [item for item in last if isinstance(item, SourceSnapshot)]
    return []


def build_research_graph(deps: PipelineDependencies):
    """Build and compile the LangGraph StateGraph for VeriLens."""

    async def planner_node(state: ResearchState) -> dict[str, Any]:
        req = state["request"]
        start = time.perf_counter()
        await _emit(deps, "stage", stage="planner", status="running", round=1)
        if deps.tracer:
            async with deps.tracer.span(
                "planner", input_data={"question": req.question}, kind="agent"
            ) as sp:
                plan, tokens, cost, fb = await plan_research(
                    req.question,
                    deps.gateway,
                    model=deps.fast_model,
                    limits=req.limits,
                )
                sp.output = {
                    "planner_mode": plan.planner_mode,
                    "sub_questions": len(plan.sub_questions),
                    "web_queries": len(plan.web_queries),
                    "doc_queries": len(plan.document_queries),
                }
        else:
            plan, tokens, cost, fb = await plan_research(
                req.question,
                deps.gateway,
                model=deps.fast_model,
                limits=req.limits,
            )
        latency = time.perf_counter() - start
        metric = AgentMetric(
            agent="planner",
            status="completed",
            round_number=1,
            latency_seconds=round(latency, 4),
            requests=1,
            tokens=tokens,
            cost_usd=cost,
            fallback_used=fb,
            note=plan.planner_mode,
        )
        await _emit(
            deps,
            "stage",
            stage="planner",
            status="completed",
            round=1,
            sub_questions=[sq.text for sq in plan.sub_questions],
            web_queries=[q.text for q in plan.web_queries],
            document_queries=[q.text for q in plan.document_queries],
            latency_seconds=metric.latency_seconds,
            tokens=tokens,
        )
        return {
            "plan": plan,
            "iteration": 1,
            "active_web_queries": list(plan.web_queries) if req.use_web else [],
            "active_doc_queries": list(plan.document_queries)
            if req.use_documents
            else [],
            "agent_metrics": [metric],
        }

    async def web_search_node(state: ResearchState) -> dict[str, Any]:
        req = state["request"]
        round_num = state.get("iteration", 1)
        queries = state.get("active_web_queries") or []
        web_ret = deps.web_retriever
        if not req.use_web or web_ret is None or not queries:
            await _emit(
                deps, "stage", stage="web_search", status="skipped", round=round_num
            )
            return {
                "agent_metrics": [
                    AgentMetric(
                        agent="web_search",
                        status="skipped",
                        round_number=round_num,
                        latency_seconds=0.0,
                    )
                ]
            }

        start = time.perf_counter()
        await _emit(
            deps,
            "stage",
            stage="web_search",
            status="running",
            round=round_num,
            queries=[q.text for q in queries],
        )
        collected_passages: list[EvidencePassage] = []
        collected_sources: list[SourceSnapshot] = []
        executed: list[str] = []
        errors: list[str] = []
        per_q_k = max(2, req.limits.max_sources // max(1, len(queries)))

        async def _run() -> None:
            for q in queries:
                norm = "web:" + normalize_query(q.text)
                executed.append(norm)
                try:
                    found = await web_ret.retrieve(q.text, top_k=per_q_k)
                    collected_passages.extend(found)
                    collected_sources.extend(_collect_sources(web_ret))
                    for err in getattr(web_ret, "last_errors", ()):
                        if err not in errors:
                            errors.append(err)
                except Exception as exc:
                    errors.append(f"web_search failed ({type(exc).__name__})")

        if deps.tracer:
            async with deps.tracer.span(
                "web_search",
                input_data={"round": round_num, "queries": [q.text for q in queries]},
                kind="tool",
            ) as sp:
                await _run()
                sp.output = {
                    "sources": len({s.source_id for s in collected_sources}),
                    "passages": len(collected_passages),
                    "errors": errors,
                }
        else:
            await _run()

        latency = time.perf_counter() - start
        status = "failed" if (errors and not collected_passages) else "completed"
        metric = AgentMetric(
            agent="web_search",
            status=status,
            round_number=round_num,
            latency_seconds=round(latency, 4),
            note=f"{len({s.source_id for s in collected_sources})} sources, {len(collected_passages)} passages",
        )
        await _emit(
            deps,
            "stage",
            stage="web_search",
            status=status,
            round=round_num,
            source_count=len({s.source_id for s in collected_sources}),
            passage_count=len(collected_passages),
            latency_seconds=metric.latency_seconds,
        )
        kept_sources, kept_passages = _bound_bundle(
            collected_sources, collected_passages, req.limits.max_sources
        )
        return {
            "sources": kept_sources,
            "passages": kept_passages,
            "executed_queries": executed,
            "errors": errors,
            "agent_metrics": [metric],
        }

    async def document_search_node(state: ResearchState) -> dict[str, Any]:
        req = state["request"]
        round_num = state.get("iteration", 1)
        queries = state.get("active_doc_queries") or []
        doc_ret = deps.doc_retriever
        if not req.use_documents or doc_ret is None or not queries:
            await _emit(
                deps,
                "stage",
                stage="document_search",
                status="skipped",
                round=round_num,
            )
            return {
                "agent_metrics": [
                    AgentMetric(
                        agent="document_search",
                        status="skipped",
                        round_number=round_num,
                        latency_seconds=0.0,
                    )
                ]
            }

        start = time.perf_counter()
        await _emit(
            deps,
            "stage",
            stage="document_search",
            status="running",
            round=round_num,
            queries=[q.text for q in queries],
        )
        collected_passages: list[EvidencePassage] = []
        collected_sources: list[SourceSnapshot] = []
        executed: list[str] = []
        errors: list[str] = []

        async def _run() -> None:
            for q in queries:
                norm = "doc:" + normalize_query(q.text)
                executed.append(norm)
                try:
                    found = await doc_ret.retrieve(q.text, top_k=4)
                    collected_passages.extend(found)
                    collected_sources.extend(_collect_sources(doc_ret))
                except Exception as exc:
                    errors.append(f"document_search failed ({type(exc).__name__})")

        if deps.tracer:
            async with deps.tracer.span(
                "document_search",
                input_data={"round": round_num, "queries": [q.text for q in queries]},
                kind="tool",
            ) as sp:
                await _run()
                sp.output = {
                    "sources": len({s.source_id for s in collected_sources}),
                    "passages": len(collected_passages),
                    "errors": errors,
                }
        else:
            await _run()

        latency = time.perf_counter() - start
        status = "failed" if (errors and not collected_passages) else "completed"
        metric = AgentMetric(
            agent="document_search",
            status=status,
            round_number=round_num,
            latency_seconds=round(latency, 4),
            note=f"{len({s.source_id for s in collected_sources})} docs, {len(collected_passages)} passages",
        )
        await _emit(
            deps,
            "stage",
            stage="document_search",
            status=status,
            round=round_num,
            source_count=len({s.source_id for s in collected_sources}),
            passage_count=len(collected_passages),
            latency_seconds=metric.latency_seconds,
        )
        kept_sources, kept_passages = _bound_bundle(
            collected_sources, collected_passages, req.limits.max_sources
        )
        return {
            "sources": kept_sources,
            "passages": kept_passages,
            "executed_queries": executed,
            "errors": errors,
            "agent_metrics": [metric],
        }

    async def merge_evidence_node(state: ResearchState) -> dict[str, Any]:
        round_num = state.get("iteration", 1)
        sources = state.get("sources") or []
        passages = state.get("passages") or []
        await _emit(
            deps,
            "stage",
            stage="merge_evidence",
            status="completed",
            round=round_num,
            source_count=len(sources),
            passage_count=len(passages),
        )
        return {}

    async def fact_check_node(state: ResearchState) -> dict[str, Any]:
        req = state["request"]
        round_num = state.get("iteration", 1)
        passages = state.get("passages") or []
        prior_verdicts = state.get("claim_verdicts") or []
        start = time.perf_counter()
        await _emit(
            deps, "stage", stage="fact_check", status="running", round=round_num
        )

        total_tokens = 0
        cost_sum = 0.0
        cost_seen = False
        any_fallback = False
        requests_made = 0
        verdicts: list[ClaimVerdict] = []

        async def _run() -> None:
            nonlocal \
                total_tokens, \
                cost_sum, \
                cost_seen, \
                any_fallback, \
                requests_made, \
                verdicts
            prior_by_id: dict[str, ClaimVerdict] = {
                cv.claim_id: cv for cv in prior_verdicts
            }
            if round_num == 1 or not prior_verdicts:
                claims, c_tok, c_cost, c_fb = await extract_atomic_claims(
                    req.question,
                    passages,
                    deps.gateway,
                    model=deps.fast_model,
                    limits=req.limits,
                )
                total_tokens += c_tok
                if c_cost is not None:
                    cost_seen = True
                    cost_sum += c_cost
                any_fallback = any_fallback or c_fb
                requests_made += 1 if passages else 0
            else:
                from verilens.schemas import AtomicClaim

                claims = [
                    AtomicClaim(
                        claim_id=cv.claim_id,
                        text=cv.claim_text,
                        qualifiers=cv.qualifiers,
                        source_passage_ids=tuple(
                            dict.fromkeys(
                                ref.passage_id
                                for ref in (
                                    *cv.supporting_evidence,
                                    *cv.contradicting_evidence,
                                )
                            )
                        ),
                    )
                    for cv in prior_verdicts
                    if cv.verdict != "supported"
                ]
                verdicts = [cv for cv in prior_verdicts if cv.verdict == "supported"]

            for idx, claim in enumerate(claims, start=1):
                if (
                    time.perf_counter() - deps.started_at
                ) >= req.limits.max_wall_seconds:
                    break
                cv, v_tok, v_cost, v_fb = await verify_claim(
                    claim,
                    passages,
                    deps.gateway,
                    model=deps.primary_model,
                    round_number=round_num,
                )
                prior_cv = prior_by_id.get(claim.claim_id)
                if prior_cv is not None and not (
                    cv.supporting_evidence or cv.contradicting_evidence
                ):
                    if prior_cv.supporting_evidence or prior_cv.contradicting_evidence:
                        # Never discard verified Round-1 evidence when Round-2 yields none.
                        cv = prior_cv
                total_tokens += v_tok
                if v_cost is not None:
                    cost_seen = True
                    cost_sum += v_cost
                any_fallback = any_fallback or v_fb
                requests_made += 1 if passages else 0
                verdicts.append(cv)
                await _emit(
                    deps,
                    "stage",
                    stage=f"claim {idx}/{len(claims)}",
                    status=cv.verdict,
                    round=round_num,
                    claim_text=cv.claim_text[:120],
                    score=cv.confidence.score,
                    origins=cv.independent_origin_count,
                )

        if deps.tracer:
            async with deps.tracer.span(
                "fact_check",
                input_data={"round": round_num, "passages": len(passages)},
                kind="agent",
            ) as sp:
                await _run()
                sp.output = {
                    "claims": len(verdicts),
                    "supported": sum(1 for v in verdicts if v.verdict == "supported"),
                    "disputed": sum(1 for v in verdicts if v.verdict == "disputed"),
                    "unverified": sum(1 for v in verdicts if v.verdict == "unverified"),
                }
        else:
            await _run()

        latency = time.perf_counter() - start
        metric = AgentMetric(
            agent="fact_check",
            status="completed",
            round_number=round_num,
            latency_seconds=round(latency, 4),
            requests=requests_made,
            tokens=total_tokens,
            cost_usd=round(cost_sum, 8) if cost_seen else None,
            fallback_used=any_fallback,
            note=f"{len(verdicts)} claims evaluated",
        )
        await _emit(
            deps,
            "stage",
            stage="fact_check",
            status="completed",
            round=round_num,
            claims=len(verdicts),
            verdicts={
                "supported": sum(1 for v in verdicts if v.verdict == "supported"),
                "disputed": sum(1 for v in verdicts if v.verdict == "disputed"),
                "unverified": sum(1 for v in verdicts if v.verdict == "unverified"),
            },
            latency_seconds=metric.latency_seconds,
            tokens=total_tokens,
        )
        return {
            "claim_verdicts": verdicts,
            "agent_metrics": [metric],
        }

    async def prepare_followup_node(state: ResearchState) -> dict[str, Any]:
        req = state["request"]
        next_round = state.get("iteration", 1) + 1
        executed = set(state.get("executed_queries") or [])
        web_followups: list[SearchQuery] = []
        doc_followups: list[SearchQuery] = []

        for cv in state.get("claim_verdicts") or []:
            if cv.verdict == "supported" or not cv.follow_up_query:
                continue
            norm = normalize_query(cv.follow_up_query)
            if not norm:
                continue
            if req.use_web and f"web:{norm}" not in executed and len(web_followups) < 2:
                web_followups.append(
                    SearchQuery(
                        target="web",
                        text=cv.follow_up_query,
                        round_number=next_round,
                    )
                )
            if (
                req.use_documents
                and f"doc:{norm}" not in executed
                and len(doc_followups) < 2
            ):
                doc_followups.append(
                    SearchQuery(
                        target="documents",
                        text=cv.follow_up_query,
                        round_number=next_round,
                    )
                )

        if deps.tracer is not None:
            deps.tracer.record_event(
                name="research_recovery_round",
                metadata={
                    "round": next_round,
                    "unresolved_claims": [
                        {
                            "claim_id": cv.claim_id,
                            "verdict": cv.verdict,
                            "missing_evidence": cv.missing_evidence,
                            "follow_up_query": cv.follow_up_query,
                        }
                        for cv in (state.get("claim_verdicts") or [])
                        if cv.verdict != "supported"
                    ],
                    "web_queries": [q.text for q in web_followups],
                    "document_queries": [q.text for q in doc_followups],
                },
            )
        await _emit(
            deps,
            "stage",
            stage="follow_up",
            status="running",
            round=next_round,
            web_queries=[q.text for q in web_followups],
            document_queries=[q.text for q in doc_followups],
        )
        return {
            "iteration": next_round,
            "active_web_queries": web_followups,
            "active_doc_queries": doc_followups,
        }

    async def synthesize_node(state: ResearchState) -> dict[str, Any]:
        req = state["request"]
        elapsed = time.perf_counter() - deps.started_at
        snap = await deps.gateway.budget.snapshot()
        await _emit(deps, "stage", stage="synthesize", status="running")

        report = assemble_report(
            run_id=req.run_id,
            session_id=req.session_id,
            trace_id=deps.tracer.current_trace_id if deps.tracer else None,
            trace_url=(
                trace_url(deps.langfuse_base_url, deps.tracer.current_trace_id)
                if deps.tracer
                and deps.langfuse_base_url
                and deps.tracer.current_trace_id
                else None
            ),
            status=(
                state["status"]
                if state.get("status") in {"failed", "budget_stopped"}
                else "completed"
            ),
            question=req.question,
            sources=state.get("sources") or [],
            passages=state.get("passages") or [],
            claim_verdicts=state.get("claim_verdicts") or [],
            agent_metrics=state.get("agent_metrics") or [],
            total_tokens=snap.tokens_used,
            total_cost_usd=snap.cost_usd,
            cost_unavailable_count=snap.cost_unavailable_count,
            total_latency_seconds=elapsed,
            iterations_used=state.get("iteration", 1),
            stop_reason=state.get("stop_reason", "completed"),
            prompt_versions={
                "planner": PLANNER_PROMPT_VERSION,
                "claim_extractor": CLAIM_EXTRACTOR_PROMPT_VERSION,
                "claim_assessor": CLAIM_ASSESSOR_PROMPT_VERSION,
            },
            models_used=[deps.primary_model, deps.fast_model],
            extra_limitations=state.get("errors") or [],
        )
        await _emit(
            deps,
            "stage",
            stage="synthesize",
            status="completed",
            verdict_counts=report.verdict_counts,
            citation_validation_passed=report.citation_validation_passed,
        )
        return {"report": report, "status": "completed"}

    def route_after_fact_check(state: ResearchState) -> str:
        req = state["request"]
        round_num = state.get("iteration", 1)
        if round_num >= req.limits.max_iterations:
            return "synthesize"
        elapsed = time.perf_counter() - deps.started_at
        if elapsed >= req.limits.max_wall_seconds * 0.85:
            return "synthesize"
        verdicts = state.get("claim_verdicts") or []
        unresolved = [
            v for v in verdicts if v.verdict != "supported" and v.follow_up_query
        ]
        if not unresolved:
            return "synthesize"
        executed = set(state.get("executed_queries") or [])
        has_new_query = any(
            (
                req.use_web
                and f"web:{normalize_query(v.follow_up_query or '')}" not in executed
            )
            or (
                req.use_documents
                and f"doc:{normalize_query(v.follow_up_query or '')}" not in executed
            )
            for v in unresolved
        )
        return "prepare_followup" if has_new_query else "synthesize"

    graph = StateGraph(ResearchState)  # ty: ignore[invalid-argument-type]
    graph.add_node("planner", planner_node)
    graph.add_node("web_search", web_search_node)
    graph.add_node("document_search", document_search_node)
    graph.add_node("merge_evidence", merge_evidence_node)
    graph.add_node("fact_check", fact_check_node)
    graph.add_node("prepare_followup", prepare_followup_node)
    graph.add_node("synthesize", synthesize_node)

    graph.add_edge(START, "planner")
    graph.add_edge("planner", "web_search")
    graph.add_edge("planner", "document_search")
    graph.add_edge(["web_search", "document_search"], "merge_evidence")
    graph.add_edge("merge_evidence", "fact_check")
    graph.add_conditional_edges(
        "fact_check",
        route_after_fact_check,
        {"prepare_followup": "prepare_followup", "synthesize": "synthesize"},
    )
    graph.add_edge("prepare_followup", "web_search")
    graph.add_edge("prepare_followup", "document_search")
    graph.add_edge("synthesize", END)
    return graph.compile()


async def run_research(
    request: ResearchRequest, deps: PipelineDependencies
) -> ResearchReport:
    """Execute the full traced research graph and return a validated ResearchReport."""
    compiled = build_research_graph(deps)
    initial: ResearchState = {
        "request": request,
        "iteration": 0,
        "executed_queries": [],
        "sources": [],
        "passages": [],
        "claim_verdicts": [],
        "agent_metrics": [],
        "errors": [],
        "status": "running",
        "stop_reason": "completed",
    }

    if deps.tracer:
        async with deps.tracer.trace(
            "verilens_research_run",
            trace_id=request.run_id,
            session_id=request.session_id,
            input_data={
                "question": request.question,
                "use_web": request.use_web,
                "use_documents": request.use_documents,
            },
            tags=["research", "baseline"],
        ) as root:
            final_state = await compiled.ainvoke(initial)
            report: ResearchReport = final_state["report"]
            root.output = {
                "status": report.status,
                "verdict_counts": report.verdict_counts,
                "sources": len(report.sources),
                "total_tokens": report.total_tokens,
                "citation_validation_passed": report.citation_validation_passed,
            }
            return report

    final_state = await compiled.ainvoke(initial)
    return final_state["report"]
