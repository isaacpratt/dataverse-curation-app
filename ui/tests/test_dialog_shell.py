"""The shared AppDialog shell: dismissal, lifetime, footer and theme (dv-hb00).

The shell carries the rules every dialog shares, so the tests pin the
contract the dv-kjvj exec-site cleanups will re-point the existing
dialogs at:

- Esc always rejects; a dim click rejects only a dismissible,
  non-high-stakes dialog; the close mark hides for high-stakes or
  no-dismiss dialogs; focus returns to the trigger on close.
- The dialog deletes itself when closed (``closeEvent``) and when
  ``exec()`` ends, so ``AppDialog(...).exec()`` cannot leak its native
  object. ``done()`` alone does *not* schedule the free - that is the
  line that makes close/exec the only two lifetime ends.
- The footer reads hint, secondary, primary (and an optional dangerous
  destructive) left to right, and every scoped sheet follows a live
  theme switch like any other kit widget.

Run: uv run pytest ui/tests/test_dialog_shell.py -q -n 1 (offscreen)
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from ui.widgets import AppDialog


def _flush_deferred(qapp) -> None:
    """Run posted DeferredDelete events (see _drain_events in conftest)."""
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()


def _close(qapp, dlg) -> None:
    """Close a still-live dialog and flush its deferred deletion.

    ``close()`` only delivers a close event while the dialog is on screen:
    once ``done()`` has hidden a *shown* dialog (Esc, a dim click, ``accept``),
    a later ``close()`` is a Qt no-op, so fall back to deleting the native
    object directly. These are unit tests - nothing on screen needs a tidy
    dismissal, and a stray dialog must not outlive the module and trip the
    process-wide no-QDialog check in the workspace suite (dv-agxt).
    """
    if isValid(dlg):
        if dlg.isVisible():
            dlg.close()
        if isValid(dlg):
            dlg.deleteLater()
    _flush_deferred(qapp)


def _show(qapp, host: QWidget | None = None, **kwargs) -> AppDialog:
    """Build, show and settle an AppDialog on ``host``."""
    dlg = AppDialog(host, **kwargs)
    dlg.show()
    for _ in range(3):
        qapp.processEvents()
    assert dlg.surface.isVisible(), "the surface must be visible after show()"
    return dlg


# --- Dismissal ----------------------------------------------------------


def test_esc_rejects_every_flavour(qapp):
    """Esc always rejects, however the dialog is staged."""
    for high_stakes in (False, True):
        for dismissible in (True, False):
            dlg = _show(qapp, title="Probe", high_stakes=high_stakes, dismissible=dismissible)
            try:
                QTest.keyClick(dlg, Qt.Key.Key_Escape)
                qapp.processEvents()
                assert dlg.result() == QDialog.DialogCode.Rejected, (
                    "Esc must reject even the high-stakes / no-dismiss dialogs"
                )
                assert not dlg.isVisible(), "a rejected dialog must not linger on screen"
            finally:
                _close(qapp, dlg)


def test_dim_click_rejects_only_a_dismissible_non_high_stakes_dialog(qapp):
    """A press on the dim outside the surface is not always a dismissal.

    High-stakes and non-dismissible dialogs keep their decision
    explicit: the dim press falls through to the scrim's default and
    the dialog stays up.
    """
    cases = [
        (True, False, True),
        (True, True, False),
        (False, False, False),
        (False, True, False),
    ]
    for dismissible, high_stakes, should_reject in cases:
        dlg = _show(qapp, title="Probe", dismissible=dismissible, high_stakes=high_stakes)
        try:
            scrim = dlg.scrim
            QTest.mouseClick(
                scrim,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(2, 2),
            )
            qapp.processEvents()
            # ``DialogCode.Rejected`` is 0, so ``result()`` cannot tell a
            # fresh dialog from a rejected one - visibility can, because a
            # rejected dialog hides itself (done).
            if should_reject:
                assert not dlg.isVisible(), "a dismissible dialog must reject on a dim click"
            else:
                assert dlg.isVisible(), "a high-stakes / no-dismiss dialog must survive a dim click"
                assert dlg._freed is False
        finally:
            _close(qapp, dlg)


def test_close_mark_hides_for_high_stakes_or_no_dismiss(qapp):
    """The quiet 28x28 close mark exists only when dismissal is on offer."""
    standard = _show(qapp, title="Probe")
    mark = standard.close_mark
    assert mark is not None, "a dismissible dialog needs its close mark"
    assert mark.isVisible()
    assert mark.accessibleName(), "the close mark needs an accessible name"
    assert mark.toolTip(), "the close mark needs a tooltip"
    try:
        QTest.mouseClick(mark, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert not standard.isVisible(), "the close mark must dismiss the dialog"
    finally:
        _close(qapp, standard)

    for high_stakes, dismissible in ((True, True), (False, False)):
        dlg = _show(
            qapp,
            title="Probe",
            high_stakes=high_stakes,
            dismissible=dismissible,
        )
        try:
            assert dlg.close_mark is None, (
                f"no close mark for high_stakes={high_stakes}, "
                f"dismissible={dismissible}: dismissal is kept explicit"
            )
        finally:
            _close(qapp, dlg)


def test_focus_returns_to_the_trigger_on_close(qapp):
    """Closing the dialog hands focus back to the widget that opened it."""
    host = QWidget()
    layout = QVBoxLayout(host)
    trigger = QPushButton("trigger")
    layout.addWidget(trigger)
    host.show()
    for _ in range(5):
        qapp.processEvents()
    QTest.mouseClick(trigger, Qt.MouseButton.LeftButton, pos=QPoint(1, 1))
    for _ in range(3):
        qapp.processEvents()
    try:
        assert trigger.hasFocus(), "precondition: the trigger holds focus"

        dlg = _show(qapp, host, trigger=trigger, title="Probe")
        QTest.keyClick(dlg, Qt.Key.Key_Escape)
        for _ in range(5):
            qapp.processEvents()
        # Offscreen has no window manager to re-activate the parent when the
        # modal hides, so mirror that step before checking where focus went.
        host.activateWindow()
        for _ in range(5):
            qapp.processEvents()
        assert trigger.hasFocus(), "a rejected dialog must restore the trigger's focus"
        _close(qapp, dlg)
    finally:
        host.close()
        host.deleteLater()


# --- Lifetime -----------------------------------------------------------


def test_done_alone_does_not_schedule_free(qapp):
    """``done()`` only restores focus; deleting is close()'s or exec()'s job.

    The shell's lifetime contract is that a dialog frees itself on
    ``closeEvent`` and on ``exec()`` end - not on every accepted result.
    A call site that only rejects leaves the dialog hidden but valid, so
    a later ``AppDialog(...).exec()`` on the same object cannot touch a
    freed wrapper.
    """
    dlg = _show(qapp, title="Probe")
    try:
        dlg.reject()
        qapp.processEvents()
        assert dlg.result() == QDialog.DialogCode.Rejected
        assert dlg._freed is False, "reject must not delete the dialog by itself"
        assert isValid(dlg), "the dialog must stay alive after a plain reject()"
    finally:
        _close(qapp, dlg)


def test_close_deletes_the_dialog(qapp):
    """``close()`` schedules the dialog's own deletion (delete-on-close)."""
    dlg = _show(qapp, title="Probe")
    assert isValid(dlg)
    dlg.close()
    assert dlg._freed is True, "closeEvent must schedule the free"
    _flush_deferred(qapp)
    assert not isValid(dlg), "the closed dialog must actually be deleted"


