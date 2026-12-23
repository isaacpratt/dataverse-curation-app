"""Progressive dashboard population (dv-wqyc).

A stub Dataverse client blocks after the first Search page; the dashboard
table must already paint that page's rows while the crawl is still running,
not only after discovery + enrichment + locks + labels all finish. Each
test here fails on the pre-fix dashboard (rows appear only at ``finished``).
"""

from __future__ import annotations

import re
import threading
from typing import Any

from PySide6.QtCore import Qt

from ui.tests._queue import row_count

STATUS_RE = re.compile(r"^https?://\S+: \d+/\d+ datasets shown$")
PID_A = "doi:10.5072/FK2/A"
PID_B = "doi:10.5072/FK2/B"
PID_C = "doi:10.5072/FK2/C"


def _row(pid: str, title: str) -> dict[str, Any]:
    return {
        "persistent_id": pid,
        "title": title,
        "state": "DRAFT",
        "has_draft": True,
        "contact": "Contact",
        "depositor": "Depositor",
        "date_created": "2026-01-01",
        "date_published": "",
        "collection": "demo",
        "publication_statuses": [],
        "file_count": 1,
        "total_size_bytes": None,
        "files": [],
    }


class _StubClient:
    """Gated client: page 1 lands, then the crawl blocks until released."""

    def __init__(self, shared: dict[str, Any]) -> None:
        self._shared = shared

    def check_api_token(self) -> tuple[str, int, str]:
        return ("valid", 200, "")

    def list_draft_datasets(
        self,
        subtree: str = "",
        progress: Any = None,
        is_cancelled: Any = None,
        page_rows: Any = None,
    ) -> list[dict[str, Any]]:
        shared = self._shared
        page1 = [dict(r) for r in shared["page1"]]
        if page_rows is not None:
            page_rows([dict(r) for r in page1])
        if progress is not None:
            progress(1, 2, len(page1))
        shared["page1_done"].set()
        while not shared["release_page2"].wait(0.01):
            if is_cancelled is not None and is_cancelled():
                return page1
        if shared.get("fail_page2"):
            raise RuntimeError("boom on page 2")
        page2 = [dict(r) for r in shared["page2"]]
        if page_rows is not None:
            page_rows([dict(r) for r in page2])
        if progress is not None:
            progress(2, 2, len(shared["final_rows"]))
        return [dict(r) for r in shared["final_rows"]]

    def enrich_datasets_with_inventory(
        self,
        datasets: list[dict[str, Any]],
        max_rows: int | None = None,
        max_workers: int | None = None,
        progress: Any = None,
        is_cancelled: Any = None,
    ) -> dict[str, int]:
        shared = self._shared
        if shared.get("enrich_gate") is not None and datasets:
            first = datasets[0]
            first["total_size_bytes"] = 111
            first["size_enriched"] = True
            first["depositor"] = "Enriched Depositor"
            if progress is not None:
                progress(len(datasets), len(datasets))
            shared["enrich_blocked"].set()
            while not shared["enrich_gate"].wait(0.01):
                if is_cancelled is not None and is_cancelled():
                    break
        for ds in datasets:
            if not ds.get("size_enriched"):
                ds["total_size_bytes"] = 222
                ds["size_enriched"] = True
        if progress is not None:
            progress(len(datasets), len(datasets))
        return {"attempted": len(datasets), "enriched": len(datasets), "pending": 0}

    def dataset_in_review(self, pid: str) -> bool:
        return False

    def user_is_superuser(self) -> bool:
        return False

    def get_me(self) -> dict[str, str]:
        return {"displayName": "Curator"}

    def get_curation_status(self, pid: str, refusal: Any = None) -> dict[str, str]:
        return {"label": "Approve", "time": "2026-01-01", "assigner": "a"}

    def fetch_allowed_labels_shared(
        self, subtree: str, ordered: Any, max_attempts: int = 3
    ) -> list[str]:
        return ["Approve"]

    def last_allowed_probe_answered(self) -> bool:
        return True


