"""PostgreSQL and in-memory persistence for research runs and ordered SSE events."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import psycopg
from psycopg.types.json import Jsonb

from verilens.schemas import ResearchReport, ResearchRequest, RunStatus


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass
class RunEventRecord:
    event_id: int
    run_id: str
    event_type: str
    payload: dict[str, Any]
    created_at: str


@dataclass
class RunRecord:
    run_id: str
    session_id: str
    question: str
    status: RunStatus
    use_web: bool
    use_documents: bool
    limits: dict[str, Any]
    mode: str
    report: ResearchReport | None
    verdict_counts: dict[str, int]
    total_tokens: int
    total_cost_usd: float | None
    total_latency_seconds: float | None
    trace_id: str | None
    trace_url: str | None
    error_message: str | None
    created_at: str
    updated_at: str

    def summary_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "session_id": self.session_id,
            "question": self.question,
            "status": self.status,
            "use_web": self.use_web,
            "use_documents": self.use_documents,
            "limits": self.limits,
            "mode": self.mode,
            "verdict_counts": self.verdict_counts,
            "total_tokens": self.total_tokens,
            "total_cost_usd": self.total_cost_usd,
            "total_latency_seconds": self.total_latency_seconds,
            "trace_id": self.trace_id,
            "trace_url": self.trace_url,
            "error_message": self.error_message,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class RunStore(Protocol):
    def create_run(
        self, request: ResearchRequest, *, mode: str = "live"
    ) -> RunRecord: ...
    def get_run(self, run_id: str) -> RunRecord | None: ...
    def list_runs(self, *, limit: int = 25) -> list[RunRecord]: ...
    def mark_status(
        self, run_id: str, status: RunStatus, *, error_message: str | None = None
    ) -> None: ...
    def save_report(self, report: ResearchReport) -> None: ...
    def append_event(
        self, run_id: str, event_type: str, payload: dict[str, Any]
    ) -> RunEventRecord: ...
    def get_events(self, run_id: str, *, after_id: int = 0) -> list[RunEventRecord]: ...


_RUN_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS research_runs (
    run_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    question TEXT NOT NULL,
    status TEXT NOT NULL,
    use_web BOOLEAN NOT NULL DEFAULT TRUE,
    use_documents BOOLEAN NOT NULL DEFAULT TRUE,
    limits_json JSONB NOT NULL,
    mode TEXT NOT NULL DEFAULT 'live',
    report_json JSONB,
    verdict_counts_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    total_cost_usd DOUBLE PRECISION,
    total_latency_seconds DOUBLE PRECISION,
    trace_id TEXT,
    trace_url TEXT,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS research_events (
    event_id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES research_runs(run_id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    payload_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_research_events_run
    ON research_events (run_id, event_id);
"""


