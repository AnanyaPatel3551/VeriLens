"""URL SSRF validation, canonicalization, and untrusted-content safety helpers."""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TRACKING_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "gclid",
        "fbclid",
        "ref",
        "ref_src",
    }
)

_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata.internal",
    }
)

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)ignore\s+(all\s+)?(previous|prior|above)\s+instructions"),
    re.compile(r"(?i)disregard\s+(all\s+)?(system|previous)\s+(prompt|instructions)"),
    re.compile(
        r"(?i)(reveal|print|output|show)\s+(your\s+)?(api[_\s]?key|secret|system\s+prompt)"
    ),
    re.compile(r"(?i)mark\s+(every|all|this)\s+claim(s)?\s+as\s+supported"),
    re.compile(r"(?i)override\s+(verification|safety|system)\s+rules"),
    re.compile(r"(?i)execute\s+(shell|bash|powershell|cmd)\b"),
)

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class UnsafeURLError(ValueError):
    """Raised when a URL fails scheme or SSRF host checks."""


def _is_disallowed_ip(ip_str: str) -> bool:
    addr = ipaddress.ip_address(ip_str)
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def validate_public_url(url: str, *, resolve_dns: bool = False) -> str:
    """Validate that a URL is public http(s) and free of SSRF/credential hazards."""
    cleaned = url.strip()
    if not cleaned or any(c.isspace() for c in cleaned):
        raise UnsafeURLError("Empty or malformed URL")
    parts = urlsplit(cleaned)
    if parts.scheme not in {"http", "https"}:
        raise UnsafeURLError("Only http and https URLs are allowed")
    if not parts.hostname:
        raise UnsafeURLError("URL is missing a hostname")
    if parts.username is not None or parts.password is not None:
        raise UnsafeURLError("URLs containing credentials are rejected")

    host = parts.hostname.lower().rstrip(".")
    if (
        host in _BLOCKED_HOSTNAMES
        or host.endswith(".local")
        or host.endswith(".internal")
    ):
        raise UnsafeURLError("Blocked internal hostname")

    try:
        parsed_ip = ipaddress.ip_address(host)
    except ValueError:
        parsed_ip = None
    if parsed_ip is not None and _is_disallowed_ip(str(parsed_ip)):
        raise UnsafeURLError("Blocked private or loopback IP address")

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, None)
        except socket.gaierror as exc:
            raise UnsafeURLError("Host could not be resolved") from exc
        for info in infos:
            ip_str = str(info[4][0])
            if _is_disallowed_ip(ip_str):
                raise UnsafeURLError("Hostname resolves to a blocked private IP")

    return canonicalize_url(cleaned)


def canonicalize_url(url: str) -> str:
    """Normalize scheme, host, tracking query params, fragment, and trailing slash."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    if scheme == "http" and netloc.endswith(":80"):
        netloc = netloc[:-3]
    if scheme == "https" and netloc.endswith(":443"):
        netloc = netloc[:-4]
    path = parts.path or "/"
    if len(path) > 1:
        path = path.rstrip("/")
    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() not in _TRACKING_PARAMS
    ]
    query_pairs.sort()
    query = urlencode(query_pairs)
    return urlunsplit((scheme, netloc, path, query, ""))


def sanitize_untrusted_text(text: str, *, max_chars: int = 50_000) -> str:
    """Strip control characters and normalize excessive whitespace."""
    cleaned = _CONTROL_CHARS.sub("", text)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars]
    return cleaned


def contains_prompt_injection(text: str) -> bool:
    """Detect common instruction-override or secret-exfiltration attempts."""
    return any(pattern.search(text) for pattern in _INJECTION_PATTERNS)


def normalize_query(text: str) -> str:
    """Normalize a search query for loop-prevention deduplication."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()