def _shared() -> dict[str, Any]:
    return {
        "page1": [_row(PID_A, "Zulu"), _row(PID_B, "Alpha")],
        "page2": [_row(PID_C, "Mike")],
        "final_rows": [_row(PID_A, "Zulu"), _row(PID_B, "Alpha"), _row(PID_C, "Mike")],
        "page1_done": threading.Event(),
        "release_page2": threading.Event(),
        "enrich_gate": None,
        "enrich_blocked": threading.Event(),
        "fail_page2": False,
        "warnings": [],
        "upsert_calls": 0,
        "upsert_changed": 0,
        "apply_calls": 0,
        "paint_calls": 0,
    }


class _Env:
    def __init__(self, dash: Any, shared: dict[str, Any]) -> None:
        self.dash = dash
        self.shared = shared


def _make_env(tmp_path: Any, monkeypatch: Any) -> _Env:
    import ui.dialogs as dialogs_module
    from curation.config import Config
    from ui.dashboard import DashboardView

    shared = _shared()
    monkeypatch.setattr("curation.client.DataverseClient", lambda base, token: _StubClient(shared))
    monkeypatch.setattr(
        dialogs_module,
        "show_warning",
        lambda parent, title, text, details="", retry=None: shared["warnings"].append(
            (title, text, details)
        ),
    )
    cfg = Config()
    cfg.dataverse.base_url = "https://example.invalid"
    cfg.dataverse.collection = ""
    cfg.dataverse.api_token = "tok"
    cfg.app.workspace = tmp_path
    dash = DashboardView(cfg)
    # Record each streaming-paint stage so a timed-out wait reports which
    # link in the chain stalled instead of only "no rows after 15 s".
    old_upsert = dash._upsert_discovered_rows
    old_apply = dash._apply_filter
    old_paint = dash._paint_rows_virtual

    def _upsert(rows: list[dict[str, Any]]) -> bool:
        shared["upsert_calls"] = int(shared.get("upsert_calls", 0)) + 1
        changed = old_upsert(rows)
        if changed:
            shared["upsert_changed"] = int(shared.get("upsert_changed", 0)) + 1
        return changed

    def _apply() -> None:
        shared["apply_calls"] = int(shared.get("apply_calls", 0)) + 1
        old_apply()

    def _paint(rows: list[dict[str, Any]]) -> None:
        shared["paint_calls"] = int(shared.get("paint_calls", 0)) + 1
        old_paint(rows)

    dash._upsert_discovered_rows = _upsert  # type: ignore[method-assign]
    dash._apply_filter = _apply  # type: ignore[method-assign]
    dash._paint_rows_virtual = _paint  # type: ignore[assignment]
    return _Env(dash, shared)


def _painted_pids(dash: Any) -> list[str]:
    model = dash._table.model() if hasattr(dash._table, "set_rows") else None
    if model is not None:
        pids = []
        for i in range(model.rowCount()):
            row = model.row_at(i)
            pids.append(str(row.get("persistent_id") or "") if row else "")
        return pids
    return [str(d.get("persistent_id") or "") for d in getattr(dash, "_datasets", [])]


def _release_page2(env: _Env) -> None:
    env.shared["release_page2"].set()


def _release_all(env: _Env) -> None:
    env.shared["release_page2"].set()
    gate = env.shared.get("enrich_gate")
    if gate is not None:
        gate.set()


def _wait_worker_done(env: _Env, qtbot: Any) -> None:
    qtbot.waitUntil(lambda: env.dash._worker is None, timeout=15000)


def _cleanup(env: _Env, qapp: Any) -> None:
    _release_all(env)
    try:
        env.dash.stop()
    except Exception:
        pass
    env.dash.deleteLater()
    qapp.processEvents()


