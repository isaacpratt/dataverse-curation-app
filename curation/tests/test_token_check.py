"""``DataverseClient.check_api_token`` must judge the token, not reachability.

Regression for dv-oq4q: the Settings probe used to call the public
``/api/info/version`` endpoint unauthenticated, so any invalid API key
still read as "connected". The strict check must ask an authenticated
endpoint (``/api/users/:me``) and keep the four outcomes distinct:
valid, invalid (401/403), unreachable, and unverified/missing.
"""

import json
from typing import Any, cast

import pytest
import requests


class _Response:
    def __init__(self, payload: dict[str, Any], status: int = 200) -> None:
        self._payload = payload
        self.status_code = status
        self.ok = status < 400
        self.text = json.dumps(payload)
        self.content = self.text.encode("utf-8")
        self.headers: dict[str, str] = {}
        self.url = "https://demo.borealisdata.ca/api/users/:me"

    def json(self) -> dict[str, Any]:
        return self._payload

    def raise_for_status(self) -> None:
        if not self.ok:
            raise requests.HTTPError(response=self)


class _Session:
    """Fake HTTP layer: canned response or canned transport failure."""

    def __init__(
        self,
        response: _Response | None = None,
        exc: Exception | None = None,
    ) -> None:
        self._response = response
        self._exc = exc
        self.calls: list[dict[str, Any]] = []

    def get(self, url: str, **kwargs: Any) -> _Response:
        self.calls.append({"url": url, **kwargs})
        if self._exc is not None:
            raise self._exc
        assert self._response is not None
        return self._response


def _client(token: str, session: _Session) -> Any:
    from curation.client.client import DataverseClient

    client = DataverseClient("https://demo.borealisdata.ca", token)
    client._session = cast(Any, session)
    return client


def test_missing_token_is_missing_without_any_request():
    session = _Session(_Response({"status": "OK", "data": {}}))
    client = _client("", session)
    code, status, _detail = client.check_api_token()
    assert (code, status) == ("missing", 0)
    assert session.calls == [], "a missing token must not produce a request"


@pytest.mark.parametrize("status", [401, 403])
def test_rejected_token_is_invalid_and_sends_the_key(status: int):
    token = f"rejected-{status}-token"
    session = _Session(_Response({"status": "ERROR", "message": "Bad API key"}, status=status))
    client = _client(token, session)
    code, got_status, detail = client.check_api_token()
    assert (code, got_status) == ("invalid", status)
    assert session.calls, "the check must reach the authenticated endpoint"
    assert "/api/users/:me" in session.calls[0]["url"]
    assert session.calls[0]["headers"]["X-Dataverse-key"] == token
    assert token not in detail, "the token itself must never ride along in detail"


def test_accepted_token_is_valid_and_cached_for_get_me():
    token = "accepted-token-for-cache"
    session = _Session(
        _Response({"status": "OK", "data": {"identifier": "@curator", "superuser": False}})
    )
    client = _client(token, session)
    code, status, _detail = client.check_api_token()
    assert (code, status) == ("valid", 200)
    assert client.check_api_token()[0] == "valid"
    me = client.get_me()
    assert me is not None
    assert me.get("identifier") == "@curator"
    assert len(session.calls) == 1, "a validated token is reused, not re-asked"


def test_unreachable_host_is_unreachable_not_invalid(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("curation.client.client.time.sleep", lambda _s: None)
    session = _Session(exc=requests.ConnectionError("connection refused"))
    client = _client("unreachable-host-token", session)
    code, status, detail = client.check_api_token()
    assert (code, status) == ("unreachable", 0)
    assert "connection refused" in detail


@pytest.mark.parametrize("status", [404, 500])
def test_other_http_answers_are_unverified_never_valid(
    status: int, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr("curation.client.client.time.sleep", lambda _s: None)
    session = _Session(_Response({"status": "ERROR", "message": "nope"}, status=status))
    client = _client(f"unverified-{status}-token", session)
    code, got_status, _detail = client.check_api_token()
    assert (code, got_status) == ("unverified", status)


def test_200_without_user_data_is_unverified():
    session = _Session(_Response({"status": "OK", "data": ["not", "a", "user"]}))
    client = _client("shapeless-token", session)
    code, _status, _detail = client.check_api_token()
    assert code == "unverified"


def test_rejected_token_never_reaches_the_app_log():
    import curation.applog as applog

    applog.clear()
    token = "log-redaction-token"
    session = _Session(_Response({"status": "ERROR", "message": "Bad API key"}, status=401))
    client = _client(token, session)
    assert client.check_api_token()[0] == "invalid"
    assert token not in "\n".join(applog.lines())
