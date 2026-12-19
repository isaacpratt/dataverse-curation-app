"""The crash-guard excepthook (dv-dhz2) — anchored, and safe on teardown.

The global hook passes the live main window as the dialog's parent so the
copyable error dialog is centred on it, and it survives shutdown: once the
app is quitting (``aboutToQuit``), the ``QApplication`` is gone, or the
window's native object was destroyed, it prints the traceback to stderr
instead of opening a modal dialog that could block or hang an exiting
process. The stderr fallback doubles as the copyable-error path — whatever
the user needs is on that line.
"""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtWidgets import QWidget

import main as main_module
from main import _excepthook, register_crash_window
from ui.i18n import t

_CRASH = (ValueError, ValueError("boom"), None)


@pytest.fixture(autouse=True)
def _reset_crash_guard():
    """Leave no window registered and no shutdown flag across tests.

    The guard holder is a module global shared by every test in this
    process, so each test starts from (and returns to) a clean state.
    """
    register_crash_window(None)
    main_module._SHUTTING_DOWN = False
    yield
    register_crash_window(None)
    main_module._SHUTTING_DOWN = False


@pytest.fixture
def captured_critical(monkeypatch) -> list[dict[str, Any]]:
    """Replace ``ui.dialogs.show_critical`` and record its calls.

    The hook imports the function inside the handler, so patching the module
    attribute is what the real call path sees.
    """
    calls: list[dict[str, Any]] = []

    def fake(parent: Any, title: str, text: str, **kwargs: Any) -> None:
        calls.append({"parent": parent, "title": title, "text": text})

    monkeypatch.setattr("ui.dialogs.show_critical", fake)
    return calls


def test_live_window_is_the_dialog_parent(qapp, captured_critical, capsys):
    """A crash with a live window opens the dialog anchored to that window."""
    host = QWidget()
    host.setWindowTitle("live host")
    register_crash_window(host)
    try:
        _excepthook(*_CRASH)
    finally:
        register_crash_window(None)
        host.deleteLater()
        qapp.processEvents()

    assert len(captured_critical) == 1
    call = captured_critical[0]
    assert call["parent"] is host
    assert call["title"] == t("app.unexpected_error")
    assert "boom" in call["text"]
    # A handled crash shows the dialog; nothing goes to stderr.
    assert "boom" not in capsys.readouterr().err


def test_no_app_prints_stderr_without_a_dialog(qapp, monkeypatch, captured_critical, capsys):
    """A crash with the QApplication gone must not open a dialog."""
    from PySide6.QtWidgets import QApplication

    host = QWidget()
    register_crash_window(host)
    monkeypatch.setattr(QApplication, "instance", lambda: None)
    try:
        _excepthook(*_CRASH)
    finally:
        host.deleteLater()
        qapp.processEvents()

    assert "boom" in capsys.readouterr().err
    assert captured_critical == []


def test_about_to_quit_prints_stderr_without_a_dialog(qapp, monkeypatch, captured_critical, capsys):
    """A crash after ``aboutToQuit`` prints even with a valid window."""
    host = QWidget()
    register_crash_window(host)
    monkeypatch.setattr(main_module, "_SHUTTING_DOWN", True)
    try:
        _excepthook(*_CRASH)
    finally:
        host.deleteLater()
        qapp.processEvents()

    assert "boom" in capsys.readouterr().err
    assert captured_critical == []


def test_deleted_window_prints_stderr_without_a_dialog(qapp, captured_critical, capsys):
    """A crash when the window's native object is gone must not open a dialog."""
    from shiboken6 import delete

    host = QWidget()
    register_crash_window(host)
    # Delete the C++ object outright: a deferred delete would leave the
    # window alive for another event-loop pass, which is not the shutdown
    # case the guard has to survive.
    delete(host)

    _excepthook(*_CRASH)

    assert "boom" in capsys.readouterr().err
    assert captured_critical == []


def test_a_failing_dialog_still_prints_stderr(qapp, monkeypatch, capsys):
    """If showing the dialog itself fails, the traceback still reaches stderr."""
    host = QWidget()
    register_crash_window(host)
    monkeypatch.setattr(
        "ui.dialogs.show_critical", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no dialog"))
    )
    try:
        _excepthook(*_CRASH)
    finally:
        register_crash_window(None)
        host.deleteLater()
        qapp.processEvents()

    assert "boom" in capsys.readouterr().err
