"""Widget-owned single-shot timers (dv-qwr8).

``QTimer.singleShot(0, self._method)`` keeps a functor, not a Qt
connection, so it can fire after the widget is gone. These tests pin the
helper: a deleted owner never runs the callback, a closed owner stops it,
and the normal path still runs.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QWidget

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ui.widgets import TimerOwnerMixin


class _Owner(TimerOwnerMixin, QWidget):
    """A closable widget with one owned timer."""


def test_the_normal_path_still_runs(qapp):
    owner = _Owner()
    calls: list[str] = []
    owner._owned_timer(0, lambda: calls.append("fired"))
    for _ in range(4):
        qapp.processEvents()
    assert calls == ["fired"]
    owner.deleteLater()
    qapp.processEvents()


def test_the_timer_is_a_child_of_the_owner(qapp):
    owner = _Owner()
    timer = owner._owned_timer(0, lambda: None)
    assert isinstance(timer, QTimer)
    assert timer.parent() is owner
    owner.deleteLater()
    qapp.processEvents()


def test_close_stops_the_pending_timer(qapp):
    owner = _Owner()
    calls: list[str] = []
    owner._owned_timer(0, lambda: calls.append("fired"))
    owner.close()
    for _ in range(4):
        qapp.processEvents()
    assert calls == [], "a closed widget must not be called into"
    owner.deleteLater()
    qapp.processEvents()


def test_deleting_the_owner_never_fires_the_callback(qapp):
    from shiboken6 import delete

    owner = _Owner()
    calls: list[str] = []
    owner._owned_timer(0, lambda: calls.append("fired"))
    # Delete the C++ object outright: the deferred delete would leave the
    # widget alive for one more event-loop pass, which is not the crash case.
    delete(owner)
    for _ in range(4):
        qapp.processEvents()
    assert calls == [], "the callback would have run against a dead object"


def test_stop_owned_timers_is_idempotent(qapp):
    owner = _Owner()
    owner._owned_timer(0, lambda: None)
    owner._stop_owned_timers()
    owner._stop_owned_timers()
    owner.deleteLater()
    qapp.processEvents()


def test_the_detail_page_stops_its_section_timers(qapp, tmp_path):
    """The teardown path the main window calls before replacing the view."""
    from curation.config import Config
    from ui.dataset import DatasetDetailView

    cfg = Config()
    cfg.dataverse.base_url = "https://example.invalid"
    cfg.app.workspace = tmp_path
    view = DatasetDetailView(cfg, "doi:10.5072/FK2/TIMER", "Timer test", cached_inventory=[])
    calls: list[str] = []
    view._owned_timer(0, lambda: calls.append("fired"))
    view.cancel_pending_loads()
    for _ in range(4):
        qapp.processEvents()
    assert calls == [], "cancel_pending_loads must stop the section timers"
    view.deleteLater()
    qapp.processEvents()


def test_the_owned_timers_are_the_only_ones_left(qapp):
    """The converted call sites no longer keep a bare singleShot."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    offenders: list[str] = []
    for path in sorted((root / "ui").rglob("*.py")):
        if "tests" in path.parts:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if "QTimer.singleShot(" not in line:
                continue
            if "``" in line:  # prose in a docstring, not a call
                continue
            # App-lifetime owners are allowed: the window, the dashboard and
            # static module-level callbacks.
            if path.name in {"main_window.py", "dashboard.py", "settings_dialog.py"}:
                continue
            offenders.append(f"{path.name}:{number}")
    assert offenders == [], f"widget-lifetime singleShot left: {offenders}"


def test_the_mixin_is_a_qobject_owner_not_a_second_base(qapp):
    """The mixin stays a plain mixin: every user is a QWidget first."""
    owner = _Owner()
    assert isinstance(owner, QWidget)
    assert isinstance(owner, QObject)
    owner.deleteLater()
    qapp.processEvents()
