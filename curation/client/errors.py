"""Exception types and refusal annotation shared across the client stack."""

from typing import Any

from curation.client.http import _error_message
from curation.client.refusals import classify_refusal


class DownloadCancelled(Exception):  # noqa: N818 - public API name; renaming breaks existing callers
    """Raised from a streaming loop when the curator cancels the download."""


class ApiTokenRequired(Exception):  # noqa: N818 - public API name; renaming breaks existing callers
    """Raised before an authenticated read when the client has no token."""


class GuestbookRequired(Exception):  # noqa: N818 - public API name; renaming breaks existing callers
    """The Access API requires guestbook answers before it can stream."""


def annotate_refusal(
    exc: Exception,
    path: str,
    response: Any | None = None,
    *,
    decorate: bool = False,
) -> Exception:
    """Attach one classifier result to an exception, preserving its type/response.

    ``refusal_code``, ``refusal_reason``, ``refusal_action`` and
    ``refusal_detail`` are consumed by the dashboard and detail views. With
    ``decorate=True`` the original exception text gains the safe reason/action
    and support code, so a worker that can only emit a string still shows the
    user what to do next. The original response remains attached throughout.
    """
    try:
        resp = response if response is not None else getattr(exc, "response", None)
        status = int(getattr(resp, "status_code", 0) or 0)
        body = str(getattr(resp, "text", "") or "")
        detail = _error_message(resp) if resp is not None else ""
        info = classify_refusal(path, status, body)
        exc.refusal_code = info.code  # type: ignore[attr-defined]
        exc.refusal_reason = info.reason  # type: ignore[attr-defined]
        exc.refusal_action = info.action  # type: ignore[attr-defined]
        exc.refusal_detail = detail  # type: ignore[attr-defined]
        exc.refusal_expected = info.expected  # type: ignore[attr-defined]
        if decorate and info.code:
            original = str(exc)
            addition = f"{info.reason} {info.action} [refusal: {info.code}]"
            if addition not in original:
                exc.args = (f"{original}\n{addition}",)
    except Exception:
        pass
    return exc


def _with_refusal(entry: tuple[Exception, str, int]) -> Exception:
    """Attach the shared refusal taxonomy to a previously refused read."""
    exc, path, _status = entry
    return annotate_refusal(exc, path)
