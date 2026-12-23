"""FastAPI backend exposing VeriLens runs, ordered SSE progress, docs, and evals."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
import psycopg
from fastapi import FastAPI, File, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from verilens.cli import _build_fixture_report_deps, _postgres_dsn
from verilens.config import ConfigurationError, load_settings
from verilens.gateway import OpenAICompatibleGateway
from verilens.gateway_resilience import (
    BudgetLimits,
    ResilientGateway,
    RetryPolicy,
    RunBudget,
)
from verilens.graph import PipelineDependencies, run_research
from verilens.retrieval.documents import PgVectorDocumentStore
from verilens.retrieval.web import WebRetriever
from verilens.schemas import ResearchLimits, ResearchRequest
from verilens.storage import PostgresRunStore, RunStore
from verilens.tracing import LangfuseHttpSink, ResearchTracer

logger = logging.getLogger(__name__)


class CreateResearchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=5, max_length=1_000)
    use_web: bool = True
    use_documents: bool = True
    limits: ResearchLimits = Field(default_factory=ResearchLimits)
    mode: Literal["live", "fixture"] = "live"
    model: str | None = None
    idempotency_key: str | None = Field(default=None, max_length=100)


def _format_sse(event_id: int, event_type: str, data: dict[str, Any]) -> str:
    return f"id: {event_id}\nevent: {event_type}\ndata: {json.dumps(data)}\n\n"


def _load_env_file_if_present() -> None:
    env_path = Path(".env")
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8-sig").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def _safe_snapshot_path(filename: str, root: Path = Path("snapshots")) -> Path:
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid snapshot filename")
    resolved_root = root.resolve()
    target = (resolved_root / filename).resolve()
    if resolved_root not in target.parents or not target.is_file():
        raise HTTPException(status_code=404, detail="Snapshot not found")
    return target


async def _execute_background_run(
    store: RunStore,
    request: ResearchRequest,
    *,
    mode: str,
    model_override: str | None = None,
) -> None:
    store.mark_status(request.run_id, "running")
    store.append_event(
        request.run_id,
        "run",
        {"type": "run", "status": "running", "run_id": request.run_id, "mode": mode},
    )

    async def on_event(evt: dict[str, Any]) -> None:
        store.append_event(request.run_id, str(evt.get("type", "stage")), evt)

    try:
        if mode == "fixture":
            deps = _build_fixture_report_deps()
            deps.on_event = on_event
            report = await run_research(request, deps)
        else:
            settings = load_settings()
            primary = model_override or os.getenv("AI_GATEWAY_MODEL", "verilens-fast")
            fast = os.getenv("AI_GATEWAY_FAST_MODEL", "verilens-fast")
            embed_model = os.getenv("AI_GATEWAY_EMBED_MODEL", "verilens-embed")
            budget = RunBudget(
                BudgetLimits(
                    max_requests=request.limits.max_requests,
                    max_total_tokens=request.limits.max_total_tokens,
                    max_cost_usd=request.limits.max_cost_usd,
                )
            )
            async with (
                OpenAICompatibleGateway(settings, timeout_seconds=120) as raw_gw,
                LangfuseHttpSink(settings) as sink,
            ):
                tracer = ResearchTracer.from_settings(
                    settings, sink, release="milestone-c"
                )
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
                deps = PipelineDependencies(
                    gateway=resilient,
                    web_retriever=(
                        WebRetriever(tracer=tracer) if request.use_web else None
                    ),
                    doc_retriever=doc_store if request.use_documents else None,
                    primary_model=primary,
                    fast_model=fast,
                    tracer=tracer,
                    langfuse_base_url=str(settings.langfuse_base_url),
                    on_event=on_event,
                )
                report = await run_research(request, deps)

        store.save_report(report)
        store.append_event(
            request.run_id,
            "done",
            {
                "type": "done",
                "status": report.status,
                "verdict_counts": report.verdict_counts,
                "trace_url": report.trace_url,
            },
        )
    except Exception as exc:
        logger.exception("research_run_failed")
        message = f"Run failed ({type(exc).__name__})"
        store.mark_status(request.run_id, "failed", error_message=message)
        store.append_event(
            request.run_id,
            "error",
            {"type": "error", "status": "failed", "message": message},
        )


def create_app(store: RunStore | None = None) -> FastAPI:
    """Create the FastAPI application with injectable RunStore for testing."""
    _load_env_file_if_present()
    run_store: RunStore = store or PostgresRunStore(_postgres_dsn())
    app = FastAPI(title="VeriLens API", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:3001",
            "http://127.0.0.1:3001",
            "http://localhost:3000",
        ],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    active_tasks: set[asyncio.Task[None]] = set()
    idempotency_map: dict[str, str] = {}

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        services: dict[str, str] = {}
        try:
            with psycopg.connect(_postgres_dsn(), connect_timeout=2) as conn:
                conn.execute("SELECT 1")
            services["postgres"] = "healthy"
        except Exception:
            services["postgres"] = "unavailable"

        gateway_base = os.getenv("AI_GATEWAY_BASE_URL", "http://127.0.0.1:4000/v1")
        gateway_root = gateway_base.rstrip("/")
        if gateway_root.endswith("/v1"):
            gateway_root = gateway_root[:-3]
        langfuse_base = os.getenv("LANGFUSE_BASE_URL", "http://localhost:3000").rstrip(
            "/"
        )

        async with httpx.AsyncClient(timeout=2.0, trust_env=False) as client:
            for name, url in (
                ("ai_gateway", gateway_root + "/health/liveliness"),
                ("langfuse", langfuse_base + "/api/public/health"),
            ):
                try:
                    resp = await client.get(url)
                    services[name] = (
                        "healthy" if resp.status_code == 200 else "unavailable"
                    )
                except httpx.HTTPError:
                    services[name] = "unavailable"

        return {
            "status": "ok",
            "services": services,
            "default_model": os.getenv("AI_GATEWAY_MODEL", "verilens-primary"),
            "fast_model": os.getenv("AI_GATEWAY_FAST_MODEL", "verilens-fast"),
            "embed_model": os.getenv("AI_GATEWAY_EMBED_MODEL", "verilens-embed"),
        }

    @app.post("/api/research", status_code=202)
    async def start_research(body: CreateResearchBody) -> dict[str, Any]:
        if not body.use_web and not body.use_documents:
            raise HTTPException(
                status_code=400, detail="Select at least Web or Document library."
            )
        if body.idempotency_key and body.idempotency_key in idempotency_map:
            existing = run_store.get_run(idempotency_map[body.idempotency_key])
            if existing is not None:
                return existing.summary_dict()

        req = ResearchRequest(
            question=body.question.strip(),
            use_web=body.use_web,
            use_documents=body.use_documents,
            limits=body.limits,
        )
        record = run_store.create_run(req, mode=body.mode)
        if body.idempotency_key:
            idempotency_map[body.idempotency_key] = record.run_id

        task = asyncio.create_task(
            _execute_background_run(
                run_store, req, mode=body.mode, model_override=body.model
            )
        )
        active_tasks.add(task)
        task.add_done_callback(active_tasks.discard)
        return record.summary_dict()

    @app.get("/api/research")
    async def list_research(
        limit: int = Query(default=25, ge=1, le=100),
    ) -> dict[str, Any]:
        runs = run_store.list_runs(limit=limit)
        return {"runs": [r.summary_dict() for r in runs]}

    @app.get("/api/research/{run_id}")
    async def get_research(run_id: str) -> dict[str, Any]:
        rec = run_store.get_run(run_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Run not found")
        events = run_store.get_events(run_id)
        return {
            **rec.summary_dict(),
            "events": [
                {
                    "event_id": e.event_id,
                    "event_type": e.event_type,
                    "payload": e.payload,
                    "created_at": e.created_at,
                }
                for e in events
            ],
        }

    @app.get("/api/research/{run_id}/report")
    async def get_report(run_id: str) -> dict[str, Any]:
        rec = run_store.get_run(run_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Run not found")
        if rec.report is None:
            raise HTTPException(status_code=409, detail="Report is not ready yet")
        return rec.report.model_dump(mode="json")

    @app.get("/api/research/{run_id}/events")
    async def stream_events(
        run_id: str,
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
        after: int = Query(default=0, ge=0),
    ) -> StreamingResponse:
        if run_store.get_run(run_id) is None:
            raise HTTPException(status_code=404, detail="Run not found")
        cursor = after
        if last_event_id and last_event_id.isdigit():
            cursor = max(cursor, int(last_event_id))

        async def event_stream() -> AsyncGenerator[str]:
            nonlocal cursor
            for _ in range(300):
                events = run_store.get_events(run_id, after_id=cursor)
                for ev in events:
                    cursor = ev.event_id
                    yield _format_sse(ev.event_id, ev.event_type, ev.payload)
                rec = run_store.get_run(run_id)
                if rec is not None and rec.status in {
                    "completed",
                    "failed",
                    "budget_stopped",
                }:
                    trailing = run_store.get_events(run_id, after_id=cursor)
                    for ev in trailing:
                        cursor = ev.event_id
                        yield _format_sse(ev.event_id, ev.event_type, ev.payload)
                    return
                await asyncio.sleep(0.1)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/documents")
    async def list_documents() -> dict[str, Any]:
        try:
            with psycopg.connect(_postgres_dsn(), connect_timeout=2) as conn:
                rows = conn.execute(
                    """
                    SELECT d.document_id, d.title, d.publisher, d.source_uri,
                           d.content_hash, d.created_at, COUNT(p.passage_id) AS passage_count
                    FROM documents d
                    LEFT JOIN document_passages p ON p.document_id = d.document_id
                    GROUP BY d.document_id
                    ORDER BY d.created_at DESC
                    """
                ).fetchall()
            return {
                "documents": [
                    {
                        "document_id": r[0],
                        "title": r[1],
                        "publisher": r[2],
                        "source_uri": r[3],
                        "content_hash": r[4],
                        "created_at": r[5].isoformat() if r[5] else None,
                        "passage_count": int(r[6]),
                    }
                    for r in rows
                ],
                "available": True,
            }
        except Exception:
            return {"documents": [], "available": False}

    @app.post("/api/documents/upload")
    async def upload_document(
        file: Annotated[UploadFile, File()],
    ) -> dict[str, Any]:
        filename = (file.filename or "").strip()
        if not filename.lower().endswith((".md", ".txt")):
            raise HTTPException(
                status_code=400, detail="Only .md and .txt files are supported."
            )
        raw_bytes = await file.read(2_000_001)
        if len(raw_bytes) > 2_000_000:
            raise HTTPException(status_code=413, detail="File exceeds 2 MB limit.")
        text = raw_bytes.decode("utf-8", errors="replace").strip()
        if not text:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        try:
            settings = load_settings()
        except ConfigurationError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None

        title = Path(filename).stem.replace("_", " ").replace("-", " ").title()
        publisher = "user-upload"
        for line in text.splitlines()[:6]:
            if line.lower().startswith("publisher:"):
                publisher = line.split(":", 1)[1].strip() or publisher
            elif line.startswith("# "):
                title = line[2:].strip() or title

        async with OpenAICompatibleGateway(settings, timeout_seconds=120) as raw_gw:
            resilient = ResilientGateway(raw_gw)
            doc_store = PgVectorDocumentStore(
                _postgres_dsn(),
                resilient,
                embed_model=os.getenv("AI_GATEWAY_EMBED_MODEL", "verilens-embed"),
            )
            snapshot, count = await doc_store.ingest_text(
                title=title,
                content=text,
                publisher=publisher,
                source_uri=f"doc://upload/{Path(filename).name}",
                metadata={"filename": Path(filename).name},
            )
        return {
            "document_id": snapshot.source_id,
            "title": snapshot.title,
            "publisher": snapshot.publisher,
            "passages_indexed": count,
        }

    @app.get("/api/evaluations")
    async def get_evaluations() -> dict[str, Any]:
        datasets_dir = Path("evals/datasets")
        datasets: list[dict[str, Any]] = []
        if datasets_dir.is_dir():
            for path in sorted(datasets_dir.glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    cases = data.get("cases", [])
                    labelled = sum(
                        1 for c in cases if c.get("human_verdict") is not None
                    )
                    datasets.append(
                        {
                            "split": data.get("split", path.stem),
                            "version": data.get("version", "unknown"),
                            "case_count": len(cases),
                            "human_labelled_count": labelled,
                        }
                    )
                except ValueError:
                    continue

        results_dir = Path("evals/results")
        latest_frozen: dict[str, Any] | None = None
        latest_live: dict[str, Any] | None = None
        frozen_path = results_dir / "latest_frozen_eval.json"
        live_path = results_dir / "latest_live_eval.json"
        if frozen_path.is_file():
            try:
                latest_frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
            except ValueError:
                latest_frozen = None
        if live_path.is_file():
            try:
                latest_live = json.loads(live_path.read_text(encoding="utf-8"))
            except ValueError:
                latest_live = None

        return {
            "datasets": datasets,
            "latest_run": latest_live or latest_frozen,
            "latest_frozen_run": latest_frozen,
            "latest_live_run": latest_live,
        }

    @app.get("/api/snapshots/{filename}")
    async def get_snapshot(filename: str) -> dict[str, Any]:
        target = _safe_snapshot_path(filename)
        try:
            return json.loads(target.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise HTTPException(
                status_code=500, detail="Snapshot JSON unreadable"
            ) from exc

    return app


app = create_app()
