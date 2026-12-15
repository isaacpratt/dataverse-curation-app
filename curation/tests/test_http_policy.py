"""Transport policy: redirect-safe auth, retry statuses, Retry-After forms (dv-v6mo).

One fake session queue drives both the JSON and the streaming paths, so the
tests pin behaviour rather than implementation: the API key never crosses an
origin boundary, 5xx/429 are retried, and the shared policy is the same for
JSON, CSV text and streams.
"""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from typing import Any, Literal, cast

import pytest
import requests

from curation.client import DataverseClient
from curation.client.constants import _RETRYABLE_STATUS
from curation.client.http import (
    _backoff_seconds,
    _request_following_redirects,
    _retry_after_seconds,
)


class _Response:
    def __init__(
        self,
        status: int = 200,
        payload: dict[str, Any] | None = None,
        *,
        headers: dict[str, str] | None = None,
        body: bytes = b"",
        url: str = "https://demo.test/api/x",
    ) -> None:
        self.status_code = status
        self._payload = payload if payload is not None else {"status": "OK", "data": {}}
        self.headers = headers or {}
        self.content = body
        self.url = url

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300

    @property
    def text(self) -> str:
        return json.dumps(self._payload) if self._payload is not None else ""

    def json(self) -> dict[str, Any]:
        return self._payload

    def raise_for_status(self) -> None:
        if not self.ok:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *exc: Any) -> Literal[False]:
        return False

    def close(self) -> None:
        return None

    def iter_content(self, chunk_size: int) -> Iterator[bytes]:
        if self.content:
            yield self.content