def test_exec_end_deletes_the_dialog(qapp):
    """An ``exec()`` dialog frees itself when its loop ends (delete-on-exec)."""
    from ui.widgets import AppDialog

    dlg = AppDialog(title="Probe")
    QTimer.singleShot(0, dlg.accept)
    dlg.exec()
    assert dlg.result() == QDialog.DialogCode.Accepted
    assert dlg._freed is True, "exec() end must schedule the free"
    _flush_deferred(qapp)
    assert not isValid(dlg), "the exec'd dialog must not survive its loop"


# --- Geometry ------------------------------------------------------------


def test_dialog_spans_and_centres_on_the_app_window(qapp):
    """The stage, dim and surface cover the app window, not the screen (dv-srle).

    The dialog opens over the top-level window that raised it: the dim
    must not spill across the monitor, and the surface must hang on the
    window's own centre.
    """
    screen = qapp.primaryScreen().availableGeometry()
    host = QWidget()
    host.setGeometry(
        screen.x() + 60,
        screen.y() + 40,
        min(620, screen.width() - 120),
        min(480, screen.height() - 80),
    )
    host.show()
    qapp.processEvents()
    try:
        window_rect = host.geometry()
        dlg = _show(qapp, host, title="Probe")
        try:
            assert dlg.geometry() == window_rect, (
                "the stage must span the app window, not the screen"
            )
            assert dlg.scrim.size() == window_rect.size(), (
                "the dim must cover exactly the app window"
            )
            assert not dlg.geometry().contains(QPoint(window_rect.x() - 1, window_rect.y() - 1)), (
                "the dim must not extend past the window's edge"
            )
            centre = dlg.surface.geometry().center()
            assert abs(centre.x() - window_rect.width() // 2) <= 1
            assert abs(centre.y() - window_rect.height() // 2) <= 1
        finally:
            _close(qapp, dlg)
    finally:
        host.close()
        host.deleteLater()


# --- Footer -------------------------------------------------------------


def test_footer_reads_hint_secondary_then_primary(qapp):
    """Actions line up left to right: hint, secondary, primary, dangerous."""
    from ui import theme
    from ui.widgets import AppDialog

    dlg = AppDialog(title="Probe")
    dlg.add_footer_action("Cancel", kind="secondary")
    primary = dlg.add_footer_action("Confirm", kind="primary", default=True)
    dangerous = dlg.add_footer_action("Delete", dangerous=True)
    dlg.set_footer_hint("Quiet note")
    layout = dlg._footer_layout
    try:
        assert dlg._hint is not None
        assert layout.indexOf(dlg._hint) == 0, "the hint sits on the far left"
        assert layout.indexOf(primary) >= 1
        assert layout.indexOf(primary) < layout.indexOf(dangerous), (
            "primary reads before an extra dangerous action"
        )
        assert primary.isDefault(), "the default (Enter) action is the primary one"
        assert theme.role("STATE_ERROR_BG", theme.ACTIVE_THEME) in dangerous.styleSheet(), (
            "a dangerous action must wear the destructive sheet"
        )
    finally:
        _close(qapp, dlg)


def test_footer_actions_are_right_aligned(qapp):
    """The actions group at the footer's right edge; the hint stays left (dv-nix0)."""
    from ui.widgets import AppDialog

    dlg = AppDialog(title="Probe")
    secondary = dlg.add_footer_action("Cancel", kind="secondary")
    primary = dlg.add_footer_action("Confirm", kind="primary", default=True)
    dlg.set_footer_hint("Quiet note")
    dlg.show()
    for _ in range(3):
        qapp.processEvents()
    try:
        layout = dlg._footer_layout
        spacer = layout.itemAt(1)
        assert spacer is not None, "the stretch must be present"
        assert spacer.spacerItem() is not None, (
            "a stretch must hold the hint left and the actions right"
        )
        hint = dlg._hint
        assert hint is not None, "the footer carries a hint label"
        assert layout.indexOf(hint) == 0, "the hint stays on the far left"
        assert layout.indexOf(secondary) < layout.indexOf(primary), (
            "secondary reads before primary, left to right"
        )
        gap = dlg.footer.width() - (primary.x() + primary.width())
        assert 0 <= gap <= 16, f"the primary must hug the footer's right edge (gap={gap})"
        spacing = layout.spacing()
        assert 0 <= primary.x() - (secondary.x() + secondary.width()) <= spacing, (
            "the secondary must sit immediately left of the primary (within the layout spacing)"
        )
    finally:
        _close(qapp, dlg)


# --- Theme --------------------------------------------------------------


def test_app_dialog_scoped_sheets_follow_a_live_switch(qapp):
    """A switch repaints the shell's own sheets without a rebuild.

    Scoped sheets are the kit's rule for widgets that paint their own
    face, and the dialog is one of them: the surface, the dim, the close
    mark, the footer band and a dangerous action all live in their own
    sheets, so ``apply_theme(..., retheme=True)`` must follow them the
    same way it follows a card or a button.
    """
    from ui import theme
    from ui.widgets import AppDialog

    theme.set_active_theme("light")
    theme.apply_theme(qapp, "light", retheme=True)
    host = QWidget()
    host.resize(300, 200)
    host.show()
    qapp.processEvents()
    dlg = AppDialog(host, title="Probe", desc="Desc")
    primary = dlg.add_footer_action("Confirm", kind="primary")
    dangerous = dlg.add_footer_action("Delete", dangerous=True)
    dlg.show()
    qapp.processEvents()
    mark = dlg.close_mark
    assert mark is not None, "a standard dialog needs its close mark"
    try:
        surface_light = dlg.surface.styleSheet()
        body_light = dlg.body.styleSheet()
        footer_light = dlg.footer.styleSheet()
        closes_light = mark.styleSheet()
        assert theme.role("DIALOG_SURFACE", "light") in surface_light
        assert theme.role("DIALOG_SURFACE", "light") in body_light, (
            "the body window must paint DIALOG_SURFACE, not the page colour (dv-wvbd)"
        )

        theme.set_active_theme("dark")
        theme.apply_theme(qapp, "dark", retheme=True)

        assert dlg.surface.styleSheet() != surface_light
        assert theme.role("DIALOG_SURFACE", "dark") in dlg.surface.styleSheet()
        assert theme.role("DIALOG_SURFACE", "dark") in dlg.body.styleSheet(), (
            "the body window must repaint DIALOG_SURFACE on a live switch (dv-wvbd)"
        )
        assert body_light != dlg.body.styleSheet()
        assert theme.role("DIALOG_FOOTER", "dark") in dlg.footer.styleSheet()
        assert footer_light != dlg.footer.styleSheet()
        assert mark.styleSheet() != closes_light
        assert theme.role("DIALOG_HOVER", "dark") in mark.styleSheet()
        assert theme.role("STATE_ERROR_BG", "dark") in dangerous.styleSheet()
        assert theme.role("ACCENT_PRIMARY", "dark") in primary.styleSheet()

        theme.set_active_theme("light")
        theme.apply_theme(qapp, "light", retheme=True)
        assert theme.role("DIALOG_SURFACE", "light") in dlg.surface.styleSheet()
        assert theme.role("DIALOG_SURFACE", "light") in dlg.body.styleSheet()
        assert theme.role("STATE_ERROR_BG", "light") in dangerous.styleSheet()
    finally:
        _close(qapp, dlg)
        host.close()
        host.deleteLater()
        theme.set_active_theme("light")
        theme.apply_theme(qapp, "light", retheme=True)


def test_dialog_text_is_selectable_with_the_themed_selection(qapp):
    """Dialog words can be copied; the selection follows the theme (dv-wvbd).

    The shell's static labels - title, description, body copy and the
    footer hint - are selectable (mouse and keyboard), so a curator can
    copy a citation or an error message out of a dialog. The selection is
    painted from the role table, not the system default (which renders as
    a black box behind the text on a dark palette).
    """
    from ui import theme
    from ui.widgets import AppDialog

    theme.set_active_theme("dark")
    theme.apply_theme(qapp, "dark", retheme=True)
    host = QWidget()
    host.resize(320, 220)
    host.show()
    qapp.processEvents()
    dlg = AppDialog(host, title="Delete permanently", desc="This cannot be undone.")
    dlg.set_body(QLabel("Body copy the curator should read before deciding."))
    assert dlg._body_container is not None
    body_label = dlg._body_container.findChild(QLabel)
    dlg.add_footer_action("Cancel", kind="secondary")
    dlg.set_footer_hint("Quiet note on the footer.")
    dlg.show()
    qapp.processEvents()
    try:
        for label, where in (
            (dlg.title_label, "title"),
            (dlg.desc_label, "description"),
            (body_label, "body"),
            (dlg._hint, "footer hint"),
        ):
            assert label is not None, f"the {where} label must exist"
            flags = label.textInteractionFlags()
            assert flags & Qt.TextInteractionFlag.TextSelectableByMouse, (
                f"the {where} label must be mouse-selectable"
            )
            assert flags & Qt.TextInteractionFlag.TextSelectableByKeyboard, (
                f"the {where} label must be keyboard-selectable"
            )
            highlighted = label.palette().color(QPalette.ColorRole.Highlight)
            assert QColor(highlighted) == QColor(theme.role("ACCENT_TINT", "dark")), (
                f"the {where} label's selection must use the themed tint, "
                f"got {highlighted.name()} vs {theme.role('ACCENT_TINT', 'dark')}"
            )
    finally:
        _close(qapp, dlg)
        host.close()
        host.deleteLater()
        theme.set_active_theme("light")
        theme.apply_theme(qapp, "light", retheme=True)


# --- Themed input prompts (dv-exn7) --------------------------------------


def _footer_button(dlg, object_name: str) -> QPushButton | None:
    """Find the running modal's footer action wearing ``object_name``."""
    return next(
        (b for b in dlg.findChildren(QPushButton) if b.objectName() == object_name),
        None,
    )


def test_ask_text_returns_the_typed_value_and_names_the_window(qapp):
    """The themed single-line prompt: distinct title, visible label, typed answer."""
    from ui import dialogs

    seen: dict[str, object] = {}
    errors: list[BaseException] = []

    def _answer() -> None:
        try:
            dlg = QApplication.activeModalWidget()
            seen["modal"] = dlg is not None
            if dlg is None:
                return
            seen["title"] = dlg.windowTitle()
            label = dlg.findChild(QLabel, "LabelStrongSM")
            seen["label_text"] = label.text() if label is not None else None
            seen["label_visible"] = bool(label is not None and label.isVisible())
            edit = dlg.findChild(QLineEdit)
            seen["has_edit"] = edit is not None
            if edit is not None:
                edit.setText("Borealis back-up")
            ok = _footer_button(dlg, "PrimaryButton")
            seen["has_ok"] = ok is not None
            if ok is not None:
                ok.click()
        except BaseException as exc:  # pragma: no cover - failure path
            errors.append(exc)

    QTimer.singleShot(0, _answer)
    value = dialogs.ask_text(None, "Name this preset", "Preset name")
    assert not errors, errors
    assert seen.get("modal") is True, "the prompt must be the running modal"
    assert seen.get("title") == "Name this preset"
    assert seen.get("label_text") == "Preset name"
    assert seen.get("label_visible") is True, "the field label must be on screen"
    assert seen.get("has_edit") is True
    assert seen.get("has_ok") is True
    assert seen.get("title") != seen.get("label_text"), (
        "the window title must name the prompt apart from the field (dv-4unc)"
    )
    assert value == "Borealis back-up"
    _flush_deferred(qapp)


def test_ask_text_returns_none_on_cancel(qapp):
    """Cancel (and only OK) dismisses the themed prompt with ``None``."""
    from ui import dialogs

    cancelled: list[bool] = []

    def _cancel() -> None:
        dlg = QApplication.activeModalWidget()
        if dlg is None:
            return
        cancel = _footer_button(dlg, "SecondaryButton")
        cancelled.append(cancel is not None)
        if cancel is not None:
            cancel.click()

    QTimer.singleShot(0, _cancel)
    value = dialogs.ask_text(None, "Name this preset", "Preset name")
    assert cancelled == [True], "the prompt must carry a Cancel action"
    assert value is None, "a rejected prompt must hand back None"
    _flush_deferred(qapp)


def test_ask_multiline_returns_the_typed_value(qapp):
    """The themed multi-line prompt returns the block the curator typed."""
    from ui import dialogs

    def _answer() -> None:
        dlg = QApplication.activeModalWidget()
        if dlg is None:
            return
        edit = dlg.findChild(QTextEdit)
        if edit is not None:
            edit.setPlainText("looks fine manually")
        ok = _footer_button(dlg, "PrimaryButton")
        if ok is not None:
            ok.click()

    QTimer.singleShot(0, _answer)
    value = dialogs.ask_multiline(None, "Disposition note", "Note")
    assert value == "looks fine manually"
    _flush_deferred(qapp)