def _wait_for(
    qtbot: Any,
    dash: Any,
    shared: dict[str, Any],
    predicate: Any,
    what: str,
    *,
    timeout: int = 15000,
) -> None:
    """Spin the Qt event loop until ``predicate`` holds, or report the stall."""
    import time

    from PySide6.QtCore import QEventLoop, QThread, QTimer

    iterations = 0
    start = time.monotonic()
    timer = dash._stream_timer
    timeline: list[str] = []

    def _sample(tag: str) -> str:
        return (
            f"{tag}@{int((time.monotonic() - start) * 1000)}ms:"
            f"rows={row_count(dash)},all={len(dash._all_datasets)},"
            f"pend={len(dash._pending_discovered)},act={timer.isActive()},"
            f"rem={timer.remainingTime()},int={timer.interval()}"
        )

    while not predicate():
        if (time.monotonic() - start) * 1000.0 >= timeout:
            break
        iterations += 1
        w0 = time.monotonic()
        qtbot.wait(10)
        if iterations <= 12 or iterations % 50 == 0:
            timeline.append(_sample(f"#{iterations}(wait={int((time.monotonic() - w0) * 1000)}ms)"))
    if predicate():
        return
    before = _sample("before-probe")
    # At the moment of failure, does a brand-new timer on this thread fire?
    probe_hits: list[int] = []
    probe = QTimer()
    probe.setSingleShot(True)
    probe.setInterval(50)
    probe.timeout.connect(lambda: probe_hits.append(1))
    loop = QEventLoop()
    probe.timeout.connect(loop.quit)
    guard = QTimer()
    guard.setSingleShot(True)
    guard.setInterval(3000)
    guard.timeout.connect(loop.quit)
    p0 = time.monotonic()
    probe.start()
    guard.start()
    loop.exec()
    probe_ms = int((time.monotonic() - p0) * 1000)
    after = _sample(f"after-probe({probe_ms}ms)")
    raise AssertionError(
        f"{what} timed out ({timeout} ms, {iterations} waits): {before} | {after} | "
        f"probe_timer_fired={bool(probe_hits)} "
        f"timer_on_this_thread={timer.thread() is QThread.currentThread()} "
        f"upsert={shared.get('upsert_calls')}/{shared.get('upsert_changed')} "
        f"apply={shared.get('apply_calls')} paint={shared.get('paint_calls')} "
        f"worker_alive={dash._worker is not None and dash._worker.isRunning()} "
        f"warnings={shared.get('warnings')!r} | timeline={timeline}"
    )


def _wait_rows(dash: Any, shared: dict[str, Any], qtbot: Any, count: int) -> None:
    _wait_for(qtbot, dash, shared, lambda: row_count(dash) >= count, f"painted rows >= {count}")


def test_first_page_paints_before_crawl_finishes(qapp, qtbot, tmp_path, monkeypatch):
    env = _make_env(tmp_path, monkeypatch)
    dash = env.dash
    dash.show()
    qapp.processEvents()
    dash.reload()
    try:
        assert env.shared["page1_done"].wait(15.0), "stub never delivered page 1"
        _wait_rows(dash, env.shared, qtbot, 2)
        pids = _painted_pids(dash)
        assert set(pids) == {PID_A, PID_B}, pids
        # The crawl is still blocked in discovery: nothing has finished.
        assert dash._worker is not None
        assert dash._worker.isRunning()
        assert dash._crawled is False
        # Metrics stay in their pre-crawl named state until _crawled.
        assert dash._metric_value_labels[0].text().startswith("Checking")
    finally:
        _release_all(env)
        _wait_worker_done(env, qtbot)
        _cleanup(env, qapp)


def test_progressive_union_dedupes_and_never_loses_rows(qapp, qtbot, tmp_path, monkeypatch):
    env = _make_env(tmp_path, monkeypatch)
    dash = env.dash
    # Page 2 carries a draft shadow of B (same pid, newer title).
    env.shared["page2"] = [_row(PID_B, "Alpha Updated"), _row(PID_C, "Mike")]
    env.shared["final_rows"] = [
        _row(PID_A, "Zulu"),
        _row(PID_B, "Alpha Updated"),
        _row(PID_C, "Mike"),
    ]
    shadow_gate = threading.Event()
    env.shared["enrich_gate"] = shadow_gate
    dash.show()
    qapp.processEvents()
    dash.reload()
    try:
        _wait_rows(dash, env.shared, qtbot, 2)
        before = set(_painted_pids(dash))
        assert before == {PID_A, PID_B}
        _release_page2(env)  # enrichment gate stays shut: still crawling
        _wait_rows(dash, env.shared, qtbot, 3)
        after = _painted_pids(dash)
        assert set(after) == {PID_A, PID_B, PID_C}, after
        assert len(after) == len(set(after)), f"duplicate pids painted: {after}"
        assert before <= set(after), "rows disappeared between batches"
        titles = {str(d.get("persistent_id")): d.get("title") for d in dash._all_datasets}
        assert titles[PID_B] == "Alpha Updated"
    finally:
        _release_all(env)
        _wait_worker_done(env, qtbot)
        _cleanup(env, qapp)


