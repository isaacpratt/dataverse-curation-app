"""Background workers for network and engine tasks."""

from __future__ import annotations

import atexit
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QThread, Signal

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from curation.client import DataverseClient

from ui.i18n import t
from ui.progress import (
    PHASE_DISCOVERY,
    PHASE_ENRICHMENT,
    PHASE_LABELS,
    PHASE_LOCKS,
    phase_fraction,
)

# Parallelism for per-dataset confirmation calls (locks, label fallback).
# DataverseClient gives each thread its own requests.Session (see
# curation/client/client.py) and applog is lock-guarded, so plain worker
# threads are safe; 8 keeps small instances fast without hammering.
_POOL_SIZE = 8

# Review-inbox scan cache: find_review_submissions re-reads up to 5 inbox
# pages, so memoize per (instance, dataset, token) for 10 minutes —
# reopening a dataset skips the rescan. Token hash is included so a token
# switch never reuses the prior user's inbox.
_INBOX_TTL_S = 600.0
_inbox_cache: dict[tuple[str, str, str], tuple[float, list[dict[str, str]]]] = {}
_inbox_lock = threading.Lock()

# Every QThread the app starts is tracked here, so the process can stop
# them before teardown. A QThread destroyed while it is still running
# aborts the process (Qt prints "QThread: Destroyed while thread is
# still running" and calls abort), which is reachable when the user
# quits mid-scan and when an offscreen probe ends with a worker live.
_LIVE_WORKERS: set[QThread] = set()

# One aboutToQuit hook per application, not one per registered worker: a
# detail page can register dozens during a session. Track the app so a new
# QApplication in tests/probes gets its own hook.
_QUIT_HOOK_APP: Any = None


def register_worker(worker: QThread) -> None:
    """Track a QThread so the process can stop it before teardown."""
    _LIVE_WORKERS.add(worker)
    # Absorb the signal's payload: several workers emit `finished` with an
    # argument (dict, list, DatasetReport...). Without *args Qt would bind
    # that payload to `w` and `discard()` would raise TypeError
    # ("unhashable type: 'dict' / 'DatasetReport'").
    worker.finished.connect(lambda *_, w=worker: _LIVE_WORKERS.discard(w))
    # The app quitting is the clean path: stop the workers there, before
    # the application object (and the widgets holding the threads) dies.
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        global _QUIT_HOOK_APP
        if app is not None and app is not _QUIT_HOOK_APP:
            app.aboutToQuit.connect(stop_all_workers)
            _QUIT_HOOK_APP = app
    except Exception:
        pass


def stop_all_workers(timeout_ms: int = 10000) -> None:
    """Stop every tracked worker and wait for it to finish.

    The workers check ``isInterruptionRequested()`` between steps, so
    they stop promptly rather than running their task to the end.
    """
    for worker in list(_LIVE_WORKERS):
        try:
            if worker.isRunning():
                worker.requestInterruption()
                worker.wait(timeout_ms)
        except Exception:
            pass
    _LIVE_WORKERS.clear()


# The process can end without a clean quit (a probe, a Ctrl+C in a
# console): stop the workers there too.
atexit.register(stop_all_workers)


def _inbox_key(base_url: str, pid: str, api_token: str) -> tuple[str, str, str]:
    import hashlib

    try:
        token_hash = hashlib.sha256((api_token or "").encode("utf-8")).hexdigest()[:16]
    except Exception:
        token_hash = ""
    return (base_url, pid, token_hash)


def _require_valid_api_token(client: Any) -> None:
    """Refuse authenticated work unless the client's token is accepted.

    One ``/api/users/:me`` call per (instance, token) per process (the
    client caches a success), so the crawl-to-detail flow pays it once.
    Anything but a valid verdict raises ``RuntimeError`` with the reason
    the worker surfaces as its error (dv-oq4q).
    """
    code, status, detail = client.check_api_token()
    if code == "valid":
        return
    base_url = str(getattr(client, "_base_url", "") or "")
    if code == "missing":
        raise RuntimeError(t("workers.api_token_missing"))
    if code == "invalid":
        raise RuntimeError(t("workers.api_token_invalid", status=status))
    if code == "unreachable":
        raise RuntimeError(t("workers.api_token_unreachable", base_url=base_url, exc=detail))
    raise RuntimeError(t("workers.api_token_unverified", base_url=base_url, status=status))


