"""Selectable message dialogs — replacement for QMessageBox with copyable text."""

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ui.i18n import t
from ui.theme import (
    STATE_ERROR_GRAPHIC,
    STATE_WARNING_GRAPHIC,
)
from ui.widgets import (
    AppDialog,
    make_field_label,
    make_line_edit,
    make_multiline_input,
)

_ICON_COLORS = {
    "triangle-alert": STATE_WARNING_GRAPHIC,
    "octagon-x": STATE_ERROR_GRAPHIC,
}

# Plain-language rewrites for the failures workers actually raise. Matched
# against the whole worker message (exception + traceback), case-insensitive.
# Each entry carries the catalogue key for its headline.
_NETWORK_HINTS = (
    (
        ("[refusal: terms_required]",),
        "dialogs.network.terms_required",
    ),
    (
        ("[refusal: restricted_file]",),
        "dialogs.network.restricted_file",
    ),
    (
        ("[refusal: download_not_permitted]", "[refusal: permission_denied]"),
        "dialogs.network.download_not_permitted",
    ),
    (
        (
            "max retries exceeded",
            "failed to establish a new connection",
            "name or service not known",
            "getaddrinfo",
            "network is unreachable",
            "temporary failure in name resolution",
            "connection refused",
            "connectionreset",
            "connection aborted",
        ),
        "dialogs.network.unreachable",
    ),
    (
        ("timed out", "timeout"),
        "dialogs.network.timeout",
    ),
    (
        (
            "rejected the guestbook response",
            "guestbook response entry is required",
            "guestbookresponse",
        ),
        "dialogs.network.guestbook_rejected",
    ),
    (
        ("guestbook",),
        "dialogs.network.guestbook_missing",
    ),
    (
        (
            "401",
            "403",
            "unauthorized",
            "forbidden",
            "invalid api token",
            "api token",
            "authentication",
        ),
        "dialogs.network.auth",
    ),
    (
        ("404", "not found", "no route to host"),
        "dialogs.network.not_found",
    ),
    (
        ("ssl", "certificate", "handshake"),
        "dialogs.network.ssl",
    ),
)


def describe_error(msg: str) -> tuple[str, str]:
    """Split a raw worker error into (plain-language headline, technical details).

    Workers emit ``str(exc) + traceback``; users need the problem and the fix,
    the traceback stays copyable underneath for bug reports.
    """
    raw = (msg or "").strip()
    low = raw.lower()
    for needles, key in _NETWORK_HINTS:
        if any(n in low for n in needles):
            return t(key), raw
    first_line = raw.splitlines()[0].strip() if raw else ""
    if not first_line:
        return t("dialogs.generic_error"), raw
    if len(first_line) > 200:
        first_line = first_line[:197] + "..."
    return first_line, raw


def _show(
    parent: QWidget | None,
    title: str,
    text: str,
    icon: str = "",
    details: str = "",
    retry: Callable[[], None] | None = None,
) -> None:
    """Show a modal message on the shared dialog shell.

    The message stays copyable, long text and technical details render in
    scrollable read-only fields, and an optional ``retry`` runs only after
    the exec loop ends with Retry pressed.
    """
    from ui.icons import icon_label as _dlg_icon

    dlg = AppDialog(parent, title=title, width="wide")

    body = QWidget()
    lay = QVBoxLayout(body)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    if icon:
        try:
            glyph = _dlg_icon(icon, size=18, color=_ICON_COLORS.get(icon))
        except Exception:
            glyph = None
        if glyph is not None:
            icon_row = QHBoxLayout()
            icon_row.setSpacing(8)
            icon_row.addWidget(glyph)
            icon_row.addStretch(1)
            lay.addLayout(icon_row)

    # User-actionable message first; technical details collapsible below.
    if len(text) < 800 and "\n" not in text:
        label = QLabel(text)
        label.setWordWrap(True)
        label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        lay.addWidget(label)
    else:
        edit = make_multiline_input(read_only=True, fixed=False)
        edit.setPlainText(text)
        edit.setMinimumHeight(120 if details else 160)
        lay.addWidget(edit)
    if details:
        det = make_multiline_input(
            t("dialogs.technical_details"), read_only=True, fixed=False, min_height=120
        )
        det.setPlainText(details)
        det.setPlaceholderText(t("dialogs.technical_details"))
        lay.addWidget(det)
    dlg.set_body(body)

    state = {"retry": False}
    if retry is not None:

        def _on_retry() -> None:
            state["retry"] = True
            dlg.accept()

        dlg.add_footer_action(t("dialogs.retry"), kind="secondary", on_click=_on_retry)
    # OK is the only Enter target; Retry (present only with a retry hook)
    # must be pressed directly, so it never fires by accident.
    dlg.add_footer_action(t("dialogs.ok"), kind="primary", default=True, on_click=dlg.accept)

    dlg.exec()
    if state["retry"] and retry is not None:
        retry()


