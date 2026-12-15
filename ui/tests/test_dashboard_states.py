"""P2 named metric states + the Docent status-bar contract.

Promoted from probe33/34 (pre-crawl state machine: Not fetched /
Checking… / digits, 12px vs 22px styles, Last-refresh tooltips) and
probe40 (status bar `base[/<alias>]: n/m datasets shown`, scope header
removed, footer Open Settings link replaced by the Docent mark).
"""

import re
from typing import Any

import pytest
from PySide6.QtWidgets import QAbstractButton, QFrame, QLabel

DASH = "\u2014"
ELL = "\u2026"
STATUS_RE = re.compile(r"^https?://\S+: \d+/\d+ datasets shown$")


class _FakeWorker:
    def isRunning(self):
        return True


def _mval(card: Any):
    # The value label carries its theme token as its object name
    # (DisplayLG / StateMD), so it is found by type, not by a fixed name.
    labels = [
        lbl for lbl in card.findChildren(QLabel) if lbl.objectName() in ("DisplayLG", "StateMD")
    ]
    return labels[0].text() if labels else None


def test_idle_metrics_read_not_fetched(win, monkeypatch):
    dash = win._dashboard
    monkeypatch.setattr(dash, "_crawled", False)
    monkeypatch.setattr(dash, "_worker", None)
    # The shared window may hold a real cache entry ("restoring" is a named
    # pre-crawl state now); an idle, empty dashboard is the case here.
    monkeypatch.setattr(dash, "_restoring", False)
    dash._update_metrics()
    vals = [_mval(c) for c in dash._metric_cards]
    assert vals == ["Not fetched"] * 3, vals
    assert dash._metric_cards[0].toolTip() == "", "cards carry no tooltip (dv-1k4)"


def test_loading_metrics_read_checking(win, monkeypatch):
    dash = win._dashboard
    monkeypatch.setattr(dash, "_crawled", False)
    monkeypatch.setattr(dash, "_worker", _FakeWorker())
    dash._update_metrics()
    vals = [_mval(c) for c in dash._metric_cards]
    assert vals == ["Checking" + ELL] * 3, vals


def test_crawled_metrics_read_digits_at_22px(win, monkeypatch):
    dash = win._dashboard
    monkeypatch.setattr(dash, "_crawled", True)
    monkeypatch.setattr(dash, "_worker", None)
    dash._update_metrics()
    vals = [_mval(c) for c in dash._metric_cards]
    assert all(v.isdigit() for v in vals), vals
    # The value wears the theme's DisplayLG token (22px bold) -- not an
    # inline stylesheet, so the page cannot drift from the type scale.
    label = dash._metric_value_labels[0]
    assert label.objectName() == "DisplayLG"
    assert label.styleSheet() == ""
    assert label.font().pixelSize() == 22


def test_state_switch_restores_12px_muted_style(win, monkeypatch):
    dash = win._dashboard
    monkeypatch.setattr(dash, "_crawled", True)
    dash._update_metrics()
    monkeypatch.setattr(dash, "_crawled", False)
    monkeypatch.setattr(dash, "_worker", None)
    dash._update_metrics()
    label = dash._metric_value_labels[0]
    assert label.objectName() == "StateMD"
    assert label.styleSheet() == ""
    assert label.font().pixelSize() == 12


def test_metric_cards_have_no_tooltip(win, monkeypatch):
    """The cards are filter controls, not a tooltip target (dv-1k4)."""
    dash = win._dashboard
    monkeypatch.setattr(dash, "_crawled", False)
    monkeypatch.setattr(dash, "_worker", None)
    dash._update_metrics()
    assert [c.toolTip() for c in dash._metric_cards] == ["", "", ""]


@pytest.fixture
def seeded_dash(win, monkeypatch):
    dash = win._dashboard
    monkeypatch.setattr(
        dash,
        "_all_datasets",
        [
            {"title": "Alpha", "persistent_id": "doi:10.5072/FK2/A", "state": "DRAFT"},
            {"title": "Beta", "persistent_id": "doi:10.5072/FK2/B", "state": "RELEASED"},
        ],
    )
    dash._filter_edit.setText("")
    dash._state_filter.setCurrentIndex(0)
    dash._labelled_only = False
    dash._apply_filter()
    return dash


