"""PostgreSQL + pgvector document ingestion and cosine-similarity retriever."""

from __future__ import annotations

import logging
import math
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql as pg_sql
from psycopg.types.json import Jsonb

from verilens.gateway import EmbeddingRequest
from verilens.gateway_resilience import ResilientGateway
from verilens.retrieval.snapshots import SnapshotStore, hash_text, prepare_passages
from verilens.schemas import EvidencePassage, SourceSnapshot, stable_id
from verilens.tracing import ResearchTracer

logger = logging.getLogger(__name__)

DEFAULT_EMBEDDING_DIMS = 768
DEFAULT_MIN_SIMILARITY = float(os.getenv("DOC_MIN_SIMILARITY", "0.55"))
DEFAULT_HIGH_SIMILARITY_BYPASS = float(os.getenv("DOC_HIGH_SIMILARITY_BYPASS", "0.72"))

_GENERIC_DOC_WORDS = frozenset(
    {
        "python",
        "http",
        "data",
        "file",
        "files",
        "standard",
        "system",
        "library",
        "protocol",
        "mode",
        "type",
        "version",
        "using",
        "used",
    }
)

_DOC_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "are",
        "was",
        "were",
        "how",
        "what",
        "when",
        "where",
        "many",
        "much",
        "does",
        "can",
        "will",
        "into",
        "about",
        "there",
        "have",
        "has",
        "one",
        "two",
        "compared",
    }
)


def extract_content_tokens(text: str) -> set[str]:
    """Extract meaningful keywords, preserving short technical terms and numbers."""
    raw = re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]*", text.lower())
    return {
        tok.strip("._-")
        for tok in raw
        if (len(tok.strip("._-")) >= 2) and tok.strip("._-") not in _DOC_STOPWORDS
    }


def passes_doc_relevance(
    query: str,
    title: str,
    text: str,
    similarity: float,
    *,
    min_similarity: float = DEFAULT_MIN_SIMILARITY,
    high_similarity_bypass: float = DEFAULT_HIGH_SIMILARITY_BYPASS,
    require_keyword_overlap: bool = True,
) -> bool:
    """Filter document passages using configurable cosine + keyword rules."""
    if similarity < min_similarity:
        return False
    if not require_keyword_overlap or similarity >= high_similarity_bypass:
        return True
    q_tokens = extract_content_tokens(query)
    if not q_tokens:
        return True
    haystack = extract_content_tokens(f"{title} {text}")
    overlap = q_tokens & haystack
    if not overlap:
        return False
    # Prevent a single broad word like "python" from matching an unrelated corpus note (e.g. tomllib on pathlib).
    specific_q = q_tokens - _GENERIC_DOC_WORDS
    if specific_q and not (specific_q & haystack) and len(overlap) < 2:
        return False
    return True


_SCHEMA_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
    document_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    publisher TEXT NOT NULL,
    source_uri TEXT NOT NULL,
    author TEXT,
    doi TEXT,
    content_hash TEXT NOT NULL,
    snapshot_path TEXT,
    metadata JSONB NOT NULL DEFAULT '{{}}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS document_passages (
    passage_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    location TEXT NOT NULL,
    text TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    embedding vector({dims}) NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{{}}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_document_passages_doc
    ON document_passages (document_id);
