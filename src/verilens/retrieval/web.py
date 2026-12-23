"""Zero-cost web retrieval using Tavily (if configured) or public research APIs."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping
from html.parser import HTMLParser
from urllib.parse import quote, urlsplit

import httpx

from verilens.retrieval.snapshots import SnapshotStore, prepare_passages
from verilens.safety import UnsafeURLError, sanitize_untrusted_text, validate_public_url
from verilens.schemas import EvidencePassage, SourceSnapshot
from verilens.tracing import ResearchTracer

logger = logging.getLogger(__name__)


class _TextExtractor(HTMLParser):
    """Lightweight stdlib HTML-to-text extractor skipping scripts and styles."""

    _SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "nav", "footer"})

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in self._SKIP_TAGS:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            stripped = data.strip()
            if stripped:
                self._parts.append(stripped)

    def text(self) -> str:
        return "\n".join(self._parts)


def extract_readable_text(html: str, *, max_chars: int = 20_000) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    return sanitize_untrusted_text(parser.text(), max_chars=max_chars)


_QUERY_STOPWORDS = frozenset(
    {
        "what",
        "when",
        "where",
        "which",
        "whose",
        "whom",
        "how",
        "many",
        "much",
        "there",
        "are",
        "the",
        "and",
        "for",
        "with",
        "does",
        "did",
        "can",
        "could",
        "will",
        "would",
        "that",
        "this",
        "from",
        "into",
        "about",
        "itself",
        "support",
        "explain",
        "compare",
        "compared",
        "between",
        "reading",
        "writing",
        "files",
        "objects",
        "one",
        "two",
        "three",
        "include",
        "includes",
        "including",
        "in",
        "of",
        "to",
        "is",
        "on",
        "or",
        "by",
        "an",
        "be",
    }
)


_GENERIC_TECH_TERMS = frozenset(
    {
        "python",
        "file",
        "object",
        "standard",
        "library",
        "binary",
        "decimal",
        "data",
        "system",
    }
)


def shorten_query(query: str, *, max_terms: int = 4) -> str:
    """Deterministically select the most specific entities, technical terms, and numbers."""
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]*", query)
    kept: list[tuple[int, str]] = []
    seen: set[str] = set()
    for idx, tok in enumerate(tokens):
        clean = tok.strip(".,?!:;")
        norm = clean.lower().strip("._-")
        if len(norm) < 2 or norm in _QUERY_STOPWORDS or norm in seen:
            continue
        seen.add(norm)
        kept.append((idx, clean))

    if len(kept) <= max_terms:
        return " ".join(tok for _, tok in kept)

    def _specificity(entry: tuple[int, str]) -> tuple[int, int]:
        _, tok = entry
        low = tok.lower()
        is_generic = 1 if low in _GENERIC_TECH_TERMS else 0
        has_digits = 1 if any(ch.isdigit() for ch in tok) else 0
        has_mixed_or_sym = (
            1
            if (any(ch.isupper() for ch in tok[1:]) or "_" in tok or "-" in tok)
            else 0
        )
        # Prefer specific identifiers (e.g. tomllib, MiB, mebibyte) over broad words (Python, file).
        score = (
            (1 - is_generic) * 10
            + has_mixed_or_sym * 4
            + min(len(tok), 10)
            - has_digits * 2
        )
        return (score, -entry[0])

    selected = sorted(kept, key=_specificity, reverse=True)[:max_terms]
    selected.sort(key=lambda entry: entry[0])
    return " ".join(tok for _, tok in selected)


def _publisher_from_url(url: str) -> str:
    host = (urlsplit(url).hostname or "unknown").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _reconstruct_openalex_abstract(
    inverted_index: Mapping[str, list[int]] | None,
) -> str:
    if not inverted_index:
        return ""
    words: dict[int, str] = {}
    for word, positions in inverted_index.items():
        if not isinstance(positions, list):
            continue
        for pos in positions:
            if isinstance(pos, int) and pos >= 0:
                words[pos] = word
    return " ".join(words[k] for k in sorted(words))


class WebRetriever:
    """Real web retriever implementing the shared Retriever protocol.

    Uses Tavily when TAVILY_API_KEY is supplied, otherwise queries free,
    key-less Wikipedia MediaWiki and OpenAlex APIs ($0 cost).
    """

    def __init__(
        self,
        *,
        snapshot_store: SnapshotStore | None = None,
        tracer: ResearchTracer | None = None,
        tavily_api_key: str | None = None,
        timeout_seconds: float = 15.0,
        max_passages_per_source: int = 3,
        resolve_dns: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.snapshots = snapshot_store or SnapshotStore()
        self.tracer = tracer
        self.tavily_api_key = (
            tavily_api_key
            if tavily_api_key is not None
            else os.getenv("TAVILY_API_KEY")
        )
        self.timeout_seconds = timeout_seconds
        self.max_passages_per_source = max_passages_per_source
        self.resolve_dns = resolve_dns
        self._transport = transport
        self.last_sources: list[SourceSnapshot] = []

    async def _search_tavily(
        self, client: httpx.AsyncClient, query: str, top_k: int
    ) -> list[dict[str, str | None]]:
        if not self.tavily_api_key:
            return []
        response = await client.post(
            "https://api.tavily.com/search",
            json={
                "api_key": self.tavily_api_key,
                "query": query,
                "search_depth": "basic",
                "max_results": top_k,
                "include_raw_content": False,
            },
        )
        response.raise_for_status()
        data = response.json()
        items: list[dict[str, str | None]] = []
        for row in data.get("results", [])[:top_k]:
            url = row.get("url")
            content = row.get("content") or ""
            if not isinstance(url, str) or not content.strip():
                continue
            items.append(
                {
                    "title": str(row.get("title") or url),
                    "url": url,
                    "publisher": _publisher_from_url(url),
                    "content": str(content),
                    "author": None,
                    "doi": None,
                }
            )
        return items

    async def _search_wikipedia(
        self, client: httpx.AsyncClient, query: str, top_k: int
    ) -> list[dict[str, str | None]]:
        search_resp = await client.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": min(top_k + 2, 6),
                "format": "json",
            },
        )
        search_resp.raise_for_status()
        hits = [
            hit
            for hit in search_resp.json().get("query", {}).get("search", [])
            if "(disambiguation)" not in str(hit.get("title") or "").lower()
            and str(hit.get("title") or "").strip().lower() not in {"mib", "mb", "gb"}
        ]
        if not hits:
            return []
        titles = "|".join(str(hit["title"]) for hit in hits[:top_k] if hit.get("title"))
        extract_resp = await client.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "prop": "extracts",
                "explaintext": "1",
                "exchars": "2500",
                "titles": titles,
                "format": "json",
            },
        )
        extract_resp.raise_for_status()
        pages = extract_resp.json().get("query", {}).get("pages", {})
        items: list[dict[str, str | None]] = []
        for page in pages.values():
            if not isinstance(page, dict):
                continue
            title = str(page.get("title") or "").strip()
            extract = str(page.get("extract") or "").strip()
            if (
                not title
                or not extract
                or "(disambiguation)" in title.lower()
                or "may refer to:" in extract[:180].lower()
            ):
                continue
            url = "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_"))
            items.append(
                {
                    "title": title,
                    "url": url,
                    "publisher": "en.wikipedia.org",
                    "content": extract,
                    "author": None,
                    "doi": None,
                }
            )
        return items

    async def _search_openalex(
        self, client: httpx.AsyncClient, query: str, top_k: int
    ) -> list[dict[str, str | None]]:
        resp = await client.get(
            "https://api.openalex.org/works",
            params={"search": query, "per-page": min(top_k, 5)},
        )
        resp.raise_for_status()
        results = resp.json().get("results", [])
        items: list[dict[str, str | None]] = []
        for work in results[:top_k]:
            abstract = _reconstruct_openalex_abstract(
                work.get("abstract_inverted_index")
            )
            title = str(work.get("title") or "").strip()
            doi = work.get("doi")
            primary_loc = work.get("primary_location") or {}
            source_info = primary_loc.get("source") or {}
            url = (
                primary_loc.get("landing_page_url")
                or (str(doi) if doi else None)
                or work.get("id")
            )
            if not isinstance(url, str) or not (abstract or title):
                continue
            authors = [
                str(a.get("author", {}).get("display_name"))
                for a in (work.get("authorships") or [])[:3]
                if a.get("author", {}).get("display_name")
            ]
            publisher = str(source_info.get("display_name") or _publisher_from_url(url))
            content = f"{title}\n\n{abstract}" if abstract else title
            items.append(
                {
                    "title": title or url,
                    "url": url,
                    "publisher": publisher,
                    "content": content,
                    "author": ", ".join(authors) if authors else None,
                    "doi": str(doi) if doi else None,
                }
            )
        return items

    async def retrieve(
        self,
        query: str,
        *,
        filters: Mapping[str, object] | None = None,
        top_k: int = 5,
    ) -> list[EvidencePassage]:
        """Search public web sources, validate URLs, snapshot content, return passages."""
        self.last_sources = []
        if not query.strip():
            return []
        raw_items: list[dict[str, str | None]] = []
        headers = {
            "User-Agent": "VeriLensResearchBot/0.1 (https://github.com/AnanyaPatel3551/VeriLens)"
        }

        def _filter_items(
            items: list[dict[str, str | None]], tokens: set[str]
        ) -> list[dict[str, str | None]]:
            if not tokens:
                return list(items)

            def _relevance_score(item: dict[str, str | None]) -> tuple[int, int]:
                title_l = (item.get("title") or "").lower()
                body_l = (item.get("content") or "")[:600].lower()
                title_hits = sum(1 for tok in tokens if tok in title_l)
                body_hits = sum(1 for tok in tokens if tok in body_l)
                return (
                    title_hits * 2 + body_hits,
                    1 if item.get("publisher") == "en.wikipedia.org" else 0,
                )

            min_hits = 2 if len(tokens) >= 2 else 1
            matched: list[dict[str, str | None]] = []
            for item in items:
                title_l = (item.get("title") or "").lower()
                body_l = (item.get("content") or "")[:600].lower()
                title_hits = sum(1 for tok in tokens if tok in title_l)
                total_hits = sum(1 for tok in tokens if tok in (title_l + " " + body_l))
                # Reject off-topic abstracts matching only a single broad keyword (e.g. "python").
                if title_hits >= 1 or total_hits >= min_hits:
                    matched.append(item)
            matched.sort(key=_relevance_score, reverse=True)
            return matched

        def _extract_tokens(q: str) -> set[str]:
            return {
                tok.strip("._-")
                for tok in re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]*", q.lower())
                if len(tok.strip("._-")) >= 2
                and tok.strip("._-") not in _QUERY_STOPWORDS
            }

        async def _run_search(
            client: httpx.AsyncClient, q: str
        ) -> list[dict[str, str | None]]:
            found: list[dict[str, str | None]] = []
            if self.tavily_api_key:
                try:
                    found.extend(await self._search_tavily(client, q, top_k))
                except httpx.HTTPError:
                    logger.warning("tavily_search_failed")
            else:
                for source_name, fetcher in (
                    ("wikipedia", self._search_wikipedia),
                    ("openalex", self._search_openalex),
                ):
                    try:
                        sub_k = max(1, (top_k + 1) // 2)
                        found.extend(await fetcher(client, q, sub_k))
                    except (httpx.HTTPError, ValueError):
                        logger.warning(
                            "public_web_source_failed", extra={"source": source_name}
                        )
            return found

        reformulated_query: str | None = None
        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            follow_redirects=False,
            trust_env=False,
            headers=headers,
            transport=self._transport,
        ) as client:
            raw_items = await _run_search(client, query)
            q_tokens = _extract_tokens(query)
            filtered_items = _filter_items(raw_items, q_tokens)

            # Bounded single-retry query reformulation when a verbose query yields 0 hits.
            if not filtered_items:
                candidate_short = shorten_query(query, max_terms=4)
                if candidate_short and candidate_short.lower() != query.strip().lower():
                    reformulated_query = candidate_short
                    retry_items = await _run_search(client, candidate_short)
                    retry_tokens = _extract_tokens(candidate_short)
                    filtered_items = _filter_items(retry_items, retry_tokens)
                    if not filtered_items and len(candidate_short.split()) > 2:
                        shorter = shorten_query(query, max_terms=2)
                        if shorter and shorter.lower() != candidate_short.lower():
                            reformulated_query = shorter
                            retry_items = await _run_search(client, shorter)
                            filtered_items = _filter_items(
                                retry_items, _extract_tokens(shorter)
                            )
                    if self.tracer is not None:
                        self.tracer.record_event(
                            name="web_query_reformulated",
                            metadata={
                                "original_query": query,
                                "reformulated_query": reformulated_query,
                                "recovered_hits": len(filtered_items),
                            },
                        )

        passages: list[EvidencePassage] = []
        seen_urls: set[str] = set()
        for item in filtered_items:
            raw_url = item.get("url") or ""
            try:
                canonical = validate_public_url(raw_url, resolve_dns=self.resolve_dns)
            except UnsafeURLError:
                logger.warning("rejected_unsafe_url")
                continue
            if canonical in seen_urls:
                continue
            content = item.get("content") or ""
            if not content.strip():
                continue
            seen_urls.add(canonical)
            snapshot, cleaned = self.snapshots.save(
                origin_type="web",
                title=item.get("title") or canonical,
                url=raw_url,
                canonical_url=canonical,
                publisher=item.get("publisher") or _publisher_from_url(canonical),
                content=content,
                author=item.get("author"),
                doi=item.get("doi"),
            )
            self.last_sources.append(snapshot)
            passages.extend(
                prepare_passages(
                    snapshot,
                    cleaned,
                    max_passages=self.max_passages_per_source,
                    score=1.0,
                )
            )
            if len(self.last_sources) >= top_k:
                break

        if self.tracer is not None:
            self.tracer.record_event(
                name="web_search_completed",
                metadata={
                    "query": query,
                    "reformulated_query": reformulated_query,
                    "backend": "tavily"
                    if self.tavily_api_key
                    else "wikipedia+openalex",
                    "sources": len(self.last_sources),
                    "passages": len(passages),
                },
            )
        return passages
