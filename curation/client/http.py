"""HTTP helpers for the Dataverse client stack.

One retry/backoff policy and one redirect-safe GET for JSON reads and
streams: ``requests`` strips ``Authorization`` on a cross-host redirect but
does not know about the ``X-Dataverse-key`` header, so redirects are resolved
here one hop at a time and the key is dropped as soon as the origin changes.
"""

import random
import time
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests

from curation.client.constants import (
    _MAX_RETRY_AFTER,
    _RETRY_BACKOFF_BASE_SECONDS,
    _RETRY_BACKOFF_CAP_SECONDS,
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
    """Fallback backoff for attempt N (0-based): exponential with ±20% jitter.

    Nominal waits double per retry (3s, then 6s with the current constants),
    capped so a later attempt can never stall indefinitely. With only three
    attempts the cap is a guard for the formula, not a wait a curator sees.
    """
    nominal = _RETRY_BACKOFF_BASE_SECONDS * (2**attempt)
    wait: float = nominal * random.uniform(0.8, 1.2)
    return min(_RETRY_BACKOFF_CAP_SECONDS, wait)


def _sleep_for_retry(seconds: float) -> None:
    """Wait between retry attempts.

    The one place retry pauses sleep: production calls :func:`time.sleep`
    through here, and tests monkeypatch this name (on the client/downloads
    modules that imported it) to record delays without real sleeps.
    """
    time.sleep(seconds)


def _drop_pooled_connections(session: Any) -> None:
    """Close the session's pooled connections so a retry gets a fresh socket.

    A connection reset (WinError 10054) usually means the server or a proxy
    closed an idle keep-alive connection the pool still held. Dropping the
    pools before the next attempt guarantees the retry does not reuse it.
    Best-effort: fake sessions without adapters, and any pool error, are
    silently ignored — the retry itself reports a real failure.
    """
    try:
        adapters = getattr(session, "adapters", None)
        if not adapters:
            return
        values = adapters.values() if hasattr(adapters, "values") else adapters
        seen: set[int] = set()
        for adapter in values:
            # One adapter mounted for both schemes must only be cleared once.
            if id(adapter) in seen:
                continue
            seen.add(id(adapter))
            poolmanager = getattr(adapter, "poolmanager", None)
            clear = getattr(poolmanager, "clear", None) if poolmanager is not None else None
            if callable(clear):
                try:
                    clear()
                except Exception:
                    pass
    except Exception:
        pass


def _retry_wait(exc: requests.HTTPError, attempt: int) -> float | None:
    """Seconds to wait before retrying a retryable HTTP error, else None.

    A usable Retry-After wins (numeric seconds or HTTP-date); otherwise the
    fallback is the jittered exponential backoff. The result is clamped so a bad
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


def _redirect_becomes_get(status: int, method: str) -> bool:
    """Whether a redirect rewrites the request to a bodyless GET.

    Mirrors ``requests.Session.rebuild_method``: 303 always (except HEAD),
    302 for every method except HEAD, and 301 for POST only. 307/308 keep
    the method and body.
    """
    if method == "HEAD":
        return False
    if status == 303:
        return True
    if status == 302:
        return True
    return status == 301 and method == "POST"


def _drop_headers(headers: dict[str, str], names: tuple[str, ...]) -> None:
    """Remove every header whose name matches ``names``, case-insensitively."""
    lowered = {name.lower() for name in names}
    for name in list(headers):
        if name.lower() in lowered:
            del headers[name]


def _request_following_redirects(
    session: requests.Session,
    method: str,
    url: str,
    *,
    params: dict[str, str] | None = None,
    headers: dict[str, str],
    timeout: float,
    data: Any = None,
    json: Any = None,
) -> requests.Response:
    """Send a non-GET request, resolving redirects without leaking auth headers.

    ``requests`` follows redirects for POST/PUT itself, but its
    ``rebuild_auth`` only strips ``Authorization``: ``X-Dataverse-key``
    survives a cross-origin hop. The request is sent one hop at a time with
    ``allow_redirects=False`` so the key is dropped as soon as the origin
    changes, and the method/body rewrite matches requests (303 and 301/302
    POST become a bodyless GET; 307/308 keep both). Entity headers
    (Content-Type/Content-Length/Transfer-Encoding) are dropped on every
    redirect except 307/308, as requests does.
    """
    origin = _origin(url)
    request_headers = dict(headers)
    next_url = url
    next_params = params
    next_method = method.upper()
    next_data = data
    next_json = json
    response: requests.Response | None = None
    for _ in range(_MAX_REDIRECTS + 1):
        send: Callable[..., requests.Response] = getattr(session, next_method.lower())
        kwargs: dict[str, Any] = {
            "params": next_params,
            "headers": request_headers,
            "timeout": timeout,
            "allow_redirects": False,
        }
        if next_data is not None:
            kwargs["data"] = next_data
        if next_json is not None:
            kwargs["json"] = next_json
        response = send(next_url, **kwargs)
        location = (getattr(response, "headers", None) or {}).get("Location")
        if response.status_code not in _REDIRECT_STATUSES or not location:
            return response
        close = getattr(response, "close", None)
        if close is not None:
            close()
        next_url = urljoin(next_url, str(location))
        next_params = None
        if _origin(next_url) != origin:
            _drop_headers(request_headers, tuple(_SENSITIVE_HEADERS))
        if response.status_code != 307 and response.status_code != 308:
            # requests purges the entity headers on every redirect except
            # 307/308 (SessionRedirectMixin.resolve_redirects), even when
            # the method keeps a body (301 on PUT keeps the method and the
            # body, but not these headers).
            _drop_headers(
                request_headers,
                ("Content-Type", "Content-Length", "Transfer-Encoding"),
            )
        if _redirect_becomes_get(response.status_code, next_method):
            next_method = "GET"
            next_data = None
            next_json = None
    if response is not None:
        close = getattr(response, "close", None)
        if close is not None:
            close()
    raise requests.TooManyRedirects(f"Exceeded {_MAX_REDIRECTS} redirects for {url}")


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