def show_warning(
    parent: QWidget | None,
    title: str,
    text: str,
    details: str = "",
    retry: Callable[[], None] | None = None,
) -> None:
    """Non-blocking warning dialog with copyable details."""
    _show(parent, title, text, "triangle-alert", details, retry)


def show_critical(
    parent: QWidget | None,
    title: str,
    text: str,
    details: str = "",
    retry: Callable[[], None] | None = None,
) -> None:
    """Blocking error dialog with copyable details and optional retry."""
    _show(parent, title, text, "octagon-x", details, retry)


def show_info(
    parent: QWidget | None,
    title: str,
    text: str,
    details: str = "",
    retry: Callable[[], None] | None = None,
) -> None:
    """Informational dialog with copyable details.

    No lead-in glyph: an info (i) above the copy is dead chrome — the
    message itself is the content — so the body starts at the text. The
    warning and critical dialogs keep their severity glyphs (dv-z52k).
    """
    _show(parent, title, text, "", details, retry)


def confirm(parent: QWidget | None, title: str, text: str, *, confirm_label: str = "") -> bool:
    """Yes/No confirmation for destructive actions. Defaults to No (Cancel).

    The dialog is the shell's high-stakes flavour: no close mark and no
    backdrop dismissal, so the destructive decision stays explicit. Enter
    and Esc both land on the safe answer (Cancel); the affirmative action
    wears the destructive face and comes last. Any rejection — Esc, the
    safe action — returns False.
    """
    confirm_label = confirm_label or t("common.delete")

    dlg = AppDialog(parent, title=title, high_stakes=True)
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextInteractionFlags(
        Qt.TextInteractionFlag.TextSelectableByMouse
        | Qt.TextInteractionFlag.TextSelectableByKeyboard
    )
    dlg.set_body(label)
    # The safe answer is the default: the safe answer is one keystroke away,
    # and the affirmative wears the destructive face, last. Both actions
    # must close the dialog: the shell never dismisses on its own, so each
    # button connects its owner close (reject for the safe answer, accept
    # for the destructive affirmative) or a mouse click would leave the
    # dialog open and confirm() could never return True (dv-aljl).
    dlg.add_footer_action(t("common.cancel"), kind="secondary", default=True, on_click=dlg.reject)
    dlg.add_footer_action(confirm_label, dangerous=True, on_click=dlg.accept)
    return dlg.exec() == QDialog.DialogCode.Accepted


def ask_text(
    parent: QWidget | None,
    title: str,
    label: str,
    *,
    initial: str = "",
) -> str | None:
    """Prompt for one line of text on the shared dialog shell (dv-exn7).

    The themed answer to ``QInputDialog.getText``: a kit field label
    over a kit line edit on the AppDialog shell, so the prompt wears the
    active theme instead of the platform's native input dialog. Returns
    the typed text on OK (possibly empty - call sites check
    ``.strip()``), ``None`` on any rejection. Esc, the close mark and
    Cancel all reject; OK is the default (Enter).
    """
    dlg = AppDialog(parent, title=title)
    # The shell surface is frameless, but the window title still names
    # the prompt for task-switching and screen readers.
    dlg.setWindowTitle(title)
    body = QWidget()
    lay = QVBoxLayout(body)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    lay.addWidget(make_field_label(label))
    edit = make_line_edit()
    edit.setText(initial)
    if initial:
        edit.selectAll()
    lay.addWidget(edit)
    dlg.set_body(body)
    dlg.add_footer_action(t("common.cancel"), kind="secondary", on_click=dlg.reject)
    ok = dlg.add_footer_action(t("dialogs.ok"), kind="primary", default=True, on_click=dlg.accept)
    ok.setFocus()
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    return edit.text()


def ask_multiline(
    parent: QWidget | None,
    title: str,
    label: str,
    *,
    initial: str = "",
) -> str | None:
    """Prompt for a block of text on the shared dialog shell (dv-exn7).

    The themed answer to ``QInputDialog.getMultiLineText``: a kit field
    label over a kit multi-line input on the AppDialog shell. Returns
    the typed text on OK (possibly empty), ``None`` on any rejection.
    """
    dlg = AppDialog(parent, title=title)
    dlg.setWindowTitle(title)
    body = QWidget()
    lay = QVBoxLayout(body)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    lay.addWidget(make_field_label(label))
    edit = make_multiline_input(fixed=False, min_height=120)
    edit.setPlainText(initial)
    lay.addWidget(edit)
    dlg.set_body(body)
    dlg.add_footer_action(t("common.cancel"), kind="secondary", on_click=dlg.reject)
    ok = dlg.add_footer_action(t("dialogs.ok"), kind="primary", default=True, on_click=dlg.accept)
    ok.setFocus()
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    return edit.toPlainText()