def test_enrichment_lands_in_place_without_blanking(qapp, qtbot, tmp_path, monkeypatch):
    env = _make_env(tmp_path, monkeypatch)
    dash = env.dash
    enrich_gate = threading.Event()
    env.shared["enrich_gate"] = enrich_gate
    dash.show()
    qapp.processEvents()
    dash.reload()
    try:
        _wait_rows(dash, env.shared, qtbot, 2)
        _release_page2(env)  # enrichment gate stays shut: blocks mid-enrichment
        assert env.shared["enrich_blocked"].wait(15.0), "stub never blocked in enrichment"

        # The enrichment batch for A lands while the rest is still pending.
        def _enriched_visible() -> bool:
            for ds in dash._all_datasets:
                if ds.get("persistent_id") == PID_A:
                    return bool(ds.get("total_size_bytes") == 111)
            return False

        _wait_for(qtbot, dash, env.shared, _enriched_visible, "enriched row visible")
        assert dash._worker is not None
        assert dash._worker.isRunning()
        assert row_count(dash) >= 2, "enrichment must not blank the painted rows"
        assert set(_painted_pids(dash)) >= {PID_A, PID_B}
    finally:
        _release_all(env)
        _wait_worker_done(env, qtbot)
        _cleanup(env, qapp)


def test_final_reconciliation_and_save_after_paint(qapp, qtbot, tmp_path, monkeypatch):
    import ui.dashboard as dash_module

    env = _make_env(tmp_path, monkeypatch)
    dash = env.dash
    save_marks: list[int] = []

    def _record_save(workspace: Any, key: Any, datasets: Any, labels: Any) -> None:
        save_marks.append(row_count(dash))

    monkeypatch.setattr(dash_module, "save_dashboard_cache", _record_save)
    dash.show()
    qapp.processEvents()
    dash.reload()
    try:
        _wait_rows(dash, env.shared, qtbot, 2)
        # Sort + selection + filter engaged mid-crawl must survive the finish.
        title_col = [
            k for k, _h, _v in __import__("ui.dashboard", fromlist=["COLUMNS"]).COLUMNS
        ].index("title")
        dash._table.sortItems(title_col, Qt.SortOrder.AscendingOrder)
        qapp.processEvents()
        a_row = _painted_pids(dash).index(PID_A)
        dash._table.selectRow(a_row)
        dash._filter_edit.setText("Zulu")
        dash._apply_filter()
        qapp.processEvents()
        assert _painted_pids(dash) == [PID_A]
        _release_all(env)
        _wait_worker_done(env, qtbot)
        qapp.processEvents()
        assert dash._crawled is True
        assert len(dash._all_datasets) == 3
        pids = [str(d.get("persistent_id") or "") for d in dash._all_datasets]
        assert sorted(pids) == sorted([PID_A, PID_B, PID_C])
        assert len(pids) == len(set(pids)), "duplicate pids after final reconcile"
        # Filter still applied: only the Zulu row paints, status bar agrees.
        assert _painted_pids(dash) == [PID_A]
        assert STATUS_RE.match(dash._status_lbl.text()), dash._status_lbl.text()
        assert dash._status_lbl.text().endswith(": 1/3 datasets shown")
        # The cache save happened after rows were painted, not before.
        assert save_marks == [1], save_marks  # 1 filtered row visible at save time
        dash._filter_edit.setText("")
        dash._apply_filter()
        qapp.processEvents()
        titles = []
        model = dash._table.model()
        for i in range(model.rowCount()):
            titles.append(str(model.row_at(i).get("title") or ""))
        assert titles == sorted(titles), f"sort did not survive: {titles}"
        dash._table.setCurrentIndex(model.index(0, 0))
        # Refresh is re-enabled and the worker slot is cleared.
        assert dash._refresh_btn.isEnabled()
    finally:
        _release_all(env)
        _cleanup(env, qapp)


