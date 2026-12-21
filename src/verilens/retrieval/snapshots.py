"""Source snapshot persistence and deterministic evidence passage preparation."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from verilens.safety import contains_prompt_injection, sanitize_untrusted_text
from verilens.schemas import EvidencePassage, OriginType, SourceSnapshot, stable_id


def hash_text(text: str) -> str:
    normalized = re.sub(r"\s+", " ", text.lower()).strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def chunk_text(
    text: str, *, chunk_size: int = 900, overlap: int = 120
) -> list[tuple[str, str]]:
    """Split text into overlapping chunks with deterministic location labels."""
    cleaned = sanitize_untrusted_text(text)
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [("offset:0-" + str(len(cleaned)), cleaned)]

    chunks: list[tuple[str, str]] = []
    start = 0
    step = max(1, chunk_size - overlap)
    while start < len(cleaned):
        end = min(len(cleaned), start + chunk_size)
        if end < len(cleaned):
            boundary = cleaned.rfind(" ", start + step // 2, end)
            if boundary > start:
                end = boundary
        piece = cleaned[start:end].strip()
        if piece:
            chunks.append((f"offset:{start}-{end}", piece))
        if end >= len(cleaned):
            break
        start = max(start + 1, end - overlap)
    return chunks


class SnapshotStore:
    """Persist sanitized source snapshots locally under a git-ignored directory."""

    def __init__(self, root_dir: Path | None = Path("snapshots")) -> None:
        self.root_dir = root_dir

    def save(
        self,
        *,
        origin_type: OriginType,
        title: str,
        url: str,
        canonical_url: str,
        publisher: str,
        content: str,
        author: str | None = None,
        doi: str | None = None,
    ) -> tuple[SourceSnapshot, str]:
        cleaned = sanitize_untrusted_text(content)
        content_hash = hash_text(cleaned)
        source_id = stable_id("src", canonical_url)
        flagged = contains_prompt_injection(cleaned)
        snapshot_path: str | None = None

        if self.root_dir is not None:
            self.root_dir.mkdir(parents=True, exist_ok=True)
            rel_name = f"{source_id}_{content_hash[:10]}.json"
            full_path = self.root_dir / rel_name
            snapshot_payload = {
                "source_id": source_id,
                "origin_type": origin_type,
                "title": title,
                "url": url,
                "canonical_url": canonical_url,
                "publisher": publisher,
                "author": author,
                "doi": doi,
                "content_hash": content_hash,
                "untrusted": True,
                "injection_flagged": flagged,
                "content": cleaned,
            }
            full_path.write_text(
                json.dumps(snapshot_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            snapshot_path = full_path.as_posix()

        snapshot = SourceSnapshot(
            source_id=source_id,
            origin_type=origin_type,
            title=title[:300] or canonical_url,
            url=url,
            canonical_url=canonical_url,
            publisher=publisher[:120] or "unknown",
            author=author[:120] if author else None,
            doi=doi,
            content_hash=content_hash,
            snapshot_path=snapshot_path,
            untrusted=True,
            injection_flagged=flagged,
        )
        return snapshot, cleaned


def prepare_passages(
    snapshot: SourceSnapshot,
    content: str,
    *,
    max_passages: int = 4,
    chunk_size: int = 900,
    overlap: int = 120,
    score: float = 0.0,
) -> list[EvidencePassage]:
    """Build deduplicated, provenance-linked EvidencePassage records from a source."""
    seen_hashes: set[str] = set()
    passages: list[EvidencePassage] = []
    for idx, (location, text) in enumerate(
        chunk_text(content, chunk_size=chunk_size, overlap=overlap)
    ):
        text_hash = hash_text(text)
        if text_hash in seen_hashes:
            continue
        seen_hashes.add(text_hash)
        pid = stable_id("psg", f"{snapshot.source_id}:{location}:{text_hash[:10]}")
        passages.append(
            EvidencePassage(
                passage_id=pid,
                source_id=snapshot.source_id,
                origin_type=snapshot.origin_type,
                title=snapshot.title,
                url=snapshot.url,
                canonical_url=snapshot.canonical_url,
                publisher=snapshot.publisher,
                text=text,
                location=f"chunk_{idx} ({location})",
                score=score,
                doi=snapshot.doi,
                author=snapshot.author,
                content_hash=text_hash,
                retrieved_at=snapshot.retrieved_at,
                snapshot_path=snapshot.snapshot_path,
                injection_flagged=snapshot.injection_flagged
                or contains_prompt_injection(text),
            )
        )
        if len(passages) >= max_passages:
            break
    return passages