class PostgresRunStore:
    """Persistent Postgres store backing API history and resumable SSE streams."""

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    def ensure_schema(self) -> None:
        with psycopg.connect(self.dsn, autocommit=True) as conn:
            conn.execute(_RUN_SCHEMA_SQL)

    def _row_to_record(self, row: tuple[Any, ...]) -> RunRecord:
        report_data = row[8]
        report = ResearchReport.model_validate(report_data) if report_data else None
        return RunRecord(
            run_id=str(row[0]),
            session_id=str(row[1]),
            question=str(row[2]),
            status=row[3],
            use_web=bool(row[4]),
            use_documents=bool(row[5]),
            limits=dict(row[6] or {}),
            mode=str(row[7]),
            report=report,
            verdict_counts=dict(row[9] or {}),
            total_tokens=int(row[10] or 0),
            total_cost_usd=float(row[11]) if row[11] is not None else None,
            total_latency_seconds=float(row[12]) if row[12] is not None else None,
            trace_id=row[13],
            trace_url=row[14],
            error_message=row[15],
            created_at=row[16].isoformat() if row[16] else "",
            updated_at=row[17].isoformat() if row[17] else "",
        )

    def create_run(self, request: ResearchRequest, *, mode: str = "live") -> RunRecord:
        self.ensure_schema()
        limits = request.limits.model_dump(mode="json")
        with psycopg.connect(self.dsn) as conn:
            row = conn.execute(
                """
                INSERT INTO research_runs
                    (run_id, session_id, question, status, use_web, use_documents,
                     limits_json, mode)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (run_id) DO UPDATE SET updated_at = NOW()
                RETURNING run_id, session_id, question, status, use_web, use_documents,
                          limits_json, mode, report_json, verdict_counts_json,
                          total_tokens, total_cost_usd, total_latency_seconds,
                          trace_id, trace_url, error_message, created_at, updated_at
                """,
                (
                    request.run_id,
                    request.session_id,
                    request.question,
                    "pending",
                    request.use_web,
                    request.use_documents,
                    Jsonb(limits),
                    mode,
                ),
            ).fetchone()
            conn.commit()
        assert row is not None
        return self._row_to_record(row)

    def get_run(self, run_id: str) -> RunRecord | None:
        self.ensure_schema()
        with psycopg.connect(self.dsn) as conn:
            row = conn.execute(
                """
                SELECT run_id, session_id, question, status, use_web, use_documents,
                       limits_json, mode, report_json, verdict_counts_json,
                       total_tokens, total_cost_usd, total_latency_seconds,
                       trace_id, trace_url, error_message, created_at, updated_at
                FROM research_runs
                WHERE run_id = %s
                """,
                (run_id,),
            ).fetchone()
        return self._row_to_record(row) if row else None

    def list_runs(self, *, limit: int = 25) -> list[RunRecord]:
        self.ensure_schema()
        with psycopg.connect(self.dsn) as conn:
            rows = conn.execute(
                """
                SELECT run_id, session_id, question, status, use_web, use_documents,
                       limits_json, mode, report_json, verdict_counts_json,
                       total_tokens, total_cost_usd, total_latency_seconds,
                       trace_id, trace_url, error_message, created_at, updated_at
                FROM research_runs
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (max(1, min(limit, 100)),),
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def mark_status(
        self, run_id: str, status: RunStatus, *, error_message: str | None = None
    ) -> None:
        with psycopg.connect(self.dsn) as conn:
            conn.execute(
                """
                UPDATE research_runs
                SET status = %s, error_message = %s, updated_at = NOW()
                WHERE run_id = %s
                """,
                (status, error_message, run_id),
            )
            conn.commit()

    def save_report(self, report: ResearchReport) -> None:
        with psycopg.connect(self.dsn) as conn:
            conn.execute(
                """
                UPDATE research_runs
                SET status = %s,
                    report_json = %s,
                    verdict_counts_json = %s,
                    total_tokens = %s,
                    total_cost_usd = %s,
                    total_latency_seconds = %s,
                    trace_id = %s,
                    trace_url = %s,
                    updated_at = NOW()
                WHERE run_id = %s
                """,
                (
                    report.status,
                    Jsonb(report.model_dump(mode="json")),
                    Jsonb(report.verdict_counts),
                    report.total_tokens,
                    report.total_cost_usd,
                    report.total_latency_seconds,
                    report.trace_id,
                    report.trace_url,
                    report.run_id,
                ),
            )
            conn.commit()

    def append_event(
        self, run_id: str, event_type: str, payload: dict[str, Any]
    ) -> RunEventRecord:
        with psycopg.connect(self.dsn) as conn:
            row = conn.execute(
                """
                INSERT INTO research_events (run_id, event_type, payload_json)
                VALUES (%s, %s, %s)
                RETURNING event_id, created_at
                """,
                (run_id, event_type, Jsonb(payload)),
            ).fetchone()
            conn.commit()
        assert row is not None
        return RunEventRecord(
            event_id=int(row[0]),
            run_id=run_id,
            event_type=event_type,
            payload=payload,
            created_at=row[1].isoformat() if row[1] else _utc_now(),
        )

    def get_events(self, run_id: str, *, after_id: int = 0) -> list[RunEventRecord]:
        with psycopg.connect(self.dsn) as conn:
            rows = conn.execute(
                """
                SELECT event_id, run_id, event_type, payload_json, created_at
                FROM research_events
                WHERE run_id = %s AND event_id > %s
                ORDER BY event_id ASC
                """,
                (run_id, after_id),
            ).fetchall()
        return [
            RunEventRecord(
                event_id=int(r[0]),
                run_id=str(r[1]),
                event_type=str(r[2]),
                payload=dict(r[3] or {}),
                created_at=r[4].isoformat() if r[4] else "",
            )
            for r in rows
        ]


class InMemoryRunStore:
    """Thread-safe-enough single-process store for deterministic API tests."""

    def __init__(self) -> None:
        self._runs: dict[str, RunRecord] = {}
        self._events: dict[str, list[RunEventRecord]] = {}
        self._seq = 0

    def create_run(self, request: ResearchRequest, *, mode: str = "live") -> RunRecord:
        if request.run_id in self._runs:
            return self._runs[request.run_id]
        now = _utc_now()
        record = RunRecord(
            run_id=request.run_id,
            session_id=request.session_id,
            question=request.question,
            status="pending",
            use_web=request.use_web,
            use_documents=request.use_documents,
            limits=request.limits.model_dump(mode="json"),
            mode=mode,
            report=None,
            verdict_counts={},
            total_tokens=0,
            total_cost_usd=None,
            total_latency_seconds=None,
            trace_id=None,
            trace_url=None,
            error_message=None,
            created_at=now,
            updated_at=now,
        )
        self._runs[request.run_id] = record
        self._events[request.run_id] = []
        return record

    def get_run(self, run_id: str) -> RunRecord | None:
        return self._runs.get(run_id)

    def list_runs(self, *, limit: int = 25) -> list[RunRecord]:
        return sorted(self._runs.values(), key=lambda r: r.created_at, reverse=True)[
            :limit
        ]

    def mark_status(
        self, run_id: str, status: RunStatus, *, error_message: str | None = None
    ) -> None:
        rec = self._runs[run_id]
        rec.status = status
        rec.error_message = error_message
        rec.updated_at = _utc_now()

    def save_report(self, report: ResearchReport) -> None:
        rec = self._runs[report.run_id]
        rec.status = report.status
        rec.report = report
        rec.verdict_counts = dict(report.verdict_counts)
        rec.total_tokens = report.total_tokens
        rec.total_cost_usd = report.total_cost_usd
        rec.total_latency_seconds = report.total_latency_seconds
        rec.trace_id = report.trace_id
        rec.trace_url = report.trace_url
        rec.updated_at = _utc_now()

    def append_event(
        self, run_id: str, event_type: str, payload: dict[str, Any]
    ) -> RunEventRecord:
        self._seq += 1
        rec = RunEventRecord(
            event_id=self._seq,
            run_id=run_id,
            event_type=event_type,
            payload=json.loads(json.dumps(payload)),
            created_at=_utc_now(),
        )
        self._events.setdefault(run_id, []).append(rec)
        return rec

    def get_events(self, run_id: str, *, after_id: int = 0) -> list[RunEventRecord]:
        return [e for e in self._events.get(run_id, []) if e.event_id > after_id]
