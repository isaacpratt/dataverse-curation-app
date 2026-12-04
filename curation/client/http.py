"""HTTP helpers for the Dataverse client stack.

One retry/backoff policy and one redirect-safe GET for JSON reads and
streams: ``requests`` strips ``Authorization`` on a cross-host redirect but
does not know about the ``X-Dataverse-key`` header, so redirects are resolved
here one hop at a time and the key is dropped as soon as the origin changes.
"""

import random
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests

from curation.client.constants import (
    _MAX_RETRY_AFTER,
    _RETRYABLE_STATUS,
)

_REDIRECT_STATUSES = (301, 302, 303, 307, 308)
_MAX_REDIRECTS = 10
# Header names that must never cross an origin boundary.
_SENSITIVE_HEADERS = frozenset({"x-dataverse-key", "authorization"})


def _error_message(response: Any) -> str:
    """Best-effort Dataverse error message from a JSON error response."""
    try:
        payload = response.json()
    except Exception:
        payload = None
    if isinstance(payload, dict):
        message = payload.get("message")
        if message:
            return str(message).strip()
    try:
        return (response.text or "").strip()[:400]
    except Exception:
        return ""


def _retry_after_seconds(value: str | None) -> float | None:
    """Retry-After header as seconds from now, or None when unusable.

    Accepts both RFC 7231 forms: delta-seconds (``120``) and an HTTP-date
    (``Wed, 21 Oct 2015 07:28:00 GMT``). An HTTP-date already in the past
    yields 0.0 — retry immediately.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


def _backoff_seconds(attempt: int) -> float:
    """Fallback backoff for attempt N (0-based): linear with ±20% jitter."""
    return 1.5 * (attempt + 1) * random.uniform(0.8, 1.2)


def _retry_wait(exc: requests.HTTPError, attempt: int) -> float | None:
    """Seconds to wait before retrying a retryable HTTP error, else None.

    A usable Retry-After wins (numeric seconds or HTTP-date); otherwise the
    fallback is the jittered linear backoff. The result is clamped so a bad
    header cannot stall a curator's request indefinitely.
    """
    resp = getattr(exc, "response", None)
    if resp is None or resp.status_code not in _RETRYABLE_STATUS:
        return None
    headers = getattr(resp, "headers", None) or {}
    delay = _retry_after_seconds(headers.get("Retry-After"))
    if delay is None:
        return _backoff_seconds(attempt)
    return max(0.0, min(_MAX_RETRY_AFTER, delay))


def _origin(url: str) -> tuple[str, str, int | None]:
    """Scheme/host/port triple; a change means the token must not follow."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    try:
        port = parts.port
    except ValueError:
        port = None
    if port is None:
        if scheme == "https":
            port = 443
        elif scheme == "http":
            port = 80
    return scheme, (parts.hostname or "").lower(), port


def _get_following_redirects(
    session: requests.Session,
    url: str,
    *,
    params: dict[str, str] | None,
    headers: dict[str, str],
    timeout: float,
    stream: bool = False,
) -> requests.Response:
    """GET ``url``, resolving redirects without leaking auth headers.

    Redirects are followed one hop at a time with ``allow_redirects=False``
    so the API key is dropped when the destination origin differs from the
    original request's. Same-origin redirects keep the key, which is what
    Dataverse's own path rewrites need.
    """
    origin = _origin(url)
    request_headers = dict(headers)
    next_url = url
    next_params = params
    response: requests.Response | None = None
    for _ in range(_MAX_REDIRECTS + 1):
        response = session.get(
            next_url,
            params=next_params,
            headers=request_headers,
            timeout=timeout,
            stream=stream,
            allow_redirects=False,
        )
        location = (getattr(response, "headers", None) or {}).get("Location")
        if response.status_code not in _REDIRECT_STATUSES or not location:
            return response
        close = getattr(response, "close", None)
        if close is not None:
            close()
        next_url = urljoin(next_url, str(location))
        next_params = None
        if _origin(next_url) != origin:
            for name in list(request_headers):
                if name.lower() in _SENSITIVE_HEADERS:
                    del request_headers[name]
    if response is not None:
        close = getattr(response, "close", None)
        if close is not None:
            close()
    raise requests.TooManyRedirects(f"Exceeded {_MAX_REDIRECTS} redirects for {url}")