def test_cancel_after_first_page_keeps_rows_and_clears_worker(qapp, qtbot, tmp_path, monkeypatch):
    import ui.dashboard as dash_module

    env = _make_env(tmp_path, monkeypatch)
    dash = env.dash
    saves: list[Any] = []
    monkeypatch.setattr(dash_module, "save_dashboard_cache", lambda *a, **k: saves.append(a))
    dash.show()
    qapp.processEvents()
    dash.reload()
    try:
        _wait_rows(dash, env.shared, qtbot, 2)
        worker = dash._worker
        assert worker is not None
        worker.requestInterruption()
        _wait_worker_done(env, qtbot)
        # Defined policy: partial rows stay visible, no cache save, no banner,
        # refresh re-enabled, worker cleared.
        assert row_count(dash) >= 2
        assert set(_painted_pids(dash)) == {PID_A, PID_B}
        assert dash._refresh_btn.isEnabled()
        assert not dash._crawl_banner.isVisible()
        assert saves == [], "a cancelled crawl must not persist partial rows"
        assert "cancel" in dash._progress.text().lower(), dash._progress.text()
    finally:
        _release_all(env)
        _cleanup(env, qapp)


def test_error_after_first_page_keeps_rows_and_shows_banner(qapp, qtbot, tmp_path, monkeypatch):
    env = _make_env(tmp_path, monkeypatch)
    dash = env.dash
    env.shared["fail_page2"] = True
    dash.show()
    qapp.processEvents()
    dash.reload()
    try:
        _wait_rows(dash, env.shared, qtbot, 2)
        _release_all(env)
        _wait_worker_done(env, qtbot)
        assert row_count(dash) >= 2, "error must keep the rows already painted"
        assert set(_painted_pids(dash)) == {PID_A, PID_B}
        assert dash._refresh_btn.isEnabled()
        assert dash._crawl_banner.isVisible()
    finally:
        _release_all(env)
        _cleanup(env, qapp)


def test_warm_cache_rows_stay_visible_during_crawl(qapp, qtbot, tmp_path, monkeypatch):
    from curation.dashboard_cache import save_dashboard_cache

    env = _make_env(tmp_path, monkeypatch)
    dash = env.dash
    key = dash._dashboard_cache_key()
    cached = [_row(PID_A, "Zulu Cached"), _row(PID_B, "Alpha Cached")]
    save_dashboard_cache(tmp_path, key, cached, [])
    dash.show()
    qapp.processEvents()
    assert dash._show_cached_dashboard() is True
    assert set(_painted_pids(dash)) == {PID_A, PID_B}
    dash.reload()
    try:
        # Page 1 has landed (A refreshed) while page 2 is still gated:
        # B's cached row must still be painted — refreshing must not blank.
        def _page1_visible() -> bool:
            titles = {str(d.get("persistent_id")): d.get("title") for d in dash._all_datasets}
            return titles.get(PID_A) == "Zulu" and PID_B in _painted_pids(dash)

        _wait_for(qtbot, dash, env.shared, _page1_visible, "page 1 visible over the warm cache")
        assert row_count(dash) >= 2, "warm refresh must not blank the queue"
        assert set(_painted_pids(dash)) >= {PID_A, PID_B}
        _release_page2(env)
        _wait_worker_done(env, qtbot)
        qapp.processEvents()
        assert sorted(_painted_pids(dash)) == sorted([PID_A, PID_B, PID_C])
        titles = {str(d.get("persistent_id")): d.get("title") for d in dash._all_datasets}
        assert titles[PID_A] == "Zulu"
        assert titles[PID_B] == "Alpha"
    finally:
        _release_all(env)
        _cleanup(env, qapp)