"""


def _vector_literal(vec: tuple[float, ...] | list[float]) -> str:
    return "[" + ",".join(f"{float(v):.8f}" for v in vec) + "]"


def _cosine_similarity(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _extract_file_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


class PgVectorDocumentStore:
    """Persist and query document passages using PostgreSQL + pgvector."""

    def __init__(
        self,
        dsn: str,
        gateway: ResilientGateway,
        *,
        embed_model: str = "verilens-embed",
        embedding_dims: int = DEFAULT_EMBEDDING_DIMS,
        min_similarity: float = DEFAULT_MIN_SIMILARITY,
        high_similarity_bypass: float = DEFAULT_HIGH_SIMILARITY_BYPASS,
        require_keyword_overlap: bool = True,
        snapshot_store: SnapshotStore | None = None,
        tracer: ResearchTracer | None = None,
    ) -> None:
        self.dsn = dsn
        self.gateway = gateway
        self.embed_model = embed_model
        self.embedding_dims = embedding_dims
        self.min_similarity = min_similarity
        self.high_similarity_bypass = high_similarity_bypass
        self.require_keyword_overlap = require_keyword_overlap
        self.snapshots = snapshot_store or SnapshotStore()
        self.tracer = tracer
        self.last_sources: list[SourceSnapshot] = []

    def ensure_schema(self) -> None:
        query = pg_sql.SQL(_SCHEMA_SQL).format(dims=pg_sql.Literal(self.embedding_dims))
        with psycopg.connect(self.dsn, autocommit=True) as conn:
            conn.execute(query)

    def list_documents(self) -> list[dict[str, Any]]:
        with psycopg.connect(self.dsn) as conn:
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
        return [
            {
                "document_id": row[0],
                "title": row[1],
                "publisher": row[2],
                "source_uri": row[3],
                "content_hash": row[4],
                "created_at": row[5].isoformat() if row[5] else None,
                "passage_count": int(row[6]),
            }
            for row in rows
        ]

    async def ingest_text(
        self,
        *,
        title: str,
        content: str,
        publisher: str = "local-corpus",
        source_uri: str | None = None,
        author: str | None = None,
        doi: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        max_passages: int = 24,
    ) -> tuple[SourceSnapshot, int]:
        """Chunk, embed through the AI Gateway, and upsert into pgvector."""
        uri = source_uri or f"doc://local/{stable_id('file', title)}"
        snapshot, cleaned = self.snapshots.save(
            origin_type="document",
            title=title,
            url=uri,
            canonical_url=uri,
            publisher=publisher,
            content=content,
            author=author,
            doi=doi,
        )
        passages = prepare_passages(snapshot, cleaned, max_passages=max_passages)
        if not passages:
            return snapshot, 0

        emb_result = await self.gateway.embed(
            EmbeddingRequest(
                model=self.embed_model,
                agent="document_indexer",
                inputs=tuple(p.text for p in passages),
            )
        )
        vectors = emb_result.result.vectors
        if len(vectors[0]) != self.embedding_dims:
            raise ValueError(
                f"Expected {self.embedding_dims}-dim embedding, got {len(vectors[0])}"
            )

        self.ensure_schema()
        meta_json = Jsonb(dict(metadata) if metadata else {})
        with psycopg.connect(self.dsn) as conn:
            conn.execute(
                """
                INSERT INTO documents
                    (document_id, title, publisher, source_uri, author, doi,
                     content_hash, snapshot_path, metadata)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (document_id) DO UPDATE SET
                    title = EXCLUDED.title,
                    publisher = EXCLUDED.publisher,
                    author = EXCLUDED.author,
                    doi = EXCLUDED.doi,
                    content_hash = EXCLUDED.content_hash,
                    snapshot_path = EXCLUDED.snapshot_path,
                    metadata = EXCLUDED.metadata
                """,
                (
                    snapshot.source_id,
                    snapshot.title,
                    snapshot.publisher,
                    snapshot.canonical_url,
                    snapshot.author,
                    snapshot.doi,
                    snapshot.content_hash,
                    snapshot.snapshot_path,
                    meta_json,
                ),
            )
            conn.execute(
                "DELETE FROM document_passages WHERE document_id = %s",
                (snapshot.source_id,),
            )
            for passage, vector in zip(passages, vectors, strict=True):
                conn.execute(
                    """
                    INSERT INTO document_passages
                        (passage_id, document_id, location, text, content_hash,
                         embedding, metadata)
                    VALUES (%s, %s, %s, %s, %s, %s::vector, %s)
                    """,
                    (
                        passage.passage_id,
                        snapshot.source_id,
                        passage.location,
                        passage.text,
                        passage.content_hash,
                        _vector_literal(vector),
                        meta_json,
                    ),
                )
            conn.commit()
        return snapshot, len(passages)

    async def ingest_directory(self, directory: Path) -> list[tuple[str, int]]:
        """Ingest all .md and .txt files in a directory into pgvector."""
        results: list[tuple[str, int]] = []
        for path in sorted(directory.iterdir()):
            if not path.is_file() or path.suffix.lower() not in {".md", ".txt"}:
                continue
            text = _extract_file_text(path)
            title = path.stem.replace("_", " ").replace("-", " ").title()
            publisher = "local-corpus"
            for line in text.splitlines()[:6]:
                if line.lower().startswith("publisher:"):
                    publisher = line.split(":", 1)[1].strip() or publisher
                elif line.startswith("# "):
                    title = line[2:].strip() or title
            snapshot, count = await self.ingest_text(
                title=title,
                content=text,
                publisher=publisher,
                source_uri=f"doc://corpus/{path.name}",
                metadata={"filename": path.name},
            )
            results.append((snapshot.title, count))
        return results

    async def retrieve(
        self,
        query: str,
        *,
        filters: Mapping[str, object] | None = None,
        top_k: int = 5,
    ) -> list[EvidencePassage]:
        """Embed query via the AI Gateway and return top-k pgvector passages."""
        self.last_sources = []
        if not query.strip():
            return []
        emb_result = await self.gateway.embed(
            EmbeddingRequest(
                model=self.embed_model,
                agent="document_search",
                inputs=(query,),
            )
        )
        vec_literal = _vector_literal(emb_result.result.vectors[0])
        publisher_filter = (
            str(filters["publisher"]) if filters and filters.get("publisher") else None
        )
        limit_k = max(1, min(top_k, 20))

        with psycopg.connect(self.dsn) as conn:
            if publisher_filter is not None:
                rows = conn.execute(
                    """
                    SELECT p.passage_id, d.document_id, d.title, d.source_uri,
                           d.publisher, d.author, d.doi, p.location, p.text,
                           p.content_hash, d.snapshot_path, d.created_at,
                           1 - (p.embedding <=> %s::vector) AS similarity
                    FROM document_passages p
                    JOIN documents d ON d.document_id = p.document_id
                    WHERE d.publisher = %s
                    ORDER BY p.embedding <=> %s::vector
                    LIMIT %s
                    """,
                    (vec_literal, publisher_filter, vec_literal, limit_k),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT p.passage_id, d.document_id, d.title, d.source_uri,
                           d.publisher, d.author, d.doi, p.location, p.text,
                           p.content_hash, d.snapshot_path, d.created_at,
                           1 - (p.embedding <=> %s::vector) AS similarity
                    FROM document_passages p
                    JOIN documents d ON d.document_id = p.document_id
                    ORDER BY p.embedding <=> %s::vector
                    LIMIT %s
                    """,
                    (vec_literal, vec_literal, limit_k),
                ).fetchall()

        passages: list[EvidencePassage] = []
        seen_sources: dict[str, SourceSnapshot] = {}
        for row in rows:
            similarity = float(row[12])
            if not passes_doc_relevance(
                query,
                str(row[2]),
                str(row[8]),
                similarity,
                min_similarity=self.min_similarity,
                high_similarity_bypass=self.high_similarity_bypass,
                require_keyword_overlap=self.require_keyword_overlap,
            ):
                continue
            source_id = str(row[1])
            retrieved_at = row[11].isoformat() if row[11] else ""
            if source_id not in seen_sources:
                seen_sources[source_id] = SourceSnapshot(
                    source_id=source_id,
                    origin_type="document",
                    title=str(row[2]),
                    url=str(row[3]),
                    canonical_url=str(row[3]),
                    publisher=str(row[4]),
                    author=row[5],
                    doi=row[6],
                    content_hash=hash_text(str(row[8])),
                    snapshot_path=row[10],
                    retrieved_at=retrieved_at,
                )
            passages.append(
                EvidencePassage(
                    passage_id=str(row[0]),
                    source_id=source_id,
                    origin_type="document",
                    title=str(row[2]),
                    url=str(row[3]),
                    canonical_url=str(row[3]),
                    publisher=str(row[4]),
                    author=row[5],
                    doi=row[6],
                    location=str(row[7]),
                    text=str(row[8]),
                    content_hash=str(row[9]),
                    snapshot_path=row[10],
                    retrieved_at=retrieved_at,
                    score=similarity,
                )
            )
        self.last_sources = list(seen_sources.values())
        if self.tracer is not None:
            self.tracer.record_event(
                name="document_search_completed",
                metadata={
                    "query": query,
                    "backend": "pgvector",
                    "sources": len(self.last_sources),
                    "passages": len(passages),
                },
            )
        return passages


