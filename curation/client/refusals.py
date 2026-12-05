"""Shared refusal classification for the Native and Access APIs.

A 4xx answer is not always a bug: a dataset may have no published version, a
draft may be outside this account's curation scope, or a download may require a
guestbook. Every recognized refusal has a stable support code, a safe named
reason and a suggested next action. ``expected`` controls log severity only; it
never decides whether the caller receives the code and action.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from curation.client.constants import (
    _REFUSAL_COMPARE,
    _REFUSAL_VERSIONS,
    _VERSION_DRAFT,
)
from curation.client.parsers import is_draft_dataset


@dataclass(frozen=True)
class Refusal:
    """A support-safe explanation of one HTTP refusal."""

    code: str
    reason: str
    action: str
    expected: bool = False


_UNKNOWN = Refusal("", "", "")


def _classified(code: str, reason: str, action: str, expected: bool = False) -> Refusal:
    return Refusal(code, reason, action, expected)


def classify_refusal(path: str, status: int, body: str = "") -> Refusal:  # noqa: C901 - one exhaustive response taxonomy
    """Classify a response without exposing its raw body as interface copy.

    Unsupported statuses return an empty refusal, preserving the existing
    ``expected_api_reason`` contract for successes and 5xx responses. Unknown
    400/401/403/404 responses still receive a stable generic code and action.
    """
    p = str(path or "").lower()
    text = str(body or "").lower()
    try:
        code = int(status)
    except (TypeError, ValueError):
        return _UNKNOWN
    if code not in (400, 401, 403, 404):
        return _UNKNOWN

    is_versions = _REFUSAL_VERSIONS in p
    is_draft = "/versions/:draft" in p
    is_published = "/versions/:latest" in p
    is_compare = _REFUSAL_COMPARE in p
    is_curation = "curationstatus" in p
    is_labels = "allowedcurationlabels" in p
    is_access = "/api/access/" in p
    is_datafile = "/api/access/datafile" in p
    says_missing = any(
        phrase in text for phrase in ("not found", "does not exist", "could not find")
    )
    token_rejected = ":guest" in text or any(
        marker in text for marker in ("token", "api key", "apikey")
    )

    if token_rejected:
        return _classified(
            "authentication_failed",
            "Dataverse rejected this account's API token.",
            "Check or replace the Dataverse API token in Settings, then try again.",
        )

    if "guestbook" in text or "guestbookresponse" in text:
        return _classified(
            "guestbook_required",
            "A guestbook response is required before this download.",
            "Complete the required guestbook fields in the download window, then try again.",
            expected=True,
        )
    if any(
        phrase in text
        for phrase in (
            "terms of access",
            "terms of use",
            "accept the terms",
            "terms must be accepted",
            "termsrequired",
        )
    ):
        return _classified(
            "terms_required",
            "The dataset's terms must be accepted before this download.",
            "Open the dataset in Dataverse, review and accept its terms, then try again.",
            expected=True,
        )

    if code in (401, 403):
        if says_missing and is_versions:
            if is_draft:
                return _classified(
                    "no_draft_version",
                    "The dataset has no draft version.",
                    "Review the published version, or ask the depositor whether an update is planned.",
                    expected=True,
                )
            return _classified(
                "no_published_version",
                "The dataset has no published version.",
                "Check whether the dataset is deaccessioned or still only a draft.",
                expected=True,
            )
        if is_compare:
            return _classified(
                "versions_not_readable",
                "This account may not compare this dataset's versions.",
                "Ask the dataset administrator for version-read permission, or review the readable version only.",
                expected=True,
            )
        if is_draft or (is_versions and not is_published):
            return _classified(
                "draft_not_readable",
                "This account may not read the dataset's draft version.",
                "Ask the dataset administrator to add this account to its curation scope, or review the published version.",
                expected=True,
            )
        if is_published:
            return _classified(
                "version_not_readable",
                "This account may not read this dataset's published version.",
                "Request dataset access from its administrator, then try again.",
                expected=True,
            )
        if is_curation:
            return _classified(
                "not_under_curation",
                "Curation status is unavailable to this account for this dataset.",
                "No action is needed if the dataset is outside your curation scope; otherwise ask a collection administrator for access.",
                expected=True,
            )
        if is_labels:
            return _classified(
                "labels_not_readable",
                "This account may not read curation labels for this collection.",
                "Ask a collection administrator for PublishDataset permission, then refresh.",
                expected=True,
            )
        if is_access:
            if is_datafile:
                return _classified(
                    "restricted_file",
                    "This account may not download the restricted file.",
                    "Request file access on the dataset's Dataverse page, or ask a curator to grant access.",
                )
            return _classified(
                "download_not_permitted",
                "This account may not download this dataset.",
                "Request download access from the dataset administrator, then try again.",
            )
        if code == 401:
            return _classified(
                "authentication_failed",
                "Dataverse could not authenticate this request.",
                "Check or replace the Dataverse API token in Settings, then try again.",
            )
        return _classified(
            "permission_denied",
            "This account does not have permission for the requested operation.",
            "Ask the dataset or collection administrator to grant access, then try again.",
        )

    if code == 400:
        if is_access and says_missing:
            return _classified(
                "download_not_found",
                "The requested dataset, file or version was not found.",
                "Refresh the dataset metadata and try another available version.",
                expected=True,
            )
        if is_curation:
            return _classified(
                "not_under_curation",
                "The dataset has no curation status available for this request.",
                "No action is needed unless the dataset should be under curation; in that case, ask the depositor to submit a draft.",
                expected=True,
            )
        if is_labels:
            return _classified(
                "labels_unavailable",
                "Curation labels are unavailable for this collection or dataset.",
                "Check the collection's curation-label configuration and this account's PublishDataset permission.",
                expected=True,
            )
        return _classified(
            "bad_request",
            "Dataverse rejected the request as invalid.",
            "Check the request settings and try again; if it persists, give support the code bad_request.",
        )

    # 404
    if is_compare:
        return _classified(
            "no_versions_to_compare",
            "There is no published/draft version pair to compare.",
            "Open the dataset again after both a published version and a draft exist.",
            expected=True,
        )
    if is_draft:
        return _classified(
            "no_draft_version",
            "The dataset has no draft version.",
            "Review the published version, or ask the depositor whether an update is planned.",
            expected=True,
        )
    if is_published:
        return _classified(
            "no_published_version",
            "The dataset has no published version.",
            "Check whether the dataset is deaccessioned or still only a draft.",
            expected=True,
        )
    if is_versions:
        return _classified(
            "no_visible_versions",
            "The dataset has no versions visible to this account.",
            "Request dataset access, or check whether it has any published or draft versions.",
            expected=True,
        )
    if is_curation:
        return _classified(
            "not_under_curation",
            "The dataset is not under curation and has no draft status.",
            "No action is needed unless a draft should exist; in that case, ask the depositor to submit it.",
            expected=True,
        )
    if is_labels:
        return _classified(
            "labels_unavailable",
            "This collection does not expose curation labels.",
            "Check the collection's curation-label configuration before assigning a label.",
            expected=True,
        )
    if "listcurationstates" in p:
        return _classified(
            "curation_states_unavailable",
            "This instance does not expose the bulk curation-state report.",
            "Continue with per-dataset curation reads, or ask the instance administrator about curation labels.",
            expected=True,
        )
    if "timestamps" in p:
        return _classified(
            "timestamps_unavailable",
            "This instance does not expose dataset timestamps.",
            "Continue without lifecycle timestamps, or check the instance's Dataverse version.",
            expected=True,
        )
    if is_access:
        return _classified(
            "download_not_found",
            "The requested dataset, file or version was not found.",
            "Refresh the dataset metadata and try another available version.",
            expected=True,
        )
    return _classified(
        "not_found",
        "The requested Dataverse resource was not found.",
        "Refresh the data and check the dataset or collection identifier, then try again.",
    )


def _refusal(path: str, status: int, body: str = "") -> tuple[str, str]:
    """Backward-compatible ``(code, expected reason)`` view of the classifier."""
    info = classify_refusal(path, status, body)
    return info.code, info.reason if info.expected else ""


def expected_api_reason(path: str, status: int, body: str = "") -> str:
    """Why this refusal is an expected answer ("" = an unexpected error)."""
    try:
        info = classify_refusal(path, status, body)
        return info.reason if info.expected else ""
    except Exception:
        return ""


def refusal_code(path: str, status: int, body: str = "") -> str:
    """Stable machine code for a refusal ("" for an unsupported status)."""
    try:
        return classify_refusal(path, status, body).code
    except Exception:
        return ""


def refusal_action(path: str, status: int, body: str = "") -> str:
    """Suggested next action for a refusal, including unexpected 4xx answers."""
    try:
        return classify_refusal(path, status, body).action
    except Exception:
        return ""


def version_probe_order(ds: Any) -> list[str]:
    """Which version specifiers to probe for a crawl row (empty = read the dataset once)."""
    try:
        if not isinstance(ds, dict):
            return []
        if is_draft_dataset(ds):
            return [_VERSION_DRAFT]
        return []
    except Exception:
        return []


def probe_skip_reason(ds: Any) -> str:
    """Why a version probe was skipped for this row ("" when nothing was skipped)."""
    try:
        if not isinstance(ds, dict):
            return ""
        if is_draft_dataset(ds):
            return ""
        state = str(ds.get("state") or "").upper()
        if state == "DEACCESSIONED":
            return (
                "the search payload lists this dataset as deaccessioned — its "
                "record answers, but it has no version to ask for"
            )
        return (
            "the search payload lists this dataset as published with no draft — "
            "the dataset read answers with the published version in one call"
        )
    except Exception:
        return ""
