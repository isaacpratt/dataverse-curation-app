"""Download orchestration for the Dataverse client.

_DownloadsMixin is mixed into DataverseClient; every method here relies on
the core session, retry and guestbook plumbing held in client.client. Kept
separate so client.client stays session/discovery-focused.
"""

import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import requests

from curation.applog import get_app_log
from curation.client.access import _log_enrichment_refusal, _mark_readable, _mark_restricted
from curation.client.constants import _RETRY_ATTEMPTS, _RETRYABLE_NETWORK, _STREAM_CHUNK
from curation.client.errors import (
    DownloadCancelled,
    GuestbookRequired,
    _with_refusal,
    annotate_refusal,
)
from curation.client.http import (
    _backoff_seconds,
    _drop_pooled_connections,
    _error_message,
    _get_following_redirects,
    _request_following_redirects,
    _retry_wait,
    _sleep_for_retry,
)
from curation.client.parsers import (
    _summarize_version_data,
    _version_last_update,
    is_draft_dataset,
)
from curation.client.refusals import classify_refusal, probe_skip_reason, version_probe_order


class _DownloadsMixin:
    # Attributes supplied by DataverseClient at construction/method scope;
    # declared here so mypy understands the mixin contract.
    _session: requests.Session
    _timeout: int
    _api_token: str
    _base_url: str
    _api: Callable[[str], str]
    _get_json: Callable[..., Any]

    def _fetch_version_data(
        self,
        identifier: str,
        version: str = "draft",
        fall_back_on_auth: bool = False,
        order: list[str] | None = None,
    ) -> tuple[dict[str, Any], str, list[str]]:
        """Fetch the raw `data` payload for one dataset version.

        Tries `version` first (correct lowercase, e.g. `:draft`), then
        `:latest` / `:latest-published`, then an unversioned metadata read.
        Returns `(data, used_version, tried)`.

        `order` overrides that sequence with an explicit list of version
        specifiers — the dashboard enrichment passes the order derived from
        the search payload, so the app never asks for a version the search
        already ruled out (a :draft probe on a published dataset is always
        answered "not permitted"). An empty list means "probe no version":
        the unversioned dataset read answers with the version the account
        may see, in one call. `None` keeps the default sequence.

        With `fall_back_on_auth=False` (the default, used for the actual
        check inventory) an auth failure (401/403) fails fast — retrying
        other versions would mask a bad token and risk running checks on
        the wrong version silently.

        With `fall_back_on_auth=True` (dashboard enrichment) an auth
        failure on one version only means "you may not see that
        version" — a published dataset has no readable draft, and a
        guest token cannot see drafts at all. Enrichment then tries the
        next version. When EVERY version was refused, the unversioned
        dataset read decides: if that answers, the account can see the
        dataset but not its versions (an expected, version-scoped refusal);
        only a refusal there too means the dataset is out of reach.
        """
        tried: list[str] = []
        auth_errors: list[tuple[Exception, str, int]] = []
        candidates = list(order) if order is not None else [version, "latest", "latest-published"]
        for ver in candidates:
            api_version = ver if ver.startswith(":") else f":{ver.lower()}"
            vpath = (
                f"/api/datasets/:persistentId/versions/{api_version}"
                if ":" in identifier
                else f"/api/datasets/{identifier}/versions/{api_version}"
            )
            try:
                if ":" in identifier:
                    payload = self._get_json(
                        vpath,
                        params={"persistentId": identifier},
                    )
                else:
                    payload = self._get_json(vpath)
                return payload.get("data", {}), api_version, tried
            except requests.HTTPError as exc:
                resp = getattr(exc, "response", None)
                status = resp.status_code if resp is not None else 0
                tried.append(f"{api_version}={status}")
                if status in (401, 403):
                    if not fall_back_on_auth:
                        # Auth failure: do not silently try other versions.
                        raise
                    # "You may not see this version" — remember it and try
                    # the next one.
                    auth_errors.append((exc, vpath, status))
                    get_app_log().info(
                        f"Version {api_version} not readable for {identifier} "
                        f"({status}), trying next version"
                    )
                    continue
                if status in (400, 404):
                    get_app_log().info(
                        f"Version {api_version} not available for {identifier} ({status}), trying next"
                    )
                    continue
                raise
        # Every version was refused (401/403). Before calling it a token
        # failure, try the unversioned read: the account may see the
        # dataset itself while every version of it stays out of reach —
        # that is an expected refusal, not a broken token.
        if auth_errors:
            try:
                payload = self._get_json(
                    "/api/datasets/:persistentId"
                    if ":" in identifier
                    else f"/api/datasets/{identifier}",
                    params={"persistentId": identifier} if ":" in identifier else None,
                )
            except requests.HTTPError as exc:
                resp = getattr(exc, "response", None)
                status = resp.status_code if resp is not None else 0
                if status not in (401, 403):
                    raise
                # The dataset itself is out of reach for this account.
                raise _with_refusal(auth_errors[-1]) from None
            data = payload.get("data", {})
            return data, "unversioned", tried
        # fallback: try without version (latest published)
        payload = self._get_json(
            "/api/datasets/:persistentId" if ":" in identifier else f"/api/datasets/{identifier}",
            params={"persistentId": identifier} if ":" in identifier else None,
        )
        # dataset metadata contains latestVersion files? try to extract
        data = payload.get("data", {})
        return data, "unversioned", tried

    def enrich_datasets_with_inventory(  # noqa: C901 - grandfathered; complexity burns down as dv-hcg decomposition lands
        self,
        datasets: list[dict[str, Any]],
        max_rows: int = 200,
        max_workers: int = 5,
        progress: Callable[[int, int], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> dict[str, int]:
        """Patch thin search rows with live inventory sums + depositor + state.

        For each row lacking `total_size_bytes`, fetches one version doc
        and patches `total_size_bytes` (summed), `file_count` (only when the
        search value is falsy), `depositor` (only when the version carries
        one), `state` (never clobbering an "In Review" lock confirmation),
        and `has_draft` (set True when the `:draft` doc answers). Patched
        rows get `size_enriched=True`; rows beyond `max_rows` keep thin
        data and get `size_pending=True` so the UI can say so. Never
        embeds file arrays — sums and counts only.

        The version probed comes from the search payload (see
        `version_probe_order`): the dataset read alone answers for a
        published or deaccessioned row (one call), and a row under
        curation is probed at `:draft` first, because that is the only
        version a curator cares about. Rows the account may not read are
        marked, not dropped: they carry an `access` fact with the machine
        reason code and the server's own message, so the dashboard can
        say why.

        Drafts go first so a capped run enriches curation candidates before
        published rows. Per-item isolation: one dataset's failure never
        fails the batch, and a refusal on one dataset never stops the
        others (the search call already proved the token works). Never
        raises; returns {"attempted", "enriched", "pending", "auth_failed",
        "restricted"}.
        """
        from concurrent.futures import ThreadPoolExecutor, as_completed

        try:
            rows = [d for d in (datasets or []) if isinstance(d, dict)]
        except Exception:
            return {
                "attempted": 0,
                "enriched": 0,
                "pending": 0,
                "auth_failed": 0,
                "restricted": 0,
            }
        candidates = [
            ds
            for ds in rows
            if ds.get("total_size_bytes") is None and str(ds.get("persistent_id") or "")
        ]
        # Drafts first: capped runs spend calls on curation candidates.
        try:
            candidates.sort(key=lambda ds: 0 if is_draft_dataset(ds) else 1)
        except Exception:
            pass
        todo = candidates[:max_rows] if max_rows >= 0 else list(candidates)
        for ds in candidates[len(todo) :]:
            try:
                if ds.get("total_size_bytes") is None:
                    ds["size_pending"] = True
            except Exception:
                pass
        result = {
            "attempted": 0,
            "enriched": 0,
            "pending": len(candidates) - len(todo),
            "auth_failed": 0,
            "restricted": 0,
        }
        if not todo:
            return result

        def _fetch_one(ds: dict[str, Any]) -> tuple[dict[str, Any], tuple[Any, ...]]:
            pid = str(ds.get("persistent_id") or "")
            # The search payload already says which versions can exist —
            # probe only those (a :draft probe on a published dataset is
            # always answered "not permitted").
            order = version_probe_order(ds)
            skip_reason = probe_skip_reason(ds)
            if skip_reason:
                get_app_log().info(f"Skipping version probes for {pid}: {skip_reason}")
            # fall_back_on_auth: a published dataset has no readable draft
            # and a guest token cannot see drafts at all — fall through to
            # the published version instead of failing the dataset.
            data, used_version, _tried = self._fetch_version_data(
                pid, fall_back_on_auth=True, order=order
            )
            files, depositor, state, files_known = _summarize_version_data(data)
            return ds, (
                files,
                depositor,
                state,
                used_version,
                files_known,
                _version_last_update(data),
            )

        def _auth_denied(exc: BaseException) -> bool:
            try:
                resp = getattr(exc, "response", None)
                return resp is not None and resp.status_code in (401, 403)
            except Exception:
                return False

        total = len(todo)
        done = 0

        def _bump() -> None:
            """Count one completed future exactly once (success or failure)."""
            nonlocal done
            done += 1
            if progress is not None:
                try:
                    progress(done, total)
                except Exception:
                    pass

        try:
            with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
                futures = {pool.submit(_fetch_one, ds): ds for ds in todo}
                for fut in as_completed(futures):
                    if is_cancelled is not None:
                        try:
                            if is_cancelled():
                                for f in futures:
                                    f.cancel()
                                break
                        except Exception:
                            pass
                    ds = futures[fut]
                    result["attempted"] += 1
                    try:
                        _ds, summary = fut.result()
                    except Exception as exc:
                        if _auth_denied(exc):
                            # The dataset is out of reach for this account.
                            # That is an expected answer, not a broken
                            # token: mark the row and keep going.
                            _mark_restricted(ds, exc)
                            _log_enrichment_refusal(ds, exc)
                            result["restricted"] += 1
                        # A failed row still completes: count it so the
                        # progress callback ends exactly at total.
                        _bump()
                        continue
                    try:
                        (
                            files,
                            depositor,
                            state,
                            used_version,
                            files_known,
                            last_update,
                        ) = summary
                        if last_update:
                            ds["draft_updated_at"] = last_update
                        if files_known:
                            ds["total_size_bytes"] = sum(
                                int(f.get("size_bytes") or 0) for f in files
                            )
                            ds["size_enriched"] = True
                            try:
                                ds.pop("size_pending", None)
                            except Exception:
                                pass
                            if not ds.get("file_count") and files:
                                ds["file_count"] = len(files)
                        if depositor and (
                            not ds.get("depositor") or ds.get("depositor") == ds.get("contact")
                        ):
                            ds["depositor"] = depositor
                        if state and "REVIEW" not in str(ds.get("state") or "").upper():
                            ds["state"] = state
                        if used_version == ":draft" or str(state or "").upper() == "DRAFT":
                            # The dataset read answers with the draft when
                            # the account may see it — that is a draft.
                            ds["has_draft"] = True
                        _mark_readable(ds, used_version, str(ds.get("state") or ""))
                        result["enriched"] += 1
                    except Exception as exc:
                        # A failed row patch must not vanish silently: the
                        # counts stay as they were, but the Log page says
                        # which dataset and why (dv-o8cd).
                        get_app_log().error(
                            f"Enrichment patch failed for "
                            f"{ds.get('persistent_id') or 'unknown'}: "
                            f"{type(exc).__name__}: {exc}"
                        )
                    _bump()
        except Exception as exc:
            get_app_log().error(
                f"Enrichment pool failed ({type(exc).__name__}): {exc} — "
                "remaining rows stay unenriched"
            )
        return result

    # -- download ------------------------------------------------------------

    @staticmethod
    def _check_disk_space(response: Any, dest: Path, label: str) -> None:
        """Refuse a stream that cannot fit on disk when size is advertised."""
        try:
            total_hdr = (getattr(response, "headers", None) or {}).get("Content-Length")
            if total_hdr:
                need = int(total_hdr)
                free = shutil.disk_usage(str(dest.parent)).free
                if need and free < need:
                    raise OSError(
                        f"insufficient disk space for {label}: need {need} bytes, {free} free"
                    )
        except (TypeError, ValueError):
            pass

    def _stream_to_file(  # noqa: C901 - one streaming path with per-caller hooks
        self,
        url: str,
        params: dict[str, str],
        headers: dict[str, str],
        dest: Path,
        progress: Callable[[int], None] | None,
        label: str,
        is_cancelled: Callable[[], bool] | None = None,
        *,
        log_label: str | None = None,
        log_summary: str = "streaming…",
        on_denied: Callable[[Any], None] | None = None,
        on_missing: Callable[[Any], int | None] | None = None,
        check_disk_space: bool = False,
        network_error: Callable[[Exception], Exception] | None = None,
    ) -> int | None:
        """Stream one URL to `dest` with the shared retry/backoff policy.

        Returns bytes received, or whatever `on_missing` returns for a
        400/404 (the bundle path returns None so the caller tries the next
        version). `on_denied` runs for 401/403 before the status is raised;
        `on_missing` runs for 400/404 and may raise instead of returning.
        Auth failures are never retried. `dest` is truncated at the start of
        every attempt, so callers must pass a .part path. `is_cancelled` is
        polled per chunk; a True answer raises DownloadCancelled, which is
        never retried.
        """
        from curation.applog import log_response

        prefix = log_label or f"Download {label}"
        if is_cancelled and is_cancelled():
            raise DownloadCancelled(label)
        for attempt in range(_RETRY_ATTEMPTS):
            try:
                start = time.monotonic()
                with _get_following_redirects(
                    self._session,
                    url,
                    params=params,
                    headers=headers,
                    timeout=self._timeout,
                    stream=True,
                ) as response:
                    status = response.status_code
                    if status in (401, 403):
                        if on_denied is not None:
                            on_denied(response)
                        response.raise_for_status()
                    if status in (400, 404) and on_missing is not None:
                        return on_missing(response)
                    log_response("GET", str(response.url), status, 0, log_summary)
                    response.raise_for_status()
                    if check_disk_space:
                        self._check_disk_space(response, dest, label)
                    received = 0
                    with open(dest, "wb") as handle:
                        for chunk in response.iter_content(chunk_size=_STREAM_CHUNK):
                            if not chunk:
                                continue
                            if is_cancelled and is_cancelled():
                                raise DownloadCancelled(label)
                            handle.write(chunk)
                            received += len(chunk)
                            if progress:
                                try:
                                    progress(received)
                                except Exception:
                                    pass
                elapsed_ms = int((time.monotonic() - start) * 1000)
                get_app_log().info(f"Downloaded {received} bytes in {elapsed_ms} ms ({label})")
                return received
            except requests.HTTPError as exc:
                annotate_refusal(exc, url, decorate=True)
                resp = getattr(exc, "response", None)
                status = resp.status_code if resp is not None else 0
                if status in (401, 403):
                    raise
                if status in (400, 404):
                    code = str(getattr(exc, "refusal_code", "") or "")
                    if code not in (
                        "download_not_found",
                        "not_found",
                        "no_published_version",
                        "no_draft_version",
                    ):
                        raise
                    get_app_log().info(f"{prefix} failed ({status}), trying next")
                    return None
                wait = _retry_wait(exc, attempt)
                if wait is not None and attempt < _RETRY_ATTEMPTS - 1:
                    get_app_log().error(
                        f"{prefix} transient HTTP error, retrying in "
                        f"{wait:.1f}s (attempt {attempt + 1}/{_RETRY_ATTEMPTS})"
                    )
                    _sleep_for_retry(wait)
                    continue
                raise
            except _RETRYABLE_NETWORK as exc:
                if attempt < _RETRY_ATTEMPTS - 1:
                    wait = _backoff_seconds(attempt)
                    get_app_log().error(
                        f"{prefix} network error, retrying in {wait:.1f}s "
                        f"(attempt {attempt + 1}/{_RETRY_ATTEMPTS}): {exc}"
                    )
                    _drop_pooled_connections(self._session)
                    _sleep_for_retry(wait)
                    continue
                get_app_log().error(
                    f"{prefix} network error (attempt {attempt + 1}/{_RETRY_ATTEMPTS}): {exc}"
                )
                if network_error is not None:
                    raise network_error(exc) from exc
                raise requests.ConnectionError(
                    f"{exc} — the remote host closed the connection. "
                    "Try again; if it persists check your VPN/proxy or that "
                    f"{self._base_url} is reachable."
                ) from exc
        raise requests.ConnectionError(  # pragma: no cover - loop always returns or raises
            f"{prefix} failed after {_RETRY_ATTEMPTS} attempts"
        )

    def _stream_url(
        self,
        url: str,
        params: dict[str, str],
        dl_headers: dict[str, str],
        dest: Path,
        progress: Callable[[int], None] | None,
        label: str,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> int | None:
        """Stream one URL to `dest`, with retries.

        Returns bytes received, or None when the server answers 400/404
        (version unavailable — caller tries the next version). Auth failures
        (401/403) raise immediately so a bad token is not masked by version
        fallback. Raises on persistent network/HTTP failure.
        """

        def _denied(response: Any) -> None:
            info = classify_refusal(str(response.url), response.status_code, response.text)
            get_app_log().error(
                f"Download {label} denied ({response.status_code}, {info.code}) — "
                f"{info.reason} {info.action} Not trying other versions."
            )

        def _missing(response: Any) -> int | None:
            message = _error_message(response)
            info = classify_refusal(url, response.status_code, response.text)
            if info.code == "guestbook_required":
                get_app_log().error(f"Download {label} blocked: {info.reason} {info.action}")
                exc = GuestbookRequired(message or info.reason)
                annotate_refusal(exc, str(response.url), response, decorate=True)
                raise exc
            if info.code not in (
                "download_not_found",
                "not_found",
                "no_published_version",
                "no_draft_version",
            ):
                # Terms, permission and malformed-request failures cannot be
                # fixed by silently trying another version.
                response.raise_for_status()
            self._last_download_error = (
                f"{message or info.reason} {info.action} "
                f"(HTTP {response.status_code}; refusal: {info.code})"
            )
            get_app_log().info(
                f"Download {label} not available ({response.status_code}, {info.code}): "
                f"{message or info.reason} {info.action}"
            )
            return None

        return self._stream_to_file(
            url,
            params,
            dl_headers,
            dest,
            progress,
            label,
            is_cancelled,
            log_label=f"Download {label}",
            on_denied=_denied,
            on_missing=_missing,
            check_disk_space=True,
        )

    def _stream_download(
        self,
        path: str,
        params: dict[str, str],
        dl_headers: dict[str, str],
        dest: Path,
        progress: Callable[[int], None] | None,
        label: str,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> int | None:
        """Stream an API path (one version attempt) — see _stream_url."""
        return self._stream_url(
            self._api(path), params, dl_headers, dest, progress, label, is_cancelled
        )

    def _guestbook_signed_url(self, identifier: str, guestbook_response: dict[str, Any]) -> str:
        """POST a guestbook response and return Dataverse's signed download URL.

        Dataverse never streams the bundle for a guestbook-protected dataset
        directly: POSTing the answers records the response and answers with
        ``{"data": {"signedUrl": "..."}}``; the signed URL then streams the
        ZIP (it carries ``gbrecs=true``/``gbrids=...``). The POST requires an
        API token, so a guestbook cannot be answered without one.
        """
        if not self._api_token:
            raise requests.HTTPError(
                "This dataset requires a guestbook response, which needs a "
                "Dataverse API token. Add one in Settings (Ctrl+,)."
            )
        by_pid = ":" in identifier
        path = (
            "/api/access/dataset/:persistentId" if by_pid else f"/api/access/dataset/{identifier}"
        )
        params = {"persistentId": identifier} if by_pid else {}
        headers = {
            "X-Dataverse-key": self._api_token,
            "Content-Type": "application/json",
        }
        response = _request_following_redirects(
            self._session,
            "POST",
            self._api(path),
            params=params,
            headers=headers,
            json={"guestbookResponse": guestbook_response or {}},
            timeout=self._timeout,
        )
        try:
            if response.status_code == 400:
                message = _error_message(response)
                raise requests.HTTPError(
                    "Dataverse rejected the guestbook response: "
                    + (message or "a required answer is missing.")
                )
            response.raise_for_status()
            payload = response.json()
        finally:
            try:
                response.close()
            except Exception:
                pass
        data = payload.get("data") if isinstance(payload, dict) else None
        signed = data.get("signedUrl") if isinstance(data, dict) else None
        if not signed:
            raise requests.HTTPError(
                "Dataverse accepted the guestbook response but returned no "
                "download link. Try downloading from the dataset's web page."
            )
        get_app_log().info("Guestbook accepted — streaming the signed download URL")
        return str(signed)

    def download_dataset_zip(
        self,
        identifier: str,
        dest: Path,
        version: str = "draft",
        progress: Callable[[int], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
        guestbook_response: dict[str, Any] | None = None,
    ) -> Path:
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Access API expects plain version name (draft/latest) without colon; keep original case for dataset.xhtml but API is lower
        # Use Accept: */* for zip download (application/json causes 406)
        dl_headers = {}
        if self._api_token:
            dl_headers["X-Dataverse-key"] = self._api_token
        access_version = version.lstrip(":").lower()
        by_pid = ":" in identifier
        self._last_download_error = ""
        if guestbook_response is not None:
            # Answering the guestbook is a separate exchange: POST the answers,
            # then stream the signed URL. Version fallback does not apply (the
            # POST endpoint already picks the draft when the token may see it).
            signed_url = self._guestbook_signed_url(identifier, guestbook_response)
            if (
                self._stream_url(signed_url, {}, {}, dest, progress, "guestbook", is_cancelled)
                is not None
            ):
                return dest
            detail = getattr(self, "_last_download_error", "") or "the bundle was not found"
            raise requests.HTTPError(f"Dataset bundle download failed: {detail}.")
        # Try requested version, fall back to latest if not found
        for ver in (access_version, "latest"):
            params = {"persistentId": identifier, "version": ver} if by_pid else {"version": ver}
            path = (
                "/api/access/dataset/:persistentId"
                if by_pid
                else f"/api/access/dataset/{identifier}"
            )
            if (
                self._stream_download(
                    path, params, dl_headers, dest, progress, f"version {ver}", is_cancelled
                )
                is not None
            ):
                return dest
        # final attempt without version
        path = (
            "/api/access/dataset/:persistentId" if by_pid else f"/api/access/dataset/{identifier}"
        )
        params = {"persistentId": identifier} if by_pid else {}
        if (
            self._stream_download(
                path, params, dl_headers, dest, progress, "unversioned", is_cancelled
            )
            is None
        ):
            detail = (
                getattr(self, "_last_download_error", "") or "the dataset or version was not found"
            )
            raise requests.HTTPError(
                f"Dataset bundle download failed: {detail}. Check that the dataset "
                "exists on this Dataverse and that the API token can access it."
            )
        return dest

    def download_datafile_original(
        self,
        file_id: str,
        dest: Path,
        progress: Callable[[int], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> Path:
        """Download one file in its ORIGINAL uploaded format.

        Tabular ingests are served as generated .tab by default; passing
        ?format=original returns the depositor's upload (e.g. .sav). Raises
        RuntimeError when the original is unavailable and the original
        HTTPError (with response/status) for authentication or permission
        failures. `is_cancelled` is polled before each attempt and per chunk; a True
        answer raises DownloadCancelled, which is never retried.
        """
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dl_headers: dict[str, str] = {"Accept": "*/*"}
        if self._api_token:
            dl_headers["X-Dataverse-key"] = self._api_token

        def _denied(response: Any) -> None:
            # Let the shared streamer raise the original HTTPError so its
            # response/status and classified action survive per-file handling.
            info = classify_refusal(str(response.url), response.status_code, response.text)
            get_app_log().error(
                f"Original download for file {file_id} refused "
                f"({response.status_code}, {info.code}): {info.reason} {info.action}"
            )

        def _missing(response: Any) -> int | None:
            raise RuntimeError(
                f"original format unavailable for file {file_id} ({response.status_code})"
            )

        def _network_error(exc: Exception) -> Exception:
            return RuntimeError(f"original-format download failed for file {file_id}: {exc}")

        self._stream_to_file(
            self._api(f"/api/access/datafile/{file_id}"),
            {"format": "original"},
            dl_headers,
            dest,
            progress,
            f"datafile {file_id}",
            is_cancelled,
            log_label=f"GET datafile/{file_id}",
            log_summary="streaming original…",
            on_denied=_denied,
            on_missing=_missing,
            network_error=_network_error,
        )
        return dest