class InMemoryDocumentRetriever:
    """Lexical/vector-compatible Retriever for deterministic offline testing."""

    def __init__(self, passages: list[EvidencePassage]) -> None:
        self._passages = list(passages)
        self.last_sources: list[SourceSnapshot] = []

    async def retrieve(
        self,
        query: str,
        *,
        filters: Mapping[str, object] | None = None,
        top_k: int = 5,
    ) -> list[EvidencePassage]:
        tokens = set(re.findall(r"\w{3,}", query.lower()))
        scored: list[tuple[float, EvidencePassage]] = []
        for p in self._passages:
            if (
                filters
                and filters.get("publisher")
                and p.publisher != filters["publisher"]
            ):
                continue
            ptokens = set(re.findall(r"\w{3,}", (p.title + " " + p.text).lower()))
            overlap = len(tokens & ptokens) / max(1, len(tokens)) if tokens else 0.0
            if overlap > 0:
                scored.append(
                    (overlap, p.model_copy(update={"score": round(overlap, 3)}))
                )
        scored.sort(key=lambda item: item[0], reverse=True)
        chosen = [p for _, p in scored[:top_k]]
        seen: dict[str, SourceSnapshot] = {}
        for p in chosen:
            if p.source_id not in seen:
                seen[p.source_id] = SourceSnapshot(
                    source_id=p.source_id,
                    origin_type=p.origin_type,
                    title=p.title,
                    url=p.url,
                    canonical_url=p.canonical_url,
                    publisher=p.publisher,
                    author=p.author,
                    doi=p.doi,
                    content_hash=p.content_hash,
                    snapshot_path=p.snapshot_path,
                    retrieved_at=p.retrieved_at,
                )
        self.last_sources = list(seen.values())
        return chosen