def test_status_bar_format_and_count(seeded_dash):
    text = seeded_dash._status_lbl.text()
    assert STATUS_RE.match(text), text
    assert text.endswith(": 2/2 datasets shown"), text
    assert "dataset(s)" not in text


def test_status_bar_honours_filter(seeded_dash):
    seeded_dash._filter_edit.setText("zzzz")
    try:
        seeded_dash._apply_filter()
        assert seeded_dash._status_lbl.text().endswith(": 0/2 datasets shown")
        assert seeded_dash._progress.text() != "Double-click a row to open it"
    finally:
        seeded_dash._filter_edit.setText("")
        seeded_dash._apply_filter()
    assert seeded_dash._status_lbl.text().endswith(": 2/2 datasets shown")
    assert seeded_dash._progress.text() == "Double-click a row to open it"


def test_status_bar_shows_alias_when_configured(seeded_dash, monkeypatch):
    monkeypatch.setattr(seeded_dash._config.dataverse, "collection", "mcmaster", raising=False)
    seeded_dash._sync_status_bar()
    text = seeded_dash._status_lbl.text()
    assert re.match(r"^https?://\S+/mcmaster: \d+/\d+ datasets shown$", text), text


def test_scope_header_removed(win):
    dash = win._dashboard
    assert not hasattr(dash, "_title_lbl")
    headers = [
        lbl.text() for lbl in dash.findChildren(QLabel) if lbl.text().startswith("Datasets:")
    ]
    assert headers == []


def test_footer_open_settings_link_removed(win):
    from PySide6.QtCore import QPoint

    dash = win._dashboard
    # Dashboard coordinates for both sides — the message label now lives
    # inside the bar strip, so its local y() is parent-relative.
    prog_y = dash._progress.mapTo(dash, QPoint(0, 0)).y()
    near = [
        b
        for b in dash.findChildren(QAbstractButton)
        if b.text() == "Open Settings" and abs(b.mapTo(dash, QPoint(0, 0)).y() - prog_y) < 40
    ]
    assert near == []


def test_docent_mark_sits_bottom_right(win):
    from PySide6.QtCore import QPoint

    dash = win._dashboard
    mark = dash.findChild(QLabel, "DocentMark")
    assert mark is not None, "docent mark missing from dashboard"
    assert not mark.pixmap().isNull()
    # Compare in dashboard coordinates — the labels now live inside the
    # bar, so their local y() values are parent-relative.
    mark_pt = mark.mapTo(dash, QPoint(0, 0))
    prog_pt = dash._progress.mapTo(dash, QPoint(0, 0))
    scope_pt = dash._status_lbl.mapTo(dash, QPoint(0, 0))
    # On the status-bar row, to the right of both labels — the bar ends
    # just before the mark (2026-10-07 unified bar).
    assert abs(mark_pt.y() - prog_pt.y()) < 30
    assert mark_pt.x() > prog_pt.x()
    assert mark_pt.x() > scope_pt.x()


def test_status_pill_is_single_unified_row(win):
    """Scope + message share the one status pill; its row ends before the mark.

    The flat full-bleed strip was rejected — the status bar lives in the
    pill that previously existed (2026-10-07).
    """
    from PySide6.QtCore import QPoint

    dash = win._dashboard
    pill = dash._status_lbl.parentWidget()
    assert pill is not None
    assert pill is dash._progress.parentWidget(), "message lives outside the pill"
    assert pill.objectName() == "StatusPill"
    # Exactly one pill — the old second status bar is gone.
    assert len(dash.findChildren(QFrame, "StatusPill")) == 1
    mark = dash.findChild(QLabel, "DocentMark")
    assert mark is not None
    pill_right = pill.mapTo(dash, QPoint(pill.width(), 0)).x()
    mark_x = mark.mapTo(dash, QPoint(0, 0)).x()
    assert pill_right <= mark_x, "pill row must end before the mark"
    # The pill stretches its row across the content width.
    assert pill.width() > dash.width() * 0.6, pill.width()


