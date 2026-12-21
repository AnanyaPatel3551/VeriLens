"""Clean retriever contract so STAIR/hybrid retrieval can swap in later."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from verilens.schemas import EvidencePassage


class Retriever(Protocol):
    """Unified interface implemented by Web, pgvector, and future hybrid retrievers."""

    async def retrieve(
        self,
        query: str,
        *,
        filters: Mapping[str, object] | None = None,
        top_k: int = 5,
    ) -> list[EvidencePassage]: ...
