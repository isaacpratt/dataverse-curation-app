"""Confirmation gates: nothing remote happens before the curator says yes.

Two actions reach outside the app:

* committing an assessment whose decision came from the instance's
  curation labels also writes that label to Dataverse - the dataset
  changes on the server, for everyone;
* uninstalling an extension removes a package from the Python
  environment, which can silently switch off an optional check.

Both ask first, and the dialog's safe answer is the default (No).
"""

from typing import Any

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QWidget

from ui.i18n import t


@pytest.fixture(scope="module")
def detail(win, qapp):
    win._open_dataset("doi:10.5072/FK2/GATE", "Confirmation gate (tests)")
    det = None
    for _ in range(100):
        qapp.processEvents()
        det = getattr(win, "_detail", None)
        if det is not None and getattr(det, "_decision_combo", None) is not None:
            break
    assert det is not None, "detail view did not open"
    return det


@pytest.fixture
def quiet_commit(monkeypatch):
    """Silence the modal result dialogs a commit raises."""
    monkeypatch.setattr("ui.dialogs.show_info", lambda *a, **k: None)
    monkeypatch.setattr("ui.dialogs.show_warning", lambda *a, **k: None)
    monkeypatch.setattr("ui.dialogs.show_critical", lambda *a, **k: None)


def _choose_instance_label(detail: Any, label: Any = "Approved"):
    """Point the decision combo at a label from the instance's own list."""
    detail._curation = {"allowed": [label, "Needs work"]}
    detail._refresh_decision_options()
    combo = detail._decision_combo
    combo.setCurrentIndex(combo.findText(label))
    assert combo.currentData() == label
    return label


def test_commit_asks_before_writing_to_dataverse(detail, monkeypatch):
    """A remote write asks first."""
    label = _choose_instance_label(detail)
    asked: list[str] = []

    def _confirm(decision):
        asked.append(decision)
        return False

    monkeypatch.setattr(detail, "_confirm_remote_write", _confirm)
    detail._on_commit()
    assert asked == [label], "the gate must ask before the write"


def test_declining_writes_nothing_and_logs_nothing(detail, monkeypatch, quiet_commit):
    """No means no: no log entry, no workflow step, no push."""
    _choose_instance_label(detail)
    monkeypatch.setattr(detail, "_confirm_remote_write", lambda _decision: False)
    logged: list[Any] = []
    monkeypatch.setattr(detail, "_log_action", lambda *a, **k: logged.append(a))
    pushed: list[Any] = []

    def _fake_set_label(pid, label):
        pushed.append((pid, label))
        return True

    monkeypatch.setattr(detail._client, "set_curation_label", _fake_set_label)
    detail._decision_committed = False
    try:
        detail._on_commit()
    finally:
        detail._decision_committed = False
    assert not pushed, "nothing may be written before the curator confirms"
    assert not logged, "nothing may be logged before the curator confirms"
    assert detail._decision_committed is False, (
        "the workflow must not record a decision that was not confirmed"
    )


def test_confirming_writes_logs_and_closes_the_step(detail, monkeypatch, quiet_commit):
    """Yes means yes: the label is pushed, the decision is logged."""
    label = _choose_instance_label(detail)
    monkeypatch.setattr(detail, "_confirm_remote_write", lambda _decision: True)
    logged: list[Any] = []
    monkeypatch.setattr(detail, "_log_action", lambda *a, **k: logged.append(a))
    pushed: list[Any] = []

    def _fake_set_label(pid, value):
        pushed.append((pid, value))
        return True

    monkeypatch.setattr(detail._client, "set_curation_label", _fake_set_label)
    detail._decision_committed = False
    try:
        detail._on_commit()
        assert pushed == [(detail._pid, label)], "the confirmed label must be pushed"
        assert logged, "a confirmed decision is recorded in the dataset log"
        assert detail._decision_committed is True
    finally:
        detail._decision_committed = False