def test_status_pill_keeps_one_height_through_a_refresh(win, qapp, monkeypatch):
    """The pill does not grow when the ring appears (dv-ads9)."""
    from PySide6.QtWidgets import QFrame

    dash = win._dashboard
    dash.show()
    for _ in range(4):
        qapp.processEvents()
    pill = dash.findChild(QFrame, "StatusPill")
    assert pill is not None, "status pill missing"
    idle = pill.height()
    dash._ring.show()
    dash._ring.setFraction(0.5)
    for _ in range(4):
        qapp.processEvents()
    assert pill.height() == idle, (idle, pill.height())
    dash._ring.hide()


def test_crawl_failure_shows_inline_banner_not_a_modal(win, monkeypatch):
    """A read-only crawl failure is non-destructive: banner, no modal (dv-8din)."""
    from PySide6.QtWidgets import QAbstractButton

    import ui.dialogs as dialogs

    dash = win._dashboard
    monkeypatch.setattr(dash, "_all_datasets", [])
    monkeypatch.setattr(dash, "_worker", None)
    monkeypatch.setattr(dash, "_restoring", False)
    shown: list[Any] = []
    monkeypatch.setattr(dialogs, "show_warning", lambda *a, **k: shown.append(a))

    dash._last_success_at = None
    dash._on_crawl_error("connection reset by peer")

    banner = dash._crawl_banner
    assert banner.isVisible(), "the inline banner must be visible"
    assert "refresh the queue" in banner._title.text()
    assert "connection reset by peer" in banner._detail.text(), banner._detail.text()
    assert "no successful refresh yet" in banner._detail.text()
    retry = [b for b in banner.findChildren(QAbstractButton) if b.text() == "Retry"]
    assert retry, "the banner must offer a Retry action"
    # The queue is not replaced by the first-run card while the banner is up.
    dash._update_empty_state()
    assert not dash._empty_overlay.isVisible()
    # A non-destructive failure never opens the modal.
    assert shown == [], shown


def test_crawl_banner_names_the_last_success_time(win, monkeypatch):
    from datetime import UTC, datetime

    dash = win._dashboard
    monkeypatch.setattr(dash, "_all_datasets", [])
    monkeypatch.setattr(dash, "_worker", None)
    dash._last_success_at = datetime(2026, 12, 5, 10, 30, tzinfo=UTC)
    dash._on_crawl_error("timeout")
    assert "2026-12-05 10:30" in dash._crawl_banner._detail.text()


def test_crawl_success_clears_the_banner(win, monkeypatch):
    dash = win._dashboard
    monkeypatch.setattr(dash, "_all_datasets", [])
    monkeypatch.setattr(dash, "_worker", None)
    dash._on_crawl_error("timeout")
    assert dash._crawl_banner.isVisible()
    dash._clear_crawl_banner()
    assert not dash._crawl_banner.isVisible()
    assert dash._last_success_at is not None


def _worker_gate_error(code: str, status: int = 401) -> str:
    """Build the exact string CrawlWorker emits when the dv-oq4q token gate refuses."""
    from ui.workers import _require_valid_api_token

    class _Client:
        _base_url = "https://demo.test"

        def check_api_token(self):
            return (code, status, "")

    try:
        _require_valid_api_token(_Client())
    except RuntimeError as exc:
        return f"{exc}\n\nTraceback (most recent call last):\n  fake"
    raise AssertionError(f"the gate accepted a {code!r} verdict")


