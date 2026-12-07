"""Step-5 behavioral minors: mid-download Cancel + log severity legend.

Promoted from the same critique flag as the busy-cancel P3: the detail
view needs a Cancel affordance wired to the worker's `cancelled` signal,
and the log page's severity colours need a visible, non-hover legend
with one colour per severity, in a single selectable text label.
"""

from typing import Any, cast

import pytest
from PySide6.QtWidgets import QLabel

from curation.client import DataverseClient, DownloadCancelled
from ui.workers import DownloadWorker


@pytest.fixture(scope="module")
def det(win, qapp):
    win._open_dataset("doi:10.5072/FK2/CANCELUI", "Cancel UI (tests)")
    detail = None
    for _ in range(100):
        qapp.processEvents()
        detail = getattr(win, "_detail", None)
        if detail is not None and getattr(detail, "_dl_cancel_btn", None) is not None:
            break
    assert detail is not None, "detail view did not open"
    return detail


class _FakeWorker:
    def __init__(self) -> None:
        self.cancel_called = False

    def cancel(self):
        self.cancel_called = True


def test_cancel_button_hidden_until_download_starts(det):
    assert det._dl_cancel_btn.isHidden(), "idle action row must not show Cancel"


def test_cancel_click_signals_worker_and_disables(det):
    fake = _FakeWorker()
    det._dl_worker = fake
    det._dl_cancel_btn.setEnabled(True)
    try:
        det._on_download_cancel_click()
        assert fake.cancel_called, "click must reach the worker's stop flag"
        assert not det._dl_cancel_btn.isEnabled(), "disable until acknowledged"
        assert "Cancelling" in det._status_widget.text()
    finally:
        det._dl_worker = None
        det._dl_cancel_btn.setEnabled(True)
        det._set_status("")


def test_cancelled_handler_resets_action_row(det, monkeypatch):
    logged: dict[str, Any] = {}

    def _record(action, notes="", details=None):
        logged.update(action=action, notes=notes, details=details or {})

    monkeypatch.setattr(det, "_log_action", _record)
    det._dl_worker = _FakeWorker()
    det._show_status_running("Downloading dataset…")
    det._dl_btn.setEnabled(False)
    det._dl_cancel_btn.setEnabled(False)
    det._dl_cancel_btn.setVisible(True)
    try:
        det._on_download_cancelled()
        assert det._dl_worker is None
        # Status widget shows "Download cancelled" message (not hidden)
        assert not det._status_widget.isHidden()
        assert det._dl_btn.isEnabled()
        assert det._dl_cancel_btn.isHidden()
        assert det._dl_cancel_btn.isEnabled()
        assert "Download cancelled" in det._status_widget.text()
        assert logged.get("action") == "downloaded"
        assert "Cancelled" in logged.get("notes", "")
    finally:
        det._set_status("")


def test_worker_cancel_from_client_stream_emits_cancelled(qapp, tmp_path):
    class _CancelClient:
        def download_dataset_zip(
            self,
            identifier,
            dest,
            version="draft",
            progress=None,
            is_cancelled=None,
            guestbook_response=None,
        ):
            raise DownloadCancelled("bundle")

        def inventory(self, persistent_id):
            return []

    hits = []
    worker = DownloadWorker(cast(DataverseClient, _CancelClient()), tmp_path, "doi:10.5072/FK2/W1")
    worker.cancelled.connect(lambda: hits.append("cancelled"))
    worker.error.connect(lambda msg: hits.append("error"))
    worker.run()  # synchronous — no thread needed for the contract
    assert hits == ["cancelled"], f"expected cancelled only, got {hits}"


def test_worker_cancel_before_start_never_touches_network(qapp, tmp_path):
    class _NeverClient:
        def __getattr__(self, name):
            raise AssertionError("client touched after pre-run cancel")

    hits = []
    worker = DownloadWorker(cast(DataverseClient, _NeverClient()), tmp_path, "doi:10.5072/FK2/W2")
    worker.cancelled.connect(lambda: hits.append("cancelled"))
    worker.error.connect(lambda msg: hits.append("error"))
    worker.cancel()  # pre-run: Python-side flag must still stop the run
    worker.run()
    assert hits == ["cancelled"], f"expected cancelled only, got {hits}"