def test_a_local_only_decision_asks_nothing(detail, monkeypatch, quiet_commit):
    """A decision that is not a Dataverse label stays a one-click action."""
    detail._curation = {}
    detail._refresh_decision_options()
    combo = detail._decision_combo
    combo.setCurrentIndex(1)
    assert combo.currentData()
    asked: list[Any] = []

    def _fake_confirm(decision):
        asked.append(decision)
        return True

    monkeypatch.setattr(detail, "_confirm_remote_write", _fake_confirm)
    monkeypatch.setattr(detail, "_log_action", lambda *a, **k: None)
    monkeypatch.setattr(detail._client, "set_curation_label", lambda pid, label: True)
    detail._on_commit()
    assert not asked, "a local-only decision must not raise a remote-write gate"


def test_confirm_dialog_defaults_to_no_and_is_themed(qapp, monkeypatch):
    """The safe answer is the default, and the buttons wear the kit's roles."""
    from ui import theme
    from ui.dialogs import confirm

    captured: dict[str, Any] = {}

    def _fake_exec(self):
        captured["dialog"] = self
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", _fake_exec)
    assert confirm(None, t("detail.decision.title"), "Body") is False
    dlg = captured["dialog"]
    assert dlg.high_stakes is True, "a destructive confirm is a high-stakes dialog"
    assert dlg.close_mark is None, "high-stakes dialogs get no close mark"
    buttons = dlg.footer.findChildren(QPushButton)
    assert [b.text() for b in buttons] == [t("common.cancel"), t("common.delete")], (
        "footer reads safe secondary first, destructive primary last"
    )
    cancel_btn, yes_btn = buttons
    assert cancel_btn.isDefault(), "No must be the default answer"
    assert theme.role("STATE_ERROR_BG", theme.ACTIVE_THEME) in yes_btn.styleSheet(), (
        "the affirmative button must wear the destructive sheet"
    )


def _running_confirm() -> Any:
    """Return the AppDialog confirm() is currently driving through exec().

    The shell never closes on its own, so these tests drive the real
    modal loop and press the actual footer buttons (no exec monkeypatch):
    the click-to-dismiss contract is exactly what dv-aljl broke.
    """
    from ui.widgets import AppDialog

    dlg = QApplication.activeModalWidget()
    assert isinstance(dlg, AppDialog), "confirm() must be running a modal AppDialog"
    return dlg


def _confirm_buttons(dlg: Any) -> tuple[QPushButton, QPushButton]:
    """Return (safe answer, destructive affirmative) in footer call order."""
    buttons = dlg.footer.findChildren(QPushButton)
    assert [b.text() for b in buttons] == [
        t("common.cancel"),
        t("common.delete"),
    ], "footer must read safe secondary first, destructive primary last"
    return buttons[0], buttons[1]


def test_clicking_the_affirmative_closes_the_dialog_and_confirms(qapp):
    """A real mouse click on the destructive action dismisses and returns True."""
    from ui.dialogs import confirm

    results: list[bool] = []

    def _drive() -> None:
        dlg = _running_confirm()
        for _ in range(3):
            qapp.processEvents()
        _, yes_btn = _confirm_buttons(dlg)
        assert yes_btn.isVisible(), "the affirmative must be on screen to click"
        QTest.mouseClick(yes_btn, Qt.MouseButton.LeftButton)
        qapp.processEvents()

    QTimer.singleShot(0, _drive)
    results.append(confirm(None, "Delete this?", "Body"))
    assert results == [True], "the affirmative click must make confirm() return True"


def test_clicking_cancel_closes_the_dialog_and_rejects(qapp):
    """A real mouse click on the safe action dismisses and returns False."""
    from ui.dialogs import confirm

    results: list[bool] = []

    def _drive() -> None:
        dlg = _running_confirm()
        for _ in range(3):
            qapp.processEvents()
        cancel_btn, _ = _confirm_buttons(dlg)
        assert cancel_btn.isVisible(), "Cancel must be on screen to click"
        QTest.mouseClick(cancel_btn, Qt.MouseButton.LeftButton)
        qapp.processEvents()

    QTimer.singleShot(0, _drive)
    results.append(confirm(None, "Delete this?", "Body"))
    assert results == [False], "a Cancel click must make confirm() return False"


def test_escape_rejects_the_running_confirm(qapp):
    """Esc lands on the safe answer even on the high-stakes confirm."""
    from ui.dialogs import confirm

    results: list[bool] = []

    def _drive() -> None:
        dlg = _running_confirm()
        for _ in range(3):
            qapp.processEvents()
        QTest.keyClick(dlg, Qt.Key.Key_Escape)
        qapp.processEvents()

    QTimer.singleShot(0, _drive)
    results.append(confirm(None, "Delete this?", "Body"))
    assert results == [False], "Esc must make confirm() return False"