def test_token_refusal_uses_the_status_pill_not_a_new_banner(seeded_dash, monkeypatch):
    """A dv-oq4q token refusal lands in the existing status pill (dv-dash).

    The pill under the queue already carries ``<instance>: N/N datasets
    shown`` (``_status_lbl``) beside its message label (``_progress``); the
    refusal text — wording and last-success stamp unchanged — goes in that
    message label, the crawl banner stays hidden, and the rows stay put.
    """
    from datetime import UTC, datetime

    dash = seeded_dash
    monkeypatch.setattr(dash, "_worker", None)
    dash._crawl_banner.clear()
    dash._last_success_at = datetime(2026, 12, 15, 19, 55, tzinfo=UTC)
    rows_before = [str(d.get("persistent_id")) for d in dash._all_datasets]

    dash._on_crawl_error(_worker_gate_error("invalid", 401))

    banner = dash._crawl_banner
    assert not banner.isVisible(), "a token refusal must not raise the crawl banner"
    assert "refresh failed" not in banner._detail.text()
    expected = (
        "The refresh failed: Dataverse rejected the request \u2014 the API token may be "
        "missing, expired, or lacking access. Update it in Settings (Ctrl+,), then try "
        "again. Showing the last successful results from 2026-12-15 19:55."
    )
    assert dash._progress.fullText() == expected, dash._progress.fullText()
    # The scope half of the same pill keeps the normal status line.
    assert dash._status_lbl.text().endswith(": 2/2 datasets shown")
    assert [str(d.get("persistent_id")) for d in dash._all_datasets] == rows_before

    # The missing-token gate takes the same surface, exactly once.
    dash._on_crawl_error(_worker_gate_error("missing", 0))
    assert not banner.isVisible()
    pill_text = dash._progress.fullText()
    assert pill_text.startswith("The refresh failed: Dataverse rejected the request")
    assert pill_text.count("The refresh failed:") == 1, pill_text
    assert "2026-12-15 19:55" in pill_text
    assert [str(d.get("persistent_id")) for d in dash._all_datasets] == rows_before


def test_successful_crawl_restores_the_status_pill_after_a_token_refusal(seeded_dash, monkeypatch):
    """The next good crawl replaces the refusal text with the normal line."""
    from datetime import UTC, datetime

    import ui.dialogs as dialogs

    dash = seeded_dash
    monkeypatch.setattr(dash, "_worker", None)
    dash._crawl_banner.clear()
    stamp_before = datetime(2026, 12, 5, 10, 30, tzinfo=UTC)
    dash._last_success_at = stamp_before
    dash._on_crawl_error(_worker_gate_error("invalid", 403))
    assert not dash._crawl_banner.isVisible()
    assert "refresh failed" in dash._progress.fullText()

    shown: list[Any] = []
    monkeypatch.setattr(dialogs, "show_warning", lambda *a, **k: shown.append(a))
    dash._on_crawl_finished([dict(d) for d in dash._all_datasets])

    assert shown == [], shown
    assert "refresh failed" not in dash._progress.fullText()
    status_text = dash._status_lbl.text()
    assert STATUS_RE.match(status_text), status_text
    assert status_text.endswith(": 2/2 datasets shown")
    assert not dash._crawl_banner.isVisible()
    assert dash._last_success_at is not None
    assert dash._last_success_at > stamp_before


def test_genuine_crawl_error_keeps_the_banner_after_a_token_refusal(seeded_dash, monkeypatch):
    """The split is deliberate (dv-dash): non-token failures keep the banner."""
    dash = seeded_dash
    monkeypatch.setattr(dash, "_worker", None)
    dash._crawl_banner.clear()
    dash._on_crawl_error(_worker_gate_error("invalid", 401))
    assert not dash._crawl_banner.isVisible()

    dash._on_crawl_error("connection reset by peer")

    banner = dash._crawl_banner
    assert banner.isVisible(), "a genuine crawl failure keeps today's banner surfacing"
    assert "connection reset by peer" in banner._detail.text()
    assert dash._progress.fullText() == "Error \u2014 details in dialog (Retry available)"
    assert len(dash._all_datasets) == 2


def test_blank_token_startup_prompt_still_shows_once(win, monkeypatch):
    """No token at all: the pre-existing pill prompt + first-run card (dv-dash guard)."""
    dash = win._dashboard
    monkeypatch.setattr(dash, "_all_datasets", [])
    monkeypatch.setattr(dash, "_worker", None)
    monkeypatch.setattr(dash, "_restoring", False)
    monkeypatch.setattr(dash._config.dataverse, "api_token", "")
    dash._crawl_banner.clear()

    dash.reload()

    expected = "Enter an API key in Settings (top nav) to load datasets."
    assert dash._progress.fullText() == expected
    assert dash._progress.fullText().count(expected) == 1
    assert not dash._crawl_banner.isVisible()
    dash._update_empty_state()
    assert dash._empty_overlay.isVisible()
    assert dash._empty_head.text() == "No datasets loaded yet"