class _QueuedSession:
    """Returns one response per request and records what was actually sent."""

    def __init__(self, responses: list[_Response]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def _record(self, method: str, url: str, kwargs: dict[str, Any]) -> _Response:
        # Copy the headers: the redirect resolver mutates its own dict when
        # the origin changes, and the recorded call must keep what was sent.
        call = {"method": method, "url": url, **kwargs}
        call["headers"] = dict(kwargs.get("headers") or {})
        self.calls.append(call)
        return self._responses.pop(0)

    def get(self, url: str, **kwargs: Any) -> _Response:
        return self._record("GET", url, kwargs)

    def post(self, url: str, **kwargs: Any) -> _Response:
        return self._record("POST", url, kwargs)

    def put(self, url: str, **kwargs: Any) -> _Response:
        return self._record("PUT", url, kwargs)

    def delete(self, url: str, **kwargs: Any) -> _Response:
        return self._record("DELETE", url, kwargs)


class _RaisingSession:
    """Every GET raises the given exception (a persistent transport failure)."""

    def __init__(self, exc: Exception) -> None:
        self._exc = exc
        self.calls = 0

    def get(self, url: str, **kwargs: Any) -> _Response:
        self.calls += 1
        raise self._exc


class _FakePoolManager:
    """Records pool drops so a retry can prove it got a fresh connection."""

    def __init__(self, events: list[Any] | None = None) -> None:
        self.clears = 0
        self._events = events

    def clear(self) -> None:
        self.clears += 1
        if self._events is not None:
            self._events.append(("drop",))


class _FakeAdapter:
    def __init__(self, events: list[Any] | None = None) -> None:
        self.poolmanager = _FakePoolManager(events)


class _FlakySession:
    """Raises ``exc`` for the first ``failures`` GETs, then returns a response."""

    def __init__(
        self,
        exc: Exception,
        failures: int,
        response: _Response | None = None,
        events: list[Any] | None = None,
    ) -> None:
        self._exc = exc
        self._failures = failures
        self._response = response or _Response(200, {"status": "OK", "data": {}})
        self.calls = 0
        self._adapter = _FakeAdapter(events)
        self.adapters = {"https://": self._adapter, "http://": self._adapter}

    @property
    def pool_clears(self) -> int:
        return self._adapter.poolmanager.clears

    def get(self, url: str, **kwargs: Any) -> _Response:
        self.calls += 1
        if self.calls <= self._failures:
            raise self._exc
        return self._response


def _client(session: _QueuedSession, token: str = "secret-token") -> DataverseClient:
    client = DataverseClient.__new__(DataverseClient)
    client._session = session  # type: ignore[assignment]
    client._api_token = token
    client._timeout = 5
    client._base_url = "https://demo.test"
    client._last_download_error = ""
    return client


# -- redirects ---------------------------------------------------------------


def test_cross_host_redirect_drops_the_api_key_for_json() -> None:
    session = _QueuedSession(
        [
            _Response(302, headers={"Location": "https://elsewhere.test/collect"}),
            _Response(200, {"status": "OK", "data": {"latestVersion": {}}}),
        ]
    )
    client = _client(session)

    body = client._get_json("/api/datasets/:persistentId", params={"persistentId": "doi:1"})

    assert body["status"] == "OK"
    assert len(session.calls) == 2
    assert session.calls[0]["headers"]["X-Dataverse-key"] == "secret-token"
    assert "X-Dataverse-key" not in session.calls[1]["headers"]
    assert session.calls[1]["url"] == "https://elsewhere.test/collect"
    assert session.calls[0]["allow_redirects"] is False
    assert session.calls[1]["allow_redirects"] is False


def test_same_host_redirect_keeps_the_api_key() -> None:
    session = _QueuedSession(
        [
            _Response(302, headers={"Location": "/api/datasets/moved"}),
            _Response(200, {"status": "OK", "data": {}}),
        ]
    )
    client = _client(session)

    client._get_json("/api/datasets/:persistentId")

    assert session.calls[1]["headers"]["X-Dataverse-key"] == "secret-token"
    assert session.calls[1]["url"] == "https://demo.test/api/datasets/moved"


def test_cross_host_redirect_drops_the_api_key_for_streams(tmp_path: Path) -> None:
    session = _QueuedSession(
        [
            _Response(302, headers={"Location": "https://elsewhere.test/object"}),
            _Response(200, body=b"zip-bytes"),
        ]
    )
    client = _client(session)
    dest = tmp_path / "bundle.zip.part"

    received = client._stream_url(
        "https://demo.test/api/access/dataset/:persistentId",
        {},
        {"X-Dataverse-key": "secret-token"},
        dest,
        None,
        "test-zip",
    )

    assert received == len(b"zip-bytes")
    assert dest.read_bytes() == b"zip-bytes"
    assert "X-Dataverse-key" not in session.calls[1]["headers"]
    assert session.calls[1]["allow_redirects"] is False


def test_cross_host_redirect_drops_the_api_key_for_post() -> None:
    session = _QueuedSession(
        [
            _Response(307, headers={"Location": "https://elsewhere.test/ingest"}),
            _Response(200, {"status": "OK"}),
        ]
    )

    response = _request_following_redirects(
        cast(requests.Session, session),
        "POST",
        "https://demo.test/api/access/dataset/:persistentId",
        params={"persistentId": "doi:1"},
        headers={
            "X-Dataverse-key": "secret-token",
            "Content-Type": "application/json",
        },
        json={"guestbookResponse": {}},
        timeout=5,
    )

    assert response.status_code == 200
    assert session.calls[0]["headers"]["X-Dataverse-key"] == "secret-token"
    assert session.calls[0]["json"] == {"guestbookResponse": {}}
    assert "X-Dataverse-key" not in session.calls[1]["headers"]
    # A 307 keeps the method and body; only the auth header must not follow.
    assert session.calls[1]["method"] == "POST"
    assert session.calls[1]["json"] == {"guestbookResponse": {}}
    assert session.calls[1]["params"] is None
    assert session.calls[1]["allow_redirects"] is False


def test_same_host_redirect_keeps_the_api_key_for_put() -> None:
    session = _QueuedSession(
        [
            _Response(307, headers={"Location": "/api/datasets/moved/curationStatus"}),
            _Response(200, {"status": "OK"}),
        ]
    )

    _request_following_redirects(
        cast(requests.Session, session),
        "PUT",
        "https://demo.test/api/datasets/42/curationStatus",
        params={"label": "Approved"},
        headers={"X-Dataverse-key": "secret-token"},
        timeout=5,
    )

    assert session.calls[1]["method"] == "PUT"
    assert session.calls[1]["headers"]["X-Dataverse-key"] == "secret-token"
    assert session.calls[1]["url"] == "https://demo.test/api/datasets/moved/curationStatus"


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_301_non_post_redirect_drops_entity_headers_but_keeps_method_and_body(
    method: str,
) -> None:
    session = _QueuedSession(
        [
            _Response(301, headers={"Location": "/api/moved"}),
            _Response(200, {"status": "OK"}),
        ]
    )

    _request_following_redirects(
        cast(requests.Session, session),
        method,
        "https://demo.test/api/datasets/42/curationStatus",
        headers={
            "X-Dataverse-key": "secret-token",
            "Content-Type": "application/json",
            "Content-Length": "11",
            "Transfer-Encoding": "chunked",
        },
        data=b'{"x": 1}',
        timeout=5,
    )

    call = session.calls[1]
    # 301 only rewrites POST: the method and the body stay.
    assert call["method"] == method
    assert call["data"] == b'{"x": 1}'
    for name in ("Content-Type", "Content-Length", "Transfer-Encoding"):
        assert name not in call["headers"]
    # Same origin: the API key still follows.
    assert call["headers"]["X-Dataverse-key"] == "secret-token"


def test_301_cross_origin_drops_entity_headers_and_the_key() -> None:
    session = _QueuedSession(
        [
            _Response(301, headers={"Location": "https://elsewhere.test/collect"}),
            _Response(200, {"status": "OK"}),
        ]
    )

    _request_following_redirects(
        cast(requests.Session, session),
        "PUT",
        "https://demo.test/api/datasets/42/curationStatus",
        headers={
            "X-Dataverse-key": "secret-token",
            "Content-Type": "application/json",
            "Content-Length": "11",
            "Transfer-Encoding": "chunked",
        },
        data=b'{"x": 1}',
        timeout=5,
    )

    call = session.calls[1]
    assert call["method"] == "PUT"
    assert call["data"] == b'{"x": 1}'
    for name in ("Content-Type", "Content-Length", "Transfer-Encoding", "X-Dataverse-key"):
        assert name not in call["headers"]


@pytest.mark.parametrize("status", [301, 302, 303])
def test_entity_headers_dropped_on_post_rewrite_to_get(status: int) -> None:
    session = _QueuedSession(
        [
            _Response(status, headers={"Location": "/api/result"}),
            _Response(200, {"status": "OK"}),
        ]
    )

    _request_following_redirects(
        cast(requests.Session, session),
        "POST",
        "https://demo.test/api/ingest",
        headers={
            "X-Dataverse-key": "secret-token",
            "Content-Type": "application/json",
            "Content-Length": "11",
            "Transfer-Encoding": "chunked",
        },
        data=b'{"x": 1}',
        timeout=5,
    )

    call = session.calls[1]
    assert call["method"] == "GET"
    assert "data" not in call
    for name in ("Content-Type", "Content-Length", "Transfer-Encoding"):
        assert name not in call["headers"]


@pytest.mark.parametrize("status", [307, 308])
def test_307_308_keep_method_body_and_entity_headers(status: int) -> None:
    session = _QueuedSession(
        [
            _Response(status, headers={"Location": "/api/moved"}),
            _Response(200, {"status": "OK"}),
        ]
    )

    _request_following_redirects(
        cast(requests.Session, session),
        "PUT",
        "https://demo.test/api/datasets/42/curationStatus",
        headers={
            "X-Dataverse-key": "secret-token",
            "Content-Type": "application/json",
            "Content-Length": "11",
            "Transfer-Encoding": "chunked",
        },
        data=b'{"x": 1}',
        timeout=5,
    )

    call = session.calls[1]
    assert call["method"] == "PUT"
    assert call["data"] == b'{"x": 1}'
    assert call["headers"]["Content-Type"] == "application/json"
    assert call["headers"]["Content-Length"] == "11"
    assert call["headers"]["Transfer-Encoding"] == "chunked"
    assert call["headers"]["X-Dataverse-key"] == "secret-token"


def test_303_redirect_rewrites_post_to_a_bodyless_get() -> None:
    session = _QueuedSession(
        [
            _Response(303, headers={"Location": "/api/result"}),
            _Response(200, {"status": "OK"}),
        ]
    )

    _request_following_redirects(
        cast(requests.Session, session),
        "POST",
        "https://demo.test/api/ingest",
        headers={
            "X-Dataverse-key": "secret-token",
            "Content-Type": "application/json",
        },
        json={"guestbookResponse": {}},
        timeout=5,
    )

    assert session.calls[1]["method"] == "GET"
    assert "json" not in session.calls[1]
    assert "Content-Type" not in session.calls[1]["headers"]
    # Same origin: the key still follows the rewritten GET.
    assert session.calls[1]["headers"]["X-Dataverse-key"] == "secret-token"


def test_curation_label_put_is_redirect_safe() -> None:
    session = _QueuedSession(
        [
            _Response(307, headers={"Location": "https://elsewhere.test/curationStatus"}),
            _Response(200, {"status": "OK"}),
        ]
    )
    client = _client(session)

    assert client.set_curation_label("42", "Approved") is True

    assert session.calls[0]["method"] == "PUT"
    assert session.calls[0]["allow_redirects"] is False
    assert "X-Dataverse-key" not in session.calls[1]["headers"]


# -- retry statuses ----------------------------------------------------------


def test_retryable_status_set_covers_gateway_and_throttle() -> None:
    assert set(_RETRYABLE_STATUS) >= {429, 500, 502, 503, 504}
    assert 400 not in _RETRYABLE_STATUS


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_transient_status_is_retried(status: int, monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("curation.client.client.time.sleep", sleeps.append)
    session = _QueuedSession(
        [
            _Response(status, {"status": "ERROR", "message": "temporary"}),
            _Response(200, {"status": "OK", "data": {}}),
        ]
    )
    client = _client(session)

    assert client._get_json("/api/info/version")["status"] == "OK"
    assert len(session.calls) == 2
    assert len(sleeps) == 1
    assert sleeps[0] > 0


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_client_errors_are_not_retried(status: int, monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("curation.client.client.time.sleep", sleeps.append)
    session = _QueuedSession([_Response(status, {"status": "ERROR", "message": "no"})])
    client = _client(session)

    with pytest.raises(requests.HTTPError):
        client._get_json("/api/info/version")

    assert len(session.calls) == 1
    assert sleeps == []


# -- Retry-After -------------------------------------------------------------


def test_retry_after_parses_numeric_seconds() -> None:
    assert _retry_after_seconds("7") == 7.0
    assert _retry_after_seconds("0") == 0.0
    assert _retry_after_seconds("") is None
    assert _retry_after_seconds(None) is None


def test_retry_after_parses_http_date() -> None:
    when = format_datetime(datetime.now(UTC) + timedelta(seconds=5), usegmt=True)
    seconds = _retry_after_seconds(when)
    assert seconds is not None
    assert 3.0 <= seconds <= 6.0


def test_retry_after_http_date_in_the_past_retries_immediately() -> None:
    when = format_datetime(datetime.now(UTC) - timedelta(minutes=5), usegmt=True)
    assert _retry_after_seconds(when) == 0.0


def test_http_date_retry_after_is_honoured_on_a_500(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("curation.client.client.time.sleep", sleeps.append)
    when = format_datetime(datetime.now(UTC) + timedelta(seconds=4), usegmt=True)
    session = _QueuedSession(
        [
            _Response(500, {"status": "ERROR", "message": "boom"}, headers={"Retry-After": when}),
            _Response(200, {"status": "OK", "data": {}}),
        ]
    )
    client = _client(session)

    client._get_json("/api/info/version")

    assert len(sleeps) == 1
    assert 2.0 <= sleeps[0] <= 5.0


@pytest.mark.parametrize(
    "exc",
    [
        requests.Timeout("read timed out"),
        requests.exceptions.ChunkedEncodingError("broken chunk"),
        ConnectionResetError("connection reset by peer"),
        requests.ConnectionError("connection refused"),
    ],
    ids=["timeout", "chunked", "reset", "connection"],
)
def test_network_error_on_exhausted_retries_propagates(
    exc: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("curation.client.client.time.sleep", sleeps.append)
    session = _RaisingSession(exc)
    client = _client(cast(Any, session))

    with pytest.raises(type(exc)) as caught:
        client._get_json("/api/info/version")

    # The original exception propagates, not a canned replacement.
    assert caught.value is exc
    assert session.calls == 3
    assert len(sleeps) == 2


# -- transport retry spacing (dv-ct1u) ---------------------------------------
#
# The user saw bursts of "(attempt 3/3)" connection-aborted lines during a
# dashboard load: a reset pooled connection burned every attempt with only
# the old short linear pause. Retries now wait exponentially (3s, then 6s
# nominal), drop the pooled connections first so the retry gets a fresh
# socket, and sleep only through the monkeypatchable ``_sleep_for_retry``.
# Jitter is pinned at 1.0 in these tests so the recorded waits are exact.


def _reset_exc() -> requests.ConnectionError:
    return requests.ConnectionError(
        "('Connection aborted.', ConnectionResetError(10054, "
        "'An existing connection was forcibly closed by the remote host', None, 10054, None))"
    )


def test_network_retry_waits_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("curation.client.client.time.sleep", sleeps.append)
    monkeypatch.setattr("curation.client.http.random.uniform", lambda low, high: 1.0)
    session = _FlakySession(_reset_exc(), failures=2)
    client = _client(cast(Any, session))

    assert client._get_json("/api/datasets/:persistentId/curationStatus")["status"] == "OK"
    assert session.calls == 3
    assert sleeps == [3.0, 6.0]
    assert sleeps[1] > sleeps[0] > 0


def test_always_failing_transport_exhausts_attempts_with_spacing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("curation.client.client.time.sleep", sleeps.append)
    monkeypatch.setattr("curation.client.http.random.uniform", lambda low, high: 1.0)
    exc = _reset_exc()
    session = _RaisingSession(exc)
    client = _client(cast(Any, session))

    with pytest.raises(requests.ConnectionError) as caught:
        client._get_json("/api/datasets/:persistentId/curationStatus")

    assert caught.value is exc
    assert session.calls == 3
    assert sleeps == [3.0, 6.0]


@pytest.mark.parametrize("status", [401, 403])
def test_auth_status_is_single_shot_and_never_sleeps(
    status: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("curation.client.client.time.sleep", sleeps.append)
    session = _QueuedSession([_Response(status, {"status": "ERROR", "message": "no"})])
    client = _client(session)

    with pytest.raises(requests.HTTPError):
        client._get_json("/api/users/:me")

    assert len(session.calls) == 1
    assert sleeps == []


def test_retryable_5xx_keeps_its_existing_retry_with_spacing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Unchanged status policy (dv-v6mo): 5xx/429 retry, honouring
    # Retry-After or the same exponential fallback used for transport.
    sleeps: list[float] = []
    monkeypatch.setattr("curation.client.client.time.sleep", sleeps.append)
    monkeypatch.setattr("curation.client.http.random.uniform", lambda low, high: 1.0)
    session = _QueuedSession(
        [
            _Response(500, {"status": "ERROR", "message": "temporary"}),
            _Response(200, {"status": "OK", "data": {}}),
        ]
    )
    client = _client(session)

    assert client._get_json("/api/info/version")["status"] == "OK"
    assert len(session.calls) == 2
    assert sleeps == [3.0]


def test_network_retry_drops_pooled_connections_before_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[Any] = []
    monkeypatch.setattr("curation.client.client.time.sleep", lambda s: events.append(("sleep", s)))
    monkeypatch.setattr("curation.client.http.random.uniform", lambda low, high: 1.0)
    session = _FlakySession(_reset_exc(), failures=2, events=events)
    client = _client(cast(Any, session))

    assert client._get_json("/api/datasets/:persistentId/curationStatus")["status"] == "OK"
    assert session.pool_clears == 2
    assert events == [("drop",), ("sleep", 3.0), ("drop",), ("sleep", 6.0)]


def test_retry_sleeper_is_injectable_without_touching_time_sleep(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("curation.client.client._sleep_for_retry", sleeps.append)
    monkeypatch.setattr(
        "curation.client.client.time.sleep",
        lambda _s: (_ for _ in ()).throw(AssertionError("real sleeper used")),
    )
    monkeypatch.setattr("curation.client.http.random.uniform", lambda low, high: 1.0)
    session = _FlakySession(_reset_exc(), failures=1)
    client = _client(cast(Any, session))

    assert client._get_json("/api/info/version")["status"] == "OK"
    assert sleeps == [3.0]


def test_streaming_network_retry_waits_and_drops_pool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[Any] = []
    monkeypatch.setattr(
        "curation.client.downloads.time.sleep", lambda s: events.append(("sleep", s))
    )
    monkeypatch.setattr("curation.client.http.random.uniform", lambda low, high: 1.0)
    session = _FlakySession(
        _reset_exc(), failures=1, response=_Response(200, body=b"payload"), events=events
    )
    client = _client(cast(Any, session))
    dest = tmp_path / "bundle.zip.part"

    received = client._stream_download(
        "/api/access/dataset/:persistentId", {}, {}, dest, None, "zip"
    )

    assert received == len(b"payload")
    assert session.calls == 2
    assert session.pool_clears == 1
    assert events == [("drop",), ("sleep", 3.0)]


def test_streaming_retry_sleeper_is_injectable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("curation.client.downloads._sleep_for_retry", sleeps.append)
    monkeypatch.setattr("curation.client.http.random.uniform", lambda low, high: 1.0)
    session = _FlakySession(_reset_exc(), failures=1, response=_Response(200, body=b"payload"))
    client = _client(cast(Any, session))
    dest = tmp_path / "bundle.zip.part"

    assert client._stream_download("/api/access/dataset/:persistentId", {}, {}, dest, None, "zip")
    assert sleeps == [3.0]


def test_retry_after_is_clamped_to_a_sane_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("curation.client.client.time.sleep", sleeps.append)
    session = _QueuedSession(
        [
            _Response(503, {"status": "ERROR"}, headers={"Retry-After": "3600"}),
            _Response(200, {"status": "OK", "data": {}}),
        ]
    )
    client = _client(session)

    client._get_json("/api/info/version")

    assert sleeps == [30.0]


def test_fallback_backoff_has_jitter(monkeypatch: pytest.MonkeyPatch) -> None:
    draws = iter([0.8, 1.2])
    monkeypatch.setattr(
        "curation.client.http.random.uniform",
        lambda low, high: next(draws),
    )
    assert _backoff_seconds(0) == pytest.approx(2.4)
    assert _backoff_seconds(0) == pytest.approx(3.6)
    # Exponential and capped: with jitter pinned at 1.0 the nominal waits
    # double per attempt and never exceed the cap.
    monkeypatch.setattr("curation.client.http.random.uniform", lambda low, high: 1.0)
    assert _backoff_seconds(1) == pytest.approx(6.0)
    assert _backoff_seconds(10) == pytest.approx(12.0)


# -- one shared path ---------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "accept"),
    [("_get_json", "application/json"), ("_get_text", "text/csv, */*")],
)
def test_json_and_text_share_one_retry_path(
    method: str, accept: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("curation.client.client.time.sleep", sleeps.append)
    session = _QueuedSession(
        [
            _Response(503, {"status": "ERROR"}),
            _Response(200, {"status": "OK", "data": {"rows": 1}}),
        ]
    )
    client = _client(session)

    getattr(client, method)("/api/report")

    assert len(session.calls) == 2
    assert session.calls[0]["headers"]["Accept"] == accept
    assert len(sleeps) == 1


def test_streaming_shares_the_retry_policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("curation.client.downloads.time.sleep", sleeps.append)
    session = _QueuedSession(
        [
            _Response(503, {"status": "ERROR"}, headers={"Retry-After": "2"}),
            _Response(200, body=b"payload"),
        ]
    )
    client = _client(session)
    dest = tmp_path / "bundle.zip.part"

    received = client._stream_download(
        "/api/access/dataset/:persistentId", {}, {}, dest, None, "zip"
    )

    assert received == len(b"payload")
    assert dest.read_bytes() == b"payload"
    assert len(session.calls) == 2
    assert sleeps == [2.0]
