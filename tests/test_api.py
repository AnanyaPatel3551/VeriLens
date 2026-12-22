"""Offline FastAPI backend tests covering runs, SSE replay, safety, and evals."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from verilens.api import create_app
from verilens.storage import InMemoryRunStore


def test_api_fixture_run_sse_replay_and_report() -> None:
    store = InMemoryRunStore()
    app = create_app(store=store)

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            # Validation rejects neither web nor docs selected.
            bad = await client.post(
                "/api/research",
                json={
                    "question": "Valid length question?",
                    "use_web": False,
                    "use_documents": False,
                },
            )
            assert bad.status_code == 400

            # Start fixture run with idempotency key.
            created = await client.post(
                "/api/research",
                json={
                    "question": "How many bytes are in one MiB compared to one MB?",
                    "mode": "fixture",
                    "idempotency_key": "idem-1",
                },
            )
            assert created.status_code == 202
            run_id = created.json()["run_id"]

            # Duplicate idempotency key returns identical run_id.
            dup = await client.post(
                "/api/research",
                json={
                    "question": "How many bytes are in one MiB compared to one MB?",
                    "mode": "fixture",
                    "idempotency_key": "idem-1",
                },
            )
            assert dup.json()["run_id"] == run_id

            # Consume SSE stream until completion.
            stream = await client.get(f"/api/research/{run_id}/events")
            assert stream.status_code == 200
            assert "text/event-stream" in stream.headers["content-type"]
            assert "event: done" in stream.text

            # Reconnecting with high Last-Event-ID yields zero duplicate events.
            replay = await client.get(
                f"/api/research/{run_id}/events", headers={"Last-Event-ID": "999999"}
            )
            assert replay.status_code == 200
            assert replay.text == ""

            # Fetch final validated report.
            report_resp = await client.get(f"/api/research/{run_id}/report")
            assert report_resp.status_code == 200
            report = report_resp.json()
            assert report["status"] == "completed"
            assert report["citation_validation_passed"] is True
            assert report["verdict_counts"]["supported"] == 1

            # History lists the run.
            hist = await client.get("/api/research")
            assert hist.status_code == 200
            assert any(r["run_id"] == run_id for r in hist.json()["runs"])

    asyncio.run(run())


def test_api_blocks_snapshot_path_traversal_and_reports_evals() -> None:
    app = create_app(store=InMemoryRunStore())

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            bad = await client.get("/api/snapshots/..%2F.env")
            assert bad.status_code in {400, 404}
            evals = await client.get("/api/evaluations")
            assert evals.status_code == 200
            assert "datasets" in evals.json()
            missing = await client.get("/api/research/does-not-exist")
            assert missing.status_code == 404

    asyncio.run(run())


@pytest.mark.parametrize("filename", ["bad.exe", "notes.pdf"])
def test_upload_rejects_unsupported_extension(filename: str) -> None:
    app = create_app(store=InMemoryRunStore())

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/documents/upload",
                files={"file": (filename, b"hello", "application/octet-stream")},
            )
            assert resp.status_code == 400

    asyncio.run(run())