def test_worker_verifies_before_finished(qapp, tmp_path, monkeypatch):
    """The worker must still exist while it verifies (dv-t5b7 audit).

    The detail page connects ``finished`` to ``deleteLater`` and drops the
    worker from the live set, so a verify emitted after ``finished`` could
    run on a deleted QThread and its result would never reach the curator.
    """
    events: list[str] = []

    class _FakeManager:
        def __init__(self, _client, _workspace):
            pass

        def quote(self, _pid):
            from types import SimpleNamespace

            return SimpleNamespace(total_size_bytes=10, missing=[], fully_staged=False)

        def approve_and_download(self, _pid, **_kwargs):
            events.append("download")
            return tmp_path / "staged"

        def verify(self, _pid):
            events.append("verify")
            return True, [], []

    monkeypatch.setattr("curation.download_manager.DownloadManager", _FakeManager)
    worker = DownloadWorker(cast(DataverseClient, object()), tmp_path, "doi:10.5072/FK2/W3")
    worker.verified.connect(lambda *_args: events.append("verified"))
    worker.finished.connect(lambda *_args: events.append("finished"))

    worker.run()

    assert events == ["download", "verify", "verified", "finished"], events


def test_log_legend_is_a_single_selectable_label_with_coloured_spans(win, qapp):
    import re

    from PySide6.QtCore import Qt

    from ui.theme import role

    win._on_log_toggled(True)
    try:
        for _ in range(20):
            qapp.processEvents()
        page = win._log_page
        legends = [
            lbl
            for lbl in page.findChildren(QLabel)
            if "Error" in lbl.text() and "Warning" in lbl.text()
        ]
        assert len(legends) == 1, f"expected one legend label, found {len(legends)}"
        legend = legends[0]
        # The legend is registered for a live theme switch (dv-fzwl).
        from ui import theme as _theme

        specs = getattr(legend, _theme.RETHEME_ATTR, None) or []
        assert any(s[0] == "severity_legend" for s in specs), specs
        # The single label's rich text carries the four words.
        text = legend.text()
        for word in ("Error", "Warning", "Expected", "Info · Debug"):
            assert word in text, f"legend text missing {word!r}"
        # Selectable by mouse (dv-2e7).
        assert legend.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse
        # Each word's span colour matches the theme role.
        spans = {
            word: color
            for color, word in re.findall(r"<span style='color:([^']+)'>(.*?)</span>", text)
        }
        assert spans["Error"] == role("STATE_ERROR_GRAPHIC"), spans
        assert spans["Warning"] == role("STATE_WARNING_GRAPHIC"), spans
        assert spans["Expected"] == role("TEXT_MUTED"), spans
        assert spans["Info · Debug"] == role("TEXT_MUTED"), spans
        # No per-word tooltips survive the single label.
        assert legend.toolTip() == ""

    finally:
        win._on_log_toggled(False)
        for _ in range(10):
            qapp.processEvents()


def test_log_legend_is_plain_text_with_no_badge_chrome(win, qapp):
    win._on_log_toggled(True)
    try:
        for _ in range(20):
            qapp.processEvents()
        page = win._log_page
        legends = [
            lbl
            for lbl in page.findChildren(QLabel)
            if "Error" in lbl.text() and "Warning" in lbl.text()
        ]
        assert len(legends) == 1, f"expected one legend label, found {len(legends)}"
        legend = legends[0]
        # Ordinary text, not badge chrome (dv-wp1): sentence case, no
        # uppercase transform, tracking, heavy weight or pill face.
        assert legend.objectName() == "BodySM", "legend must use the body text token"
        assert legend.styleSheet() == "", "the legend writes no inline style"
        # No per-word tooltips (the single label carries none).
        assert legend.toolTip() == ""
        # Inline in the header: the legend sits left of the search box.
        assert legend.x() < page._search.x()

    finally:
        win._on_log_toggled(False)
        for _ in range(10):
            qapp.processEvents()