def test_running_confirm_keeps_the_high_stakes_shape(qapp):
    """The live confirm has no close mark and a backdrop click does not dismiss.

    The button wiring (dv-aljl) must not undo the high-stakes guard: the
    destructive decision stays explicit, so pressing the dim outside the
    surface keeps the dialog up.
    """
    from ui.dialogs import confirm

    results: list[bool] = []

    def _drive() -> None:
        dlg = _running_confirm()
        for _ in range(3):
            qapp.processEvents()
        assert dlg.high_stakes is True, "a destructive confirm is high-stakes"
        assert dlg.close_mark is None, "high-stakes dialogs get no close mark"
        scrim = dlg.scrim
        QTest.mouseClick(
            scrim,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(2, 2),
        )
        qapp.processEvents()
        assert dlg.isVisible(), "a backdrop click must not dismiss a high-stakes confirm"
        cancel_btn, _ = _confirm_buttons(dlg)
        QTest.mouseClick(cancel_btn, Qt.MouseButton.LeftButton)
        qapp.processEvents()

    QTimer.singleShot(0, _drive)
    results.append(confirm(None, "Delete this?", "Body"))
    assert results == [False], "a backdrop-guarded confirm must end on the safe answer"


def test_info_dialog_drops_the_dead_glyph(qapp, monkeypatch):
    """dv-z52k: show_info leads with its copy; warnings keep their glyph.

    show_info used to render a static Lucide "info" glyph above the message
    — decorative chrome with no tooltip, text or action, and nothing to
    hover. The body now starts straight at the copy; the warning and
    critical dialogs keep their severity glyph rows (triangle-alert /
    octagon-x), because those carry meaning.
    """
    from ui.dialogs import show_critical, show_info, show_warning

    first_kind: list[str] = []

    def _exec(self):
        first = self._body_widget.layout().itemAt(0)
        first_kind.append("message" if first.widget() is not None else "glyph-row")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", _exec)
    host = QWidget()
    host.show()
    qapp.processEvents()

    show_info(host, "Title", "Body")
    show_warning(host, "Title", "Body")
    show_critical(host, "Title", "Body")
    qapp.processEvents()

    assert first_kind == ["message", "glyph-row", "glyph-row"], (
        "info dialog leads with its message; warning/critical keep severity glyphs"
    )


def test_exec_dialogs_delete_themselves(qapp, monkeypatch):
    """Every exec'd dialog frees its native object - none linger hidden (dv-kjvj)."""
    from ui.dialogs import confirm, show_critical, show_info, show_warning

    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    host = QWidget()
    host.show()
    qapp.processEvents()

    for _ in range(2):
        assert confirm(host, "Title", "Body") is True
        show_critical(host, "Title", "Body")
        show_info(host, "Title", "Body")
        show_warning(host, "Title", "Body")
        qapp.processEvents()

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()
    assert host.findChildren(QDialog) == [], (
        "a closed dialog must delete itself, never survive as a hidden child"
    )


def test_uninstall_asks_before_removing_a_package(win, monkeypatch):
    """Uninstalling an extension asks first."""
    pane = win._ensure_settings()
    asked: list[Any] = []

    def _fake_confirm(parent, title, text, **kwargs):
        asked.append(title)
        return False

    monkeypatch.setattr("ui.settings_dialog.confirm", _fake_confirm)
    ran: list[Any] = []
    monkeypatch.setattr(pane, "_run_shell", lambda fn, status: ran.append(status))
    pane._uninstall_package("Pillow")
    assert asked, "uninstall must ask first"
    assert not ran, "nothing may be removed before the curator confirms"


def test_confirmed_uninstall_runs(win, monkeypatch):
    """A confirmed uninstall goes ahead."""
    pane = win._ensure_settings()
    monkeypatch.setattr(
        "ui.settings_dialog.confirm",
        lambda parent, title, text, **kwargs: True,
    )
    ran: list[Any] = []
    monkeypatch.setattr(pane, "_run_shell", lambda fn, status: ran.append(status))
    pane._uninstall_package("Pillow")
    assert ran, "a confirmed uninstall must run"