class CrawlWorker(QThread):
    finished = Signal(list)
    error = Signal(str)
    # Emitted when the crawl is interrupted (app shutdown / stop): the UI
    # keeps the rows streamed so far and resets its loading state through
    # this signal instead of waiting for a finished/error that never come
    # (dv-wqyc).
    cancelled = Signal()
    # One Search page of durable rows (shallow copies), emitted as each
    # page lands so the dashboard paints progressively (dv-wqyc).
    datasetsDiscovered = Signal(list)
    progress = Signal(str)
    # Emitted alongside finished: the instance's curation-label set so the
    # dashboard can offer per-instance label filtering. Carried separately
    # because `finished(list)` signature is fixed.
    labelsDiscovered = Signal(list)
    # Emitted with the PURE probe result (never the filter union):
    # {"labels": [...], "probed": bool, "collection": str}. The dashboard
    # stamps the disk slot only when probed is True, so a cache hit can
    # never freeze an unverified union in place.
    allowedProbed = Signal(dict)
    # Emitted during dashboard enrichment with shallow copies of newly
    # enriched rows (batched): the dashboard merges them into the painted
    # table progressively so a 1300-row crawl never blocks the UI.
    enriched = Signal(list)
    # Emitted with the overall crawl fraction (0..1) for the progress
    # ring. Phased: discovery → enrichment → locks → labels. The value
    # is monotonic; a skipped phase jumps to the next phase's floor.
    progressFraction = Signal(float)

    # Dashboard enrichment bounds (approved scope): drafts first, capped,
    # sums-only, flushed to the table in batches.
    #
    # The cap is measured, not guessed (dv-gj9; tools/perf/bench_enrichment_cap.py,
    # 5,000-row synthetic collection, simulated 100 ms GET latency, 5
    # workers, exact fetch count): 200 rows costs ~4 s of background
    # enrichment (50 rows ~1 s, 400 ~8 s, 1,000 ~20 s, 5,000 ~100 s).
    # Drafts go first, so a capped run spends its whole call budget on
    # the rows most likely to need action; the cap does not gate when the
    # first enriched rows reach the table (progressive paints flush
    # every 25 completions), so halving it buys nothing the user sees.
    # 200 stays; the Log records the value and the fetch count of every
    # refresh.
    _ENRICH_MAX_ROWS = 200
    _ENRICH_WORKERS = 5
    _ENRICH_FLUSH_EVERY = 25

    @classmethod
    def _enrichment_log_line(cls, attempted: int) -> str:
        """Build the one Log line a refresh writes about enrichment (dv-gj9).

        The cap and the fetch count together explain a refresh's cost, so
        a slow crawl can be attributed to the enrichment fan-out instead
        of guessed at.
        """
        return t(
            "workers.enrichment_log",
            cap=cls._ENRICH_MAX_ROWS,
            workers=cls._ENRICH_WORKERS,
            attempted=attempted,
        )

    def __init__(
        self,
        base_url: str,
        api_token: str,
        subtree: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        register_worker(self)
        self._base_url = base_url
        self._api_token = api_token
        self._subtree = subtree
        self._last_fraction = -1.0

    def _emit_fraction(self, value: float) -> None:
        """Emit a monotonic overall fraction for the progress ring.

        Never goes backwards (a later phase always has a higher floor),
        so the ring cannot visibly rewind.
        """
        try:
            frac = float(value)
        except (TypeError, ValueError):
            return
        if frac < 0.0:
            frac = 0.0
        elif frac > 1.0:
            frac = 1.0
        if frac <= self._last_fraction:
            return
        self._last_fraction = frac
        try:
            self.progressFraction.emit(frac)
        except Exception:
            pass

    def _discovery_progress(self, page: int, pages_total: int, collected: int) -> None:
        """One Search page landed: update the chip and the progress ring."""
        try:
            if pages_total > 0:
                self.progress.emit(
                    t(
                        "workers.fetching_page",
                        page=page,
                        pages=pages_total,
                        found=collected,
                    )
                )
                self._emit_fraction(phase_fraction(PHASE_DISCOVERY, page, pages_total))
            else:
                self.progress.emit(t("workers.fetching_found", found=collected))
                self._emit_fraction(phase_fraction(PHASE_DISCOVERY, collected, 0))
        except Exception:
            pass

    def _forward_discovered_page(self, rows: list[dict[str, Any]]) -> None:
        """Forward one Search page to the dashboard as signal copies (dv-wqyc)."""
        try:
            if rows:
                self.datasetsDiscovered.emit([dict(d) for d in rows])
        except Exception:
            pass

    def _discover(self, client: Any) -> list[dict[str, Any]]:
        """Total-driven Search crawl. Cancellation is polled by the client."""
        coll = self._subtree.strip() or t("workers.whole_repository")
        self.progress.emit(t("workers.fetching_all", collection=coll))
        self._emit_fraction(phase_fraction(PHASE_DISCOVERY, 0, 0))
        return list(
            client.list_draft_datasets(
                self._subtree,
                progress=self._discovery_progress,
                is_cancelled=self.isInterruptionRequested,
                page_rows=self._forward_discovered_page,
            )
        )

    def _enrich_progress(
        self,
        done: int,
        total: int,
        datasets: list[dict[str, Any]],
        emitted: set[str],
        pending_batch: list[dict[str, Any]],
    ) -> None:
        """One enrichment completion: update the ring and flush fresh rows."""
        try:
            self.progress.emit(t("workers.enriching_progress", done=done, total=total))
            self._emit_fraction(phase_fraction(PHASE_ENRICHMENT, done, total))
        except Exception:
            pass
        # Progressive paint: hand newly enriched rows to the dashboard every
        # _ENRICH_FLUSH_EVERY completions (plus the tail), as shallow copies —
        # the worker keeps the live dicts for the final finished() payload.
        try:
            for d in datasets:
                try:
                    pid = str(d.get("persistent_id") or "")
                except Exception:
                    continue
                if d.get("size_enriched") and pid and pid not in emitted:
                    pending_batch.append(d)
                    emitted.add(pid)
            if pending_batch and (
                len(pending_batch) >= CrawlWorker._ENRICH_FLUSH_EVERY or done >= total
            ):
                self.enriched.emit([dict(d) for d in pending_batch])
                pending_batch.clear()
        except Exception:
            pass

    def _enrich(self, client: Any, datasets: list[dict[str, Any]]) -> bool:
        """Patch thin rows progressively. Returns False when cancelled."""
        from curation.applog import get_app_log

        try:
            total_rows = len(datasets)
            if total_rows:
                self.progress.emit(t("workers.enriching", count=total_rows))
                emitted: set[str] = set()
                pending_batch: list[dict[str, Any]] = []

                def _on_enrich_progress(done: int, total: int) -> None:
                    self._enrich_progress(done, total, datasets, emitted, pending_batch)

                enrich_stats = client.enrich_datasets_with_inventory(
                    datasets,
                    max_rows=CrawlWorker._ENRICH_MAX_ROWS,
                    max_workers=CrawlWorker._ENRICH_WORKERS,
                    progress=_on_enrich_progress,
                    is_cancelled=self.isInterruptionRequested,
                )
                if self.isInterruptionRequested():
                    return False
                try:
                    n_attempted = int((enrich_stats or {}).get("attempted", 0))
                    # The cap is a measured value (dv-gj9; see
                    # tools/perf/bench_enrichment_cap.py): log it and the fetch
                    # count every refresh so a slow refresh can be
                    # attributed to the enrichment fan-out.
                    get_app_log().info(CrawlWorker._enrichment_log_line(n_attempted))
                except Exception:
                    pass
                try:
                    rest = [
                        dict(d)
                        for d in datasets
                        if d.get("size_enriched")
                        and str(d.get("persistent_id") or "") not in emitted
                    ]
                    if rest:
                        self.enriched.emit(rest)
                except Exception:
                    pass
                try:
                    n_enriched = int((enrich_stats or {}).get("enriched", 0))
                    n_pending = int((enrich_stats or {}).get("pending", 0))
                except Exception:
                    n_enriched, n_pending = 0, 0
                if n_enriched:
                    tail = t("workers.beyond_cap", count=n_pending) if n_pending else ""
                    self.progress.emit(
                        t(
                            "workers.enriched",
                            count=n_enriched,
                            tail=tail,
                        )
                    )
        except Exception:
            pass
        return True

    def _probe_locks(self, client: Any, datasets: list[dict[str, Any]]) -> int | None:
        """Confirm In Review from the locks endpoint. None means cancelled."""
        from curation.client import STATE_IN_REVIEW

        total = len(datasets)
        in_review_n = 0

        def _check_lock(
            ds: dict[str, Any],
        ) -> tuple[dict[str, Any], bool, dict[str, Any]]:
            refusal: dict[str, Any] = {}
            try:
                flag = bool(client.dataset_in_review(ds.get("persistent_id", "")))
            except Exception as exc:
                # A failed probe is not evidence of "not in review". 401/403
                # keeps the classified refusal; anything else (500, transport
                # failure) is recorded as not readable so the row says the
                # lock state is unknown instead of silently counting as no.
                flag = False
                status = int(getattr(getattr(exc, "response", None), "status_code", 0) or 0)
                if status in (401, 403):
                    refusal = {
                        "state": "restricted",
                        "reason": str(getattr(exc, "refusal_code", "") or "permission_denied"),
                        "detail": str(getattr(exc, "refusal_detail", "") or ""),
                        "action": str(getattr(exc, "refusal_action", "") or ""),
                        "status": status,
                    }
                else:
                    refusal = {
                        "state": "unreadable",
                        "reason": "not_readable",
                        "detail": str(exc),
                        "action": "",
                        "status": status,
                    }
            return ds, flag, refusal

        with ThreadPoolExecutor(max_workers=_POOL_SIZE) as pool:
            futures: list[Any] = [pool.submit(_check_lock, ds) for ds in datasets]
            # as_completed avoids head-of-line blocking: one stalled
            # locks call no longer stalls all later results.
            for done_n, fut in enumerate(as_completed(futures), start=1):
                if self.isInterruptionRequested():
                    for f in futures:
                        f.cancel()
                    return None
                ds, flag, refusal = fut.result()
                if refusal:
                    # An unreadable lock endpoint is not a negative review
                    # result. Keep the row and show the classified auth error.
                    ds["access"] = refusal
                if flag:
                    ds["state"] = STATE_IN_REVIEW
                    in_review_n += 1
                if done_n % 10 == 0 or done_n == total:
                    self.progress.emit(
                        t(
                            "workers.checking_locks",
                            done=done_n,
                            total=total,
                            in_review=in_review_n,
                        )
                    )
                    self._emit_fraction(phase_fraction(PHASE_LOCKS, done_n, total))
        return in_review_n

    def _identity_and_report(self, client: Any) -> Any:
        """Choose the bulk curation report or skip it for a non-superuser."""
        from curation.applog import get_app_log

        try:
            superuser = client.user_is_superuser()
        except Exception:
            superuser = None
        try:
            me = client.get_me() or {}
            who = str(me.get("displayName") or me.get("identifier") or "").strip()
            if superuser is True:
                who_display = who or t("workers.user_fallback")
                self.progress.emit(t("workers.connected_superuser", who=who_display))
                get_app_log().info(t("workers.identity_superuser", who=who_display))
            elif superuser is False:
                who_display = who or t("workers.user_fallback")
                self.progress.emit(t("workers.connected_user", who=who_display))
                get_app_log().info(t("workers.identity_user", who=who_display))
        except Exception:
            pass
        if superuser is False:
            return None  # skip the doomed 403 entirely
        try:
            return client.list_curation_states()
        except Exception:
            return None

    def _apply_bulk_report(
        self, report: list[dict[str, Any]], datasets: list[dict[str, Any]]
    ) -> list[str]:
        """Stamp rows from the one-call CSV report and return its labels."""
        from curation.applog import get_app_log

        labels: list[str] = []
        by_pid = {r["persistent_id"]: r for r in report if r.get("persistent_id")}
        by_title = {r["title"]: r for r in report if r.get("title")}
        for ds in datasets:
            row = by_pid.get(ds.get("persistent_id", "")) or by_title.get(ds.get("title", ""))
            if row:
                ds["curation_label"] = row.get("label", "")
                ds["curation_time"] = row.get("label_time", "")
                ds["curation_assigner"] = row.get("assigner", "")
            else:
                ds["curation_label"] = ""
                ds["curation_time"] = ""
                ds["curation_assigner"] = ""
        for r in report:
            if r.get("label") and r["label"] not in labels:
                labels.append(r["label"])
        self.progress.emit(
            t(
                "workers.curation_report",
                drafts=len(report),
                labels=len(labels),
            )
        )
        self._emit_fraction(phase_fraction(PHASE_LABELS, 1, 1))
        try:
            get_app_log().info(
                t(
                    "workers.curation_report_log",
                    labels=", ".join(t("workers.labels_in_use", labels=lbl) for lbl in labels)
                    or t("common.none_in_parentheses"),
                )
            )
        except Exception:
            pass
        return labels

    def _read_draft_statuses(
        self, client: Any, datasets: list[dict[str, Any]]
    ) -> tuple[list[str], int] | None:
        """Per-draft curationStatus reads. None means cancelled."""
        from curation.client import is_draft_dataset

        def _read_status(
            ds: dict[str, Any],
        ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
            # The refusal (if any) is kept: a curation status this
            # account may not read is an expected answer, and the
            # dashboard says so instead of showing an empty column.
            refusal: dict[str, Any] = {}
            try:
                status = client.get_curation_status(ds.get("persistent_id", ""), refusal=refusal)
            except Exception:
                status = None
            return ds, status or {}, refusal

        # Drafts only — non-drafts have no readable curation status.
        drafts: list[dict[str, Any]] = []
        for ds in datasets:
            if is_draft_dataset(ds):
                drafts.append(ds)
            else:
                ds["curation_label"] = ""
                ds["curation_time"] = ""
                ds["curation_assigner"] = ""
        total = len(drafts)
        if total == 0:
            self.progress.emit(t("workers.no_drafts"))
        with ThreadPoolExecutor(max_workers=_POOL_SIZE) as pool:
            futures = [pool.submit(_read_status, ds) for ds in drafts]
            for done_n, fut in enumerate(as_completed(futures), start=1):
                if self.isInterruptionRequested():
                    for f in futures:
                        f.cancel()
                    return None
                ds, status, refusal = fut.result()
                ds["curation_label"] = status.get("label", "")
                ds["curation_time"] = status.get("time", "")
                ds["curation_assigner"] = status.get("assigner", "")
                if refusal:
                    # Curation state exists only for datasets under
                    # curation, and only for accounts in their
                    # curation scope — record why it is missing.
                    ds["curation_access"] = {
                        "state": "unreadable",
                        "reason": str(refusal.get("code") or "not_under_curation"),
                        "detail": str(refusal.get("detail") or ""),
                        "action": str(refusal.get("action") or ""),
                        "status": int(refusal.get("status") or 0),
                    }
                # `done_n` already counts this future (enumerate start=1);
                # incrementing again made progress exceed `total` and fired
                # the every-10 emit at the wrong counts.
                if done_n % 10 == 0 or done_n == total:
                    self.progress.emit(t("workers.reading_labels", done=done_n, total=total))
                    self._emit_fraction(phase_fraction(PHASE_LABELS, done_n, total))
        return [], total

    def _probe_allowed_labels(
        self, client: Any, datasets: list[dict[str, Any]], labels: list[str]
    ) -> bool:
        """Union the allowed label set. False means cancelled."""
        from curation.client import get_cached_allowed_labels, is_draft_dataset

        # Union with the allowed set (labels can exist that no draft
        # currently carries, and vice versa for legacy values). The set
        # is shared across a first-level collection: a stamped disk
        # slot (one real probe round, first alias use) serves every
        # later session with zero calls; otherwise a single probe round
        # runs here (drafts go first — the endpoint needs
        # PublishDataset permission, which curator tokens typically
        # hold only on datasets under curation; published rows
        # otherwise 403). Sub-collections reuse the top-level entry.
        try:
            ordered = [
                d.get("persistent_id", "")
                for d in datasets
                if d.get("persistent_id") and is_draft_dataset(d)
            ]
            ordered += [
                d.get("persistent_id", "")
                for d in datasets
                if d.get("persistent_id") and d.get("persistent_id") not in ordered
            ]
            was_cached = (
                get_cached_allowed_labels(self._base_url, self._subtree, self._api_token)
                is not None
            )
            if was_cached:
                self.progress.emit(t("workers.using_cached_labels"))
            else:
                self.progress.emit(t("workers.fetching_allowed_labels"))
            if self.isInterruptionRequested():
                return False
            fetched = client.fetch_allowed_labels_shared(self._subtree, ordered, max_attempts=3)
            for label in fetched:
                if label not in labels:
                    labels.append(label)
            # Report the pure probe result (not the union above) so the
            # dashboard stamps the disk slot only for a real round.
            # Empty pid lists never stamp: a zero-dataset crawl must not
            # freeze [] in place before any dataset exists to probe.
            # Rounds where nothing answered (transport/server errors)
            # never stamp either: they retry next session instead of
            # freezing an error [] forever.
            try:
                answered = False
                try:
                    answered = bool(client.last_allowed_probe_answered())
                except Exception:
                    answered = False
                self.allowedProbed.emit(
                    {
                        "labels": list(fetched),
                        "probed": (not was_cached) and bool(ordered) and answered,
                        "collection": self._subtree,
                    }
                )
            except Exception:
                pass
        except Exception:
            pass
        return True

    def _collect_labels(
        self, client: Any, datasets: list[dict[str, Any]], total: int
    ) -> tuple[list[str], int] | None:
        """Curation labels + allowed set. None means cancelled.

        ``total`` is carried in from the locks phase: with a bulk curation
        report the old inline code left it at the dataset count, which is
        what the final "received" line reported.
        """
        self._emit_fraction(phase_fraction(PHASE_LABELS, 0, 0))
        report = self._identity_and_report(client)
        if report is not None:
            labels = self._apply_bulk_report(report, datasets)
        else:
            status_result = self._read_draft_statuses(client, datasets)
            if status_result is None:
                return None
            labels, total = status_result
        if not self._probe_allowed_labels(client, datasets, labels):
            return None
        return labels, total

    def _announce_labels(self, labels: list[str], total: int, in_review_n: int) -> None:
        """Emit the label summary, log lines and the final report lines."""
        from curation.applog import get_app_log

        if labels:
            shown = ", ".join(labels[:5]) + ("…" if len(labels) > 5 else "")
            self.progress.emit(t("workers.curation_labels", labels=shown))
        else:
            self.progress.emit(t("workers.no_curation_labels"))
        try:
            get_app_log().info(
                t(
                    "workers.curation_labels_log",
                    labels=", ".join(t("workers.labels_in_use", labels=lbl) for lbl in labels)
                    or t("common.none_in_parentheses"),
                )
            )
        except Exception:
            pass
        try:
            self.labelsDiscovered.emit(labels)
        except Exception:
            pass
        self.progress.emit(t("workers.received", total=total, in_review=in_review_n))

    def run(self) -> None:
        import traceback

        try:
            from curation.client import DataverseClient

            self.progress.emit(t("workers.connecting", base_url=self._base_url))
            client = DataverseClient(self._base_url, self._api_token)
            _require_valid_api_token(client)
            datasets = self._discover(client)
            if self.isInterruptionRequested():
                self.cancelled.emit()
                return
            # Dashboard enrichment never clobbers the locks stage's
            # "In Review" state; it only patches sums and depositor.
            if not self._enrich(client, datasets):
                self.cancelled.emit()
                return
            if self.isInterruptionRequested():
                self.cancelled.emit()
                return
            in_review_n = self._probe_locks(client, datasets)
            if in_review_n is None:
                self.cancelled.emit()
                return
            labels_result = self._collect_labels(client, datasets, len(datasets))
            if labels_result is None:
                self.cancelled.emit()
                return
            labels, total = labels_result
            self._announce_labels(labels, total, in_review_n)
            self.finished.emit(datasets)
        except Exception as exc:
            if self.isInterruptionRequested():
                self.cancelled.emit()
                return
            self.error.emit(f"{exc}\n\n{traceback.format_exc()}")


class DownloadPreflightWorker(QThread):
    """Fetch everything the Download decision needs, off the GUI thread.

    The Download button used to call ``inventory()``, ``verify()``,
    ``get_guestbook()`` and ``get_current_user()`` synchronously, freezing
    the window on a slow instance. This worker does those reads (and the
    local missing-files/verify work) in the background and hands a plain
    dict back; the approval dialog and its decisions stay on the GUI thread.
    """

    # {"inventory", "quote", "missing", "fully_staged", "problems",
    #  "warnings", "guestbook", "account"}
    finished = Signal(object)
    error = Signal(str)

    def __init__(
        self,
        manager: Any,
        client: Any,
        persistent_id: str,
        guestbook_id: Any = None,
        guestbook: dict[str, Any] | None = None,
        account: dict[str, Any] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        register_worker(self)
        self._manager = manager
        self._client = client
        self._pid = persistent_id
        self._guestbook_id = guestbook_id
        self._guestbook = guestbook
        self._account = account or {}

    def run(self) -> None:
        import traceback

        from curation.download_manager import DownloadManager

        try:
            inventory = self._manager.inventory(self._pid)
            quote = DownloadManager.quote_from(inventory, self._pid)
            missing = self._manager.missing_files(self._pid, inventory)
            fully_staged = bool(inventory) and not missing
            problems: list[str] = []
            warnings: list[str] = []
            if fully_staged:
                # verify() hashes every staged file; never on the GUI thread.
                _ok, problems, warnings = self._manager.verify(self._pid, inventory=inventory)
            guestbook = self._guestbook
            account = self._account
            if not (isinstance(guestbook, dict) and guestbook.get("id")) and self._guestbook_id:
                guestbook = self._client.get_guestbook(self._guestbook_id) or None
                if not account:
                    account = self._client.get_current_user()
            self.finished.emit(
                {
                    "inventory": inventory,
                    "quote": quote,
                    "missing": missing,
                    "fully_staged": fully_staged,
                    "problems": problems,
                    "warnings": warnings,
                    "guestbook": guestbook,
                    "account": account,
                }
            )
        except Exception as exc:
            self.error.emit(f"{exc}\n\n{traceback.format_exc()}")


class DownloadWorker(QThread):
    progress = Signal(int)
    finished = Signal(Path)
    error = Signal(str)
    # Emitted when the curator cancels (or cancel wins a race at the tail
    # of a run) — the UI resets via _on_download_cancelled, never a dialog.
    cancelled = Signal()
    # Overall download fraction (0..1) for a progress ring. The denominator
    # is the quote total (the size the curator approved, known up front);
    # the numerator is a run-wide cumulative byte count across the bundle
    # and the originals (aggregated in DownloadManager), so the ring is
    # determinate, monotonic, and clamped to [0, 1]. The closing 1.0 emit
    # below marks completion. A None target (unknown size) leaves the ring
    # indeterminate.
    progressFraction = Signal(float)
    # Post-download checksum verification, run on this worker (never the GUI
    # thread): (ok, problems, warnings). Emitted before `finished`, while the
    # worker is still alive; the UI deletes the worker on `finished`.
    verified = Signal(bool, list, list)

    def __init__(
        self,
        client: DataverseClient,
        workspace: Path,
        persistent_id: str,
        parent: QWidget | None = None,
        guestbook_response: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(parent)
        register_worker(self)
        self._client = client
        self._workspace = workspace
        self._pid = persistent_id
        self._cancel_requested = False
        self._guestbook_response = guestbook_response

    def cancel(self) -> None:
        """Stop the run at the next stream chunk.

        Sets a Python-side flag (works before the thread starts) *and*
        the QThread interruption flag (works mid-run).
        """
        self._cancel_requested = True
        self.requestInterruption()

    def _stop_requested(self) -> bool:
        return self._cancel_requested or self.isInterruptionRequested()

    def run(self) -> None:  # noqa: C901 - one worker run with post-download verify
        import traceback

        from curation.client import DownloadCancelled
        from curation.download_manager import DownloadManager

        try:
            mgr = DownloadManager(self._client, self._workspace)
            if self._stop_requested():
                self.cancelled.emit()
                return
            # The approved quote total makes the ring determinate. `n` is a
            # run-wide cumulative byte count (bundle + originals), aggregated
            # by the download manager, so it never runs backwards across
            # streams; the fraction is clamped and ends at the emit(1.0) below.
            try:
                quote = mgr.quote(self._pid)
                total_bytes = int(quote.total_size_bytes or 0)
            except Exception:
                total_bytes = 0

            def _on_bytes(n: int) -> None:
                try:
                    self.progress.emit(n)
                except Exception:
                    pass
                try:
                    if total_bytes > 0:
                        frac = max(0.0, min(1.0, n / total_bytes))
                        self.progressFraction.emit(frac)
                except Exception:
                    pass

            staged = mgr.approve_and_download(
                self._pid,
                progress=_on_bytes,
                is_cancelled=self._stop_requested,
                guestbook_response=self._guestbook_response,
            )
            if self._stop_requested():
                self.cancelled.emit()
                return
            try:
                self.progressFraction.emit(1.0)
            except Exception:
                pass
            # Verify the staged files against the inventory checksums on this
            # worker thread, before `finished`: the UI drops a `finished`
            # worker (deleteLater), so a later verify could run on a deleted
            # thread and its result would never reach the curator. The
            # inventory is served from the short-lived cache, so this usually
            # costs no network call.
            ok: bool = True
            problems: list[str] = []
            warnings: list[str] = []
            try:
                ok, problems, warnings = mgr.verify(self._pid)
            except Exception as exc:
                ok = False
                problems = [t("detail.download.verify_failed", exc=exc)]
            try:
                self.verified.emit(ok, list(problems), list(warnings))
            except Exception:
                pass
            self.finished.emit(staged)
        except DownloadCancelled:
            self.cancelled.emit()
        except Exception as exc:
            if self._stop_requested():
                self.cancelled.emit()
                return
            self.error.emit(f"{exc}\n\n{traceback.format_exc()}")


class CheckWorker(QThread):
    finished = Signal(object)
    error = Signal(str)
    progress = Signal(str)
    # Emitted when the curator cancels a running check pass. The UI
    # resets through _on_checks_cancelled: no report, no dialog.
    cancelled = Signal()
    # Overall check fraction (0..1) for a progress ring.
    progressFraction = Signal(float)

    def __init__(
        self,
        dataset_dir: Path,
        persistent_id: str,
        label: str,
        inventory: list[dict[str, Any]] | None = None,
        metadata: dict[str, Any] | None = None,
        client: DataverseClient | None = None,
        ruleset: dict[str, Any] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        register_worker(self)
        self._dataset_dir = dataset_dir
        self._pid = persistent_id
        self._label = label
        self._inventory = inventory
        self._metadata = metadata
        # Optional Dataverse client (dv-tfy): used to fetch per-file DDI
        # variable metadata for the coverage check. Never required.
        self._client = client
        # Optional ruleset (dv-81q): a dataset-level check honours its
        # README section rules. None falls back to the built-in defaults.
        self._ruleset = ruleset
        self._cancel_requested = False

    def cancel(self) -> None:
        """Stop the run at the next check boundary.

        Sets a Python-side flag (works before the thread starts) *and*
        the QThread interruption flag (works mid-run).
        """
        self._cancel_requested = True
        self.requestInterruption()

    def _stop_requested(self) -> bool:
        return self._cancel_requested or self.isInterruptionRequested()

    def run(self) -> None:  # noqa: C901 - grandfathered; complexity burns down as dv-hcg decomposition lands
        import os
        import traceback

        try:
            from engine.runner import run_report

            def _cb(msg: str) -> None:
                self.progress.emit(msg)

            def _frac(done: int, total: int) -> None:
                try:
                    if total > 0:
                        self.progressFraction.emit(max(0.0, min(1.0, done / total)))
                except Exception:
                    pass

            workers = max(1, min(8, (os.cpu_count() or 4)))
            # Variable metadata for tabular files (dv-tfy): best-effort DDI
            # fetch, capped so a large deposit never stalls the check pass.
            variable_metadata: dict[str, Any] | None = None
            if self._client is not None and isinstance(self._inventory, list):
                variable_metadata = {}
                tabular = [
                    e
                    for e in self._inventory
                    if isinstance(e, dict) and e.get("tabular") and e.get("id")
                ][:50]
                for entry in tabular:
                    if self._stop_requested():
                        break
                    try:
                        meta = self._client.get_variable_metadata(str(entry["id"]))
                    except Exception:
                        meta = None
                    if meta:
                        variable_metadata[str(entry.get("path") or entry.get("label") or "")] = meta
            report = run_report(
                self._dataset_dir,
                persistent_id=self._pid,
                label=self._label,
                progress_callback=_cb,
                progress_fraction=_frac,
                max_workers=workers,
                is_cancelled=self._stop_requested,
                inventory=self._inventory,
                metadata=self._metadata,
                variable_metadata=variable_metadata,
                ruleset=self._ruleset,
            )
            if self._stop_requested():
                self.cancelled.emit()
                return
            try:
                self.progressFraction.emit(1.0)
            except Exception:
                pass
            self.finished.emit(report)
        except Exception as exc:
            if self._stop_requested():
                self.cancelled.emit()
                return
            self.error.emit(f"{exc}\n\n{traceback.format_exc()}")


class BulkCheckWorker(QThread):
    """Run the engine over the staged files of many datasets, one at a time.

    The detail view checks one dataset; the queue wants the same report
    written for each visible row, so opening a dataset paints results
    without a re-run. Strictly sequential and never touches the network:
    non-staged pids are counted as skipped, and a failed dataset never
    stops the batch. Reads no inventory or metadata (both are
    per-dataset caches); the file checks run as-is.
    """

    # Human line for the status pill: "Bulk checks: 3 of 12 — <title>".
    progress = Signal(str)
    progressFraction = Signal(float)
    # {"completed": n, "skipped": n, "failed": n, "total": m}
    finished = Signal(object)
    cancelled = Signal()
    error = Signal(str)

    def __init__(
        self,
        jobs: list[tuple[Any, Any]],
        workspace: Path | str,
        parent: QWidget | None = None,
    ) -> None:
        """jobs: list of (persistent_id, title) in paint order."""
        super().__init__(parent)
        register_worker(self)
        self._jobs = [(str(pid), str(title)) for pid, title in jobs]
        self._workspace = Path(workspace)
        self._cancel_requested = False

    def cancel(self) -> None:
        """Stop after the current dataset finishes (engine checks finish first)."""
        self._cancel_requested = True
        self.requestInterruption()

    def _stop_requested(self) -> bool:
        return self._cancel_requested or self.isInterruptionRequested()

    def run(self) -> None:
        import traceback

        try:
            from curation.download_manager import DownloadManager
            from engine.runner import run_report

            dl = DownloadManager(None, self._workspace)
            summary = {"completed": 0, "skipped": 0, "failed": 0, "total": len(self._jobs)}
            for index, (pid, title) in enumerate(self._jobs):
                if self._stop_requested():
                    self.cancelled.emit()
                    return
                try:
                    files_dir = dl.files_dir(pid)
                except Exception:
                    files_dir = None
                if files_dir is None or not files_dir.is_dir():
                    summary["skipped"] += 1
                else:
                    self.progress.emit(
                        t(
                            "workers.bulk_checks.progress",
                            current=index + 1,
                            total=len(self._jobs),
                            title=title,
                        )
                    )
                    try:
                        report = run_report(
                            files_dir,
                            persistent_id=pid,
                            label=title,
                            max_workers=2,
                            is_cancelled=self._stop_requested,
                        )
                        if self._stop_requested():
                            self.cancelled.emit()
                            return
                        try:
                            # Atomic write in run_report land; same contract as the
                            # detail view's auto-cache (checks-report.json).
                            report.save(dl.dataset_dir(pid) / "checks-report.json")
                        except Exception:
                            pass
                        summary["completed"] += 1
                    except Exception:
                        summary["failed"] += 1
                try:
                    self.progressFraction.emit((index + 1) / len(self._jobs))
                except Exception:
                    pass
            self.finished.emit(summary)
        except Exception as exc:
            if self._stop_requested():
                self.cancelled.emit()
                return
            self.error.emit(f"{exc}\n\n{traceback.format_exc()}")


class MetadataBlocksWorker(QThread):
    """Fetch the instance's metadata-field catalog (metadatablocks API)."""

    finished = Signal(list)
    error = Signal(str)

    def __init__(
        self,
        base_url: str,
        api_token: str,
        workspace: Path,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        register_worker(self)
        self._base_url = base_url
        self._api_token = api_token
        self._workspace = workspace

    def run(self) -> None:
        import traceback

        try:
            from curation.client import (
                DataverseClient,
                read_metadata_fields_cache,
                write_metadata_fields_cache,
            )

            try:
                cached = read_metadata_fields_cache(self._workspace, self._base_url)
            except Exception:
                cached = None
            if cached is not None:
                # A successful empty catalog is a valid fresh cache hit; only
                # None means unknown/stale. Fetch failures raise below.
                self.finished.emit(cached)
                return
            client = DataverseClient(self._base_url, self._api_token)
            fields = client.fetch_metadata_field_catalog()
            if self.isInterruptionRequested():
                return
            try:
                write_metadata_fields_cache(self._workspace, self._base_url, fields)
            except Exception:
                pass
            self.finished.emit(fields or [])
        except Exception as exc:
            if self.isInterruptionRequested():
                return
            self.error.emit(f"{exc}\n\n{traceback.format_exc()}")


class MetadataWorker(QThread):
    finished = Signal(dict, list, dict, dict, dict)
    error = Signal(str)

    def __init__(
        self,
        base_url: str,
        api_token: str,
        persistent_id: str,
        parent: QWidget | None = None,
        collection: str = "",
        draft_hint: bool | None = None,
    ) -> None:
        super().__init__(parent)
        register_worker(self)
        self._base_url = base_url
        self._api_token = api_token
        self._pid = persistent_id
        self._collection = collection or ""
        # What the search payload already told us: False means the dataset
        # is not under curation, so the curation status, the label history
        # and the version comparison cannot exist — those calls are skipped
        # instead of being sent to be refused. None = unknown, fetch them.
        self._draft_hint = draft_hint

    def _fetch_names(self) -> list[str]:
        """Return the reads this dataset needs.

        Curation state, label history and the version comparison exist
        only for datasets under curation. When the queue row says this
        dataset has no draft, those reads are skipped instead of being
        sent to be refused.
        """
        names = [
            "metadata",
            "inventory",
            "curation",
            "version_diff",
            "versions",
            "history",
            "allowed",
            "in_review",
        ]
        if self._draft_hint is False:
            return [n for n in names if n not in ("curation", "version_diff", "history")]
        return names

    @staticmethod
    def _record_refusal(
        name: str,
        exc: BaseException,
        refusals: dict[str, Any],
        refusals_lock: threading.Lock,
    ) -> None:
        """Remember why a detail read failed, for the view's copy.

        Failures carrying a refusal code (a documented, classified refusal)
        keep it; anything else (500, transport) is recorded as not readable
        so a failed probe never passes for a confirmed negative answer.
        """
        try:
            code = str(getattr(exc, "refusal_code", "") or "") or "not_readable"
            detail = str(getattr(exc, "refusal_detail", "") or "") or str(exc)
            with refusals_lock:
                refusals[name] = {
                    "state": "unreadable",
                    "reason": code,
                    "detail": detail,
                    "action": str(getattr(exc, "refusal_action", "") or ""),
                    "status": int(getattr(getattr(exc, "response", None), "status_code", 0) or 0),
                }
        except Exception:
            pass

    def _fetch_one(
        self,
        client: Any,
        name: str,
        refusals: dict[str, Any],
        refusals_lock: threading.Lock,
    ) -> tuple[str, Any]:
        """One detail read, preserving the refusal code on expected denials."""
        try:
            if name == "metadata":
                return ("metadata", client.get_dataset_metadata(self._pid))
            if name == "inventory":
                return ("inventory", client.get_file_inventory(self._pid))
            if name == "curation":
                refusal: dict[str, Any] = {}
                status = client.get_curation_status(self._pid, refusal=refusal)
                if refusal:
                    with refusals_lock:
                        refusals["curation"] = refusal
                return ("curation", status or {})
            if name == "version_diff":
                return ("version_diff", client.compare_versions(self._pid) or {})
            if name == "versions":
                return ("versions", client.list_versions(self._pid))
            if name == "history":
                return ("history", client.get_curation_history(self._pid))
            if name == "allowed":
                # Shared top-level cache: zero calls on hit, else one
                # call for this dataset (its collection's list is the
                # top-level list). No per-open probing.
                return (
                    "allowed",
                    client.fetch_allowed_labels_shared(
                        self._collection, [self._pid], max_attempts=1
                    ),
                )
            if name == "in_review":
                # On failure this raises into the shared handler, which records
                # the reason and yields None: "unknown", never a silent False.
                return ("in_review", bool(client.dataset_in_review(self._pid)))
        except Exception as exc:
            # Keep the refusal code: "this account may not read the
            # draft" is an expected answer, not a broken read.
            self._record_refusal(name, exc, refusals, refusals_lock)
            return (name, None)
        return (name, None)

    def _fanout(
        self, client: Any, refusals: dict[str, Any], refusals_lock: threading.Lock
    ) -> dict[str, Any] | None:
        """Run the independent detail reads. None means cancelled."""
        results: dict[str, Any] = {}
        names = self._fetch_names()
        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = {
                pool.submit(self._fetch_one, client, n, refusals, refusals_lock): n for n in names
            }
            for fut in as_completed(futures):
                if self.isInterruptionRequested():
                    for f in futures:
                        f.cancel()
                    return None
                try:
                    key, value = fut.result()
                except Exception:
                    continue
                results[key] = value
        return results

    @staticmethod
    def _normalise_results(results: dict[str, Any]) -> dict[str, Any]:
        """Coerce every fan-out payload to the shape the view expects."""
        metadata = results.get("metadata") or {}
        if not isinstance(metadata, dict):
            metadata = {}
        inventory = results.get("inventory")
        inventory_failed = False
        if not isinstance(inventory, list):
            inventory = []
            inventory_failed = True
        # No live ingest-status call: the API has no ingestStatus
        # endpoint (the dataset file-list payload already carries
        # ingestStatus/ingestErrorMessage, parsed into the inventory
        # rows at ingest time). The old best-effort call here hit a
        # nonexistent endpoint and 404ed once per tabular file.
        curation = results.get("curation")
        if not isinstance(curation, dict):
            curation = {}
        version_diff = results.get("version_diff")
        if not isinstance(version_diff, dict):
            version_diff = {}
        versions = results.get("versions")
        if not isinstance(versions, list):
            versions = []
        history = results.get("history")
        if not isinstance(history, list):
            history = []
        allowed = results.get("allowed")
        if not isinstance(allowed, list):
            allowed = []
        if isinstance(curation, dict):
            curation["history"] = history
            curation["allowed"] = allowed
        in_review = results.get("in_review")
        return {
            "metadata": metadata,
            "inventory": inventory,
            "inventory_failed": inventory_failed,
            "curation": curation,
            "version_diff": version_diff,
            "versions": versions,
            # None means the lock probe failed (see refusals["in_review"]) —
            # an unknown must never collapse into a confident "not in review".
            "in_review": None if in_review is None else bool(in_review),
        }

    def _load_extras(
        self,
        client: Any,
        metadata: dict[str, Any],
        versions: list[Any],
        in_review: bool | None,
        inventory_failed: bool,
        refusals: dict[str, Any],
    ) -> dict[str, Any]:
        """Follow-up reads: timestamps, inbox cache, guestbook, account.

        ``in_review=None`` means the lock probe failed (the reason is in
        ``refusals["in_review"]``); it is passed through, not coerced to False.
        """
        import time as _time

        try:
            numeric_id = metadata.get("id")
        except Exception:
            numeric_id = None
        try:
            timestamps = client.get_timestamps(self._pid, numeric_id=numeric_id)
        except Exception:
            timestamps = {}
        try:
            cache_key = _inbox_key(self._base_url, self._pid, self._api_token)
            with _inbox_lock:
                cached = _inbox_cache.get(cache_key)
            if cached is not None and _time.monotonic() - cached[0] < _INBOX_TTL_S:
                review_submissions = cached[1]
            else:
                review_submissions = client.find_review_submissions(self._pid)
                with _inbox_lock:
                    _inbox_cache[cache_key] = (_time.monotonic(), review_submissions)
        except Exception:
            review_submissions = []
        # The dataset record names its guestbook, if any. Fetch the
        # definition now so the download window can render its fields
        # before the curator clicks Download (one small extra call).
        guestbook = None
        account: dict[str, Any] = {}
        try:
            guestbook_id = metadata.get("guestbookId")
            if guestbook_id:
                guestbook = client.get_guestbook(guestbook_id) or None
                # Prefill the window with the curator's account details;
                # Dataverse still requires any field the account lacks
                # (e.g. Position) to be filled in.
                account = client.get_current_user()
        except Exception:
            guestbook = None
        return {
            "versions": versions,
            "timestamps": timestamps if isinstance(timestamps, dict) else {},
            "review_submissions": review_submissions
            if isinstance(review_submissions, list)
            else [],
            "in_review": in_review,
            "inventory_failed": inventory_failed,
            "guestbook": guestbook,
            "account": account,
            "refusals": refusals,
        }

    def run(self) -> None:
        import traceback

        try:
            from curation.client import DataverseClient

            client = DataverseClient(self._base_url, self._api_token)
            _require_valid_api_token(client)
            # Parallel independent fetches (was serial sum of 8x RTT).
            refusals: dict[str, Any] = {}
            refusals_lock = threading.Lock()
            results = self._fanout(client, refusals, refusals_lock)
            if results is None:
                return
            normalised = self._normalise_results(results)
            metadata = normalised["metadata"]
            inventory = normalised["inventory"]
            curation = normalised["curation"]
            version_diff = normalised["version_diff"]
            extra = self._load_extras(
                client,
                metadata,
                normalised["versions"],
                normalised["in_review"],
                normalised["inventory_failed"],
                refusals,
            )
            self.finished.emit(metadata, inventory, curation, version_diff, extra)
        except Exception as exc:
            self.error.emit(f"{exc}\n\n{traceback.format_exc()}")
