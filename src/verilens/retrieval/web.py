"""Zero-cost web retrieval using Tavily (if configured) or public research APIs."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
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


_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})


class _ProviderRateLimiter:
    """Async per-provider minimum-interval limiter preventing burst 429s."""

    def __init__(self, min_interval_seconds: float = 0.35) -> None:
        self.min_interval = min_interval_seconds
        self._locks: dict[str, asyncio.Lock] = {}
        self._last_ts: dict[str, float] = {}

    async def wait(self, provider: str) -> None:
        if self.min_interval <= 0:
            return
        lock = self._locks.setdefault(provider, asyncio.Lock())
        async with lock:
            now = time.monotonic()
            last = self._last_ts.get(provider, 0.0)
            wait_for = self.min_interval - (now - last)
            if wait_for > 0:
                await asyncio.sleep(wait_for)
            self._last_ts[provider] = time.monotonic()


class _SearchTTLCache:
    """Bounded in-memory cache for genuine HTTP 200 search responses only."""

    def __init__(self, *, ttl_seconds: float = 300.0, max_entries: int = 128) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._store: dict[
            tuple[str, str, int], tuple[float, list[dict[str, str | None]]]
        ] = {}

    def get(
        self, provider: str, query: str, top_k: int
    ) -> list[dict[str, str | None]] | None:
        key = (provider, re.sub(r"\s+", " ", query.strip().lower()), top_k)
        entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, items = entry
        if time.monotonic() >= expires_at:
            self._store.pop(key, None)
            return None
        return [dict(item) for item in items]

    def set(
        self,
        provider: str,
        query: str,
        top_k: int,
        items: list[dict[str, str | None]],
    ) -> None:
        if len(self._store) >= self.max_entries:
            oldest = next(iter(self._store))
            self._store.pop(oldest, None)
        key = (provider, re.sub(r"\s+", " ", query.strip().lower()), top_k)
        self._store[key] = (
            time.monotonic() + self.ttl_seconds,
            [dict(item) for item in items],
        )


def _retry_delay_seconds(exc: Exception, attempt: int, base_delay: float) -> float:
    if isinstance(exc, httpx.HTTPStatusError):
        raw_after = exc.response.headers.get("Retry-After")
        if raw_after:
            try:
                parsed = float(raw_after.strip())
                if 0 < parsed <= 5.0:
                    return parsed
            except ValueError:
                pass
    return min(4.0, base_delay * (2**attempt))


_AUTHORITATIVE_HOST_SUFFIXES = (
    ".gov",
    ".edu",
    "ietf.org",
    "rfc-editor.org",
    "mozilla.org",
    "whatwg.org",
    "w3.org",
    "python.org",
    "sqlite.org",
    "postgresql.org",
    "kernel.org",
    "nist.gov",
    "bipm.org",
    "iso.org",
    "iana.org",
    "claymath.org",
    "who.int",
    "ieee.org",
    "acm.org",
)


def _is_authoritative_extlink(url: str) -> bool:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"}:
        return False
    host = (parts.hostname or "").lower()
    path = parts.path.lower()
    if any(
        bad in host
        for bad in (
            "web.archive.org",
            "archive.org",
            "wikipedia.org",
            "wikimedia.org",
            "youtube.com",
            "twitter.com",
            "x.com",
            "facebook.com",
            "amazon.com",
        )
    ):
        return False
    if path.endswith((".pdf", ".zip", ".gz", ".png", ".jpg", ".svg", ".mp4")):
        return False
    return any(
        host == s.lstrip(".") or host.endswith(s) for s in _AUTHORITATIVE_HOST_SUFFIXES
    )


def _is_substantive_content(
    title: str, content: str, *, min_extra_chars: int = 80
) -> bool:
    """Reject title-only bibliographic metadata leads as substantive evidence."""
    t_norm = re.sub(r"\s+", " ", title.strip().lower())
    c_norm = re.sub(r"\s+", " ", content.strip().lower())
    if not c_norm or c_norm == t_norm:
        return False
    extra = (
        c_norm.replace(t_norm, "", 1).strip() if c_norm.startswith(t_norm) else c_norm
    )
    return len(extra) >= min_extra_chars


async def _fetch_safe_page_text(
    client: httpx.AsyncClient,
    url: str,
    *,
    resolve_dns: bool,
    max_bytes: int = 150_000,
    max_chars: int = 12_000,
) -> str | None:
    """Fetch public HTML/text safely without redirects, credentials, or oversized bodies."""
    try:
        canonical = validate_public_url(url, resolve_dns=resolve_dns)
    except UnsafeURLError:
        return None
    try:
        resp = await client.get(canonical, timeout=8.0)
        if resp.status_code != 200:
            return None
        ctype = resp.headers.get("content-type", "").lower()
        if ctype and not any(t in ctype for t in ("text/html", "text/plain")):
            return None
        raw = resp.content[:max_bytes].decode("utf-8", errors="ignore")
        if "text/html" in ctype or "<html" in raw[:300].lower():
            return extract_readable_text(raw, max_chars=max_chars)
        return sanitize_untrusted_text(raw, max_chars=max_chars)
    except (httpx.HTTPError, ValueError):
        return None


class WebRetriever:
    """Real web retriever implementing the shared Retriever protocol.

    Uses Tavily when TAVILY_API_KEY is supplied, otherwise queries free,
    key-less Wikipedia MediaWiki and OpenAlex APIs ($0 cost) with
    per-provider rate limiting, bounded backoff, and safe TTL caching.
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
        min_request_interval: float = 0.35,
        retry_attempts: int = 2,
        retry_base_delay: float = 0.4,
        cache_ttl_seconds: float = 300.0,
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
        self._rate_limiter = _ProviderRateLimiter(
            0.0 if transport is not None else min_request_interval
        )
        self._retry_attempts = max(1, retry_attempts)
        self._retry_base_delay = retry_base_delay
        self._cache = _SearchTTLCache(ttl_seconds=cache_ttl_seconds)
        self._cooldown_until: dict[str, float] = {}
        self.last_sources: list[SourceSnapshot] = []
        self.last_errors: list[str] = []
        self.cache_hits = 0
        self.cooldown_skips = 0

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

    async def _search_mdn(
        self, client: httpx.AsyncClient, query: str, top_k: int
    ) -> list[dict[str, str | None]]:
        """Free official MDN Web Docs search returning substantive technical prose."""
        resp = await client.get(
            "https://developer.mozilla.org/api/v1/search",
            params={"q": query, "locale": "en-US"},
        )
        resp.raise_for_status()
        docs = resp.json().get("documents", [])
        items: list[dict[str, str | None]] = []
        for doc in docs[: min(top_k, 2)]:
            mdn_url = doc.get("mdn_url")
            title = str(doc.get("title") or "").strip()
            summary = str(doc.get("summary") or "").strip()
            if not mdn_url or not title:
                continue
            # Whole-word multi-token gate so e.g. SVG "kernelMatrix" never matches "Linux kernel".
            q_toks = {
                t
                for t in re.findall(r"[a-z0-9][a-z0-9._-]*", query.lower())
                if len(t) >= 2 and t not in _QUERY_STOPWORDS
            }
            mdn_hay = f"{title} {summary}".lower()
            mdn_total_hits = sum(
                1 for t in q_toks if re.search(rf"\b{re.escape(t)}\b", mdn_hay)
            )
            min_mdn_hits = 2 if len(q_toks) >= 2 else 1
            if q_toks and mdn_total_hits < min_mdn_hits:
                continue
            url = f"https://developer.mozilla.org{mdn_url}"
            page_text = await _fetch_safe_page_text(
                client, url, resolve_dns=self.resolve_dns
            )
            content = (
                page_text
                if (page_text and len(page_text) > len(summary))
                else f"{title}\n\n{summary}"
            )
            if not _is_substantive_content(title, content, min_extra_chars=50):
                continue
            items.append(
                {
                    "title": title,
                    "url": url,
                    "publisher": "developer.mozilla.org",
                    "content": content,
                    "author": None,
                    "doi": None,
                }
            )
        return items

    async def _search_ietf(
        self, client: httpx.AsyncClient, query: str, top_k: int
    ) -> list[dict[str, str | None]]:
        """Free official IETF Datatracker RFC search returning authoritative abstracts."""
        short = shorten_query(query, max_terms=2) or query
        resp = await client.get(
            "https://datatracker.ietf.org/api/v1/doc/document/",
            params={"title__icontains": short, "type": "rfc", "limit": min(top_k, 2)},
        )
        resp.raise_for_status()
        objs = resp.json().get("objects", [])
        items: list[dict[str, str | None]] = []
        for doc in objs[: min(top_k, 2)]:
            name = str(doc.get("name") or "").strip()
            title = str(doc.get("title") or name).strip()
            abstract = str(doc.get("abstract") or "").strip()
            if not name or not abstract:
                continue
            url = f"https://datatracker.ietf.org/doc/html/{name}"
            content = f"{name.upper()}: {title}\n\n{abstract}"
            if not _is_substantive_content(title, content, min_extra_chars=60):
                continue
            items.append(
                {
                    "title": f"{name.upper()} — {title}",
                    "url": url,
                    "publisher": "datatracker.ietf.org",
                    "content": content,
                    "author": None,
                    "doi": None,
                }
            )
        return items

    async def _search_wikipedia_extlinks(
        self, client: httpx.AsyncClient, query: str, top_k: int
    ) -> list[dict[str, str | None]]:
        """Follow up to 2 credible primary external references cited on Wikipedia."""
        search_resp = await client.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": 2,
                "format": "json",
            },
        )
        search_resp.raise_for_status()
        hits = [
            h
            for h in search_resp.json().get("query", {}).get("search", [])
            if "(disambiguation)" not in str(h.get("title") or "").lower()
        ]
        if not hits:
            return []
        title = str(hits[0].get("title") or "").strip()
        if not title:
            return []
        ext_resp = await client.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "prop": "extlinks",
                "ellimit": "30",
                "titles": title,
                "format": "json",
            },
        )
        ext_resp.raise_for_status()
        pages = ext_resp.json().get("query", {}).get("pages", {})
        raw_links = [
            str(entry.get("*") or "")
            for p in pages.values()
            if isinstance(p, dict)
            for entry in p.get("extlinks", [])
        ]
        chosen_links: list[str] = []
        seen_hosts: set[str] = set()
        for link in raw_links:
            if not _is_authoritative_extlink(link):
                continue
            host = (urlsplit(link).hostname or "").lower()
            if host in seen_hosts:
                continue
            seen_hosts.add(host)
            chosen_links.append(link)
            if len(chosen_links) >= min(top_k, 2):
                break

        items: list[dict[str, str | None]] = []
        for link in chosen_links:
            page_text = await _fetch_safe_page_text(
                client, link, resolve_dns=self.resolve_dns
            )
            if not page_text or not _is_substantive_content(
                title, page_text, min_extra_chars=120
            ):
                continue
            pub = _publisher_from_url(link)
            items.append(
                {
                    "title": f"{title} (primary reference: {pub})",
                    "url": link,
                    "publisher": pub,
                    "content": page_text,
                    "author": None,
                    "doi": None,
                }
            )
        return items

    async def _search_crossref(
        self, client: httpx.AsyncClient, query: str, top_k: int
    ) -> list[dict[str, str | None]]:
        """Free, keyless scholarly fallback invoked only when OpenAlex is unavailable."""
        resp = await client.get(
            "https://api.crossref.org/works",
            params={"query": query, "rows": min(top_k, 4)},
        )
        resp.raise_for_status()
        items_raw = resp.json().get("message", {}).get("items", [])
        items: list[dict[str, str | None]] = []
        for work in items_raw[:top_k]:
            titles = work.get("title") or []
            title = str(titles[0]).strip() if titles else ""
            raw_abstract = str(work.get("abstract") or "").strip()
            abstract = re.sub(r"<[^>]+>", " ", raw_abstract)
            abstract = re.sub(r"\s+", " ", abstract).strip()
            doi = str(work.get("DOI") or "").strip() or None
            url = str(work.get("URL") or (f"https://doi.org/{doi}" if doi else ""))
            if not url or not title:
                continue
            content = f"{title}\n\n{abstract}" if abstract else title
            publisher = str(work.get("publisher") or _publisher_from_url(url))
            items.append(
                {
                    "title": title,
                    "url": url,
                    "publisher": publisher,
                    "content": content,
                    "author": None,
                    "doi": doi,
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
                    2
                    if any(
                        s in (item.get("publisher") or "")
                        for s in (
                            "mozilla.org",
                            "ietf.org",
                            "nist.gov",
                            "bipm.org",
                            "python.org",
                            "sqlite.org",
                            "postgresql.org",
                            "whatwg.org",
                            ".gov",
                            ".edu",
                        )
                    )
                    else (1 if item.get("publisher") == "en.wikipedia.org" else 0),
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
            providers = (
                (("tavily", self._search_tavily, top_k),)
                if self.tavily_api_key
                else (
                    ("wikipedia", self._search_wikipedia, max(1, (top_k + 1) // 2)),
                    ("wikipedia_extlinks", self._search_wikipedia_extlinks, 2),
                    ("mdn", self._search_mdn, 2),
                    ("ietf", self._search_ietf, 2),
                    ("openalex", self._search_openalex, max(1, (top_k + 1) // 2)),
                )
            )
            openalex_failed = False
            for source_name, fetcher, sub_k in providers:
                if time.monotonic() < self._cooldown_until.get(source_name, 0.0):
                    self.cooldown_skips += 1
                    if source_name == "openalex":
                        openalex_failed = True
                    continue
                cached = self._cache.get(source_name, q, sub_k)
                if cached is not None:
                    self.cache_hits += 1
                    found.extend(cached)
                    continue
                last_exc: Exception | None = None
                for attempt in range(self._retry_attempts):
                    try:
                        await self._rate_limiter.wait(source_name)
                        res = await fetcher(client, q, sub_k)
                        self._cache.set(source_name, q, sub_k, res)
                        found.extend(res)
                        last_exc = None
                        break
                    except httpx.HTTPStatusError as exc:
                        last_exc = exc
                        status = exc.response.status_code
                        if status == 429:
                            raw_after = exc.response.headers.get("Retry-After", "")
                            try:
                                cooldown = min(60.0, max(5.0, float(raw_after.strip())))
                            except ValueError:
                                cooldown = 15.0
                            self._cooldown_until[source_name] = (
                                time.monotonic() + cooldown
                            )
                            break
                        if (
                            status in _RETRYABLE_STATUS_CODES
                            and attempt + 1 < self._retry_attempts
                        ):
                            delay = _retry_delay_seconds(
                                exc, attempt, self._retry_base_delay
                            )
                            await asyncio.sleep(delay)
                            continue
                        break
                    except (httpx.TimeoutException, httpx.ConnectError) as exc:
                        last_exc = exc
                        if attempt + 1 < self._retry_attempts:
                            await asyncio.sleep(
                                _retry_delay_seconds(
                                    exc, attempt, self._retry_base_delay
                                )
                            )
                            continue
                        break
                    except (httpx.HTTPError, ValueError) as exc:
                        last_exc = exc
                        break
                if last_exc is not None:
                    if source_name == "openalex":
                        openalex_failed = True
                    code = (
                        f"http_{last_exc.response.status_code}"
                        if isinstance(last_exc, httpx.HTTPStatusError)
                        else type(last_exc).__name__
                    )
                    err_label = f"{source_name}:{code}"
                    query_errors.append(err_label)
                    self.last_errors.append(err_label)
                    logger.warning(
                        "public_web_source_failed source=%s error=%s",
                        source_name,
                        code,
                    )
            if (
                not self.tavily_api_key
                and openalex_failed
                and time.monotonic() >= self._cooldown_until.get("crossref", 0.0)
            ):
                cr_k = max(1, (top_k + 1) // 2)
                cr_cached = self._cache.get("crossref", q, cr_k)
                if cr_cached is not None:
                    self.cache_hits += 1
                    found.extend(cr_cached)
                else:
                    try:
                        await self._rate_limiter.wait("crossref")
                        cr_items = await self._search_crossref(client, q, cr_k)
                        self._cache.set("crossref", q, cr_k, cr_items)
                        found.extend(cr_items)
                    except (httpx.HTTPError, ValueError):
                        self._cooldown_until["crossref"] = time.monotonic() + 15.0
            return found

        query_errors: list[str] = []
        self.last_errors = []
        reformulated_query: str | None = None
        seen_search_queries: set[str] = set()
        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            follow_redirects=False,
            trust_env=False,
            headers=headers,
            transport=self._transport,
        ) as client:
            seen_search_queries.add(re.sub(r"\s+", " ", query.strip().lower()))
            raw_items = await _run_search(client, query)
            q_tokens = _extract_tokens(query)
            filtered_items = _filter_items(raw_items, q_tokens)

            # Bounded 2-step query reformulation with deduplication when 0 hits match.
            if not filtered_items:
                for term_cap in (4, 2):
                    candidate = shorten_query(query, max_terms=term_cap)
                    norm_cand = re.sub(r"\s+", " ", candidate.strip().lower())
                    if not norm_cand or norm_cand in seen_search_queries:
                        continue
                    seen_search_queries.add(norm_cand)
                    reformulated_query = candidate
                    retry_items = await _run_search(client, candidate)
                    filtered_items = _filter_items(
                        retry_items, _extract_tokens(candidate)
                    )
                    if filtered_items:
                        break
                if reformulated_query is not None and self.tracer is not None:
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
        seen_origins: set[str] = set()
        # Two-pass selection: pick AT MOST 1 source per registered origin first so one site
        # (e.g. developer.mozilla.org) cannot crowd out independent origins!
        ordered_items = []
        deferred_items = []
        for item in filtered_items:
            raw_url = item.get("url") or ""
            pub_key = _publisher_from_url(raw_url)
            parts = pub_key.split(".")
            origin_key = ".".join(parts[-2:]) if len(parts) >= 2 else pub_key
            if origin_key in seen_origins:
                deferred_items.append(item)
            else:
                seen_origins.add(origin_key)
                ordered_items.append(item)
        ordered_items.extend(deferred_items)

        for item in ordered_items:
            raw_url = item.get("url") or ""
            try:
                canonical = validate_public_url(raw_url, resolve_dns=self.resolve_dns)
            except UnsafeURLError:
                logger.warning("rejected_unsafe_url")
                continue
            if canonical in seen_urls:
                continue
            content = item.get("content") or ""
            title_val = item.get("title") or canonical
            if not content.strip() or not _is_substantive_content(
                title_val, content, min_extra_chars=20
            ):
                continue
            seen_urls.add(canonical)
            snapshot, cleaned = self.snapshots.save(
                origin_type="web",
                title=title_val,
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
                    query=query,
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
                    "errors": list(query_errors),
                },
            )
        return passages
