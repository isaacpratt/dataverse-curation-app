"""Content-rule dialog tests (dv-iwks / dv-brck).

The add/edit rule dialog lives on the shared ``AppDialog`` shell: a
header (title + description), the form body, and a Cancel / OK footer.
Label and Pattern are validated inline — OK with an empty label or
pattern keeps the dialog open with a ``DangerSM`` caption instead of
closing and popping a late warning, so the call sites carry no
post-close ``show_warning`` fallback any more (dv-kvjv foundation:
``AppDialog`` frees itself when its modal loop ends).
"""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog
from shiboken6 import isValid

from ui.i18n import t


def _find_dialog() -> Any:
    """Return the live ContentRuleDialog in the widget tree, if any."""
    from ui.review_config import ContentRuleDialog

    for widget in QApplication.allWidgets():
        if isinstance(widget, ContentRuleDialog) and isValid(widget):
            return widget
    return None


def _select_row_by_id(rc, rid: str) -> None:
    """Select the content-list row whose UserRole id is ``rid``."""
    for row in range(rc._content_list.count()):
        if rc._content_list.item(row).data(Qt.ItemDataRole.UserRole) == rid:
            rc._content_list.setCurrentRow(row)
            return
    raise AssertionError(f"no content row for id {rid!r}")


def _leftover_content_dialogs() -> list[Any]:
    """Live ContentRuleDialog instances in the tree, if any (dv-kvjv leak)."""
    from ui.review_config import ContentRuleDialog

    return [
        widget
        for widget in QApplication.allWidgets()
        if isinstance(widget, ContentRuleDialog) and isValid(widget)
    ]


def _flush_deferred(qapp) -> None:
    """Run posted DeferredDelete events (see test_workspace_change)."""
    from PySide6.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()


def _current_rules(rc) -> list[dict[str, Any]]:
    return [r for r in (rc._current_ruleset().get("content_rules") or []) if isinstance(r, dict)]


def _seed_content_rule(rc, rule: dict[str, Any]) -> dict[str, Any]:
    """Append one content rule, refresh the list and select its row."""
    rules: list[dict[str, Any]] = rc._current_ruleset().setdefault("content_rules", [])
    rules.append(rule)
    rc._refresh_content_list()
    rc._content_list.setCurrentRow(len(rules) - 1)
    return rule


def _fail_if_warning(monkeypatch) -> None:
    """Replace show_warning with a fail-if-called recorder (see task)."""
    monkeypatch.setattr(
        "ui.review_config.show_warning",
        lambda *_a, **_k: pytest.fail("show_warning must not be reachable after inline validation"),
    )


# ------------------------------------------------------------------ dialog


def test_empty_fields_keep_the_dialog_open_with_an_inline_error(qapp):
    """OK on an empty label/pattern must not accept; the caption shows why."""
    from ui.review_config import ContentRuleDialog

    dlg = ContentRuleDialog(None)
    assert dlg._label.text() == ""
    assert dlg._pattern.text() == ""
    assert dlg._error.isHidden(), "the error caption starts hidden"
    dlg.accept()
    assert dlg.result() != QDialog.DialogCode.Accepted, "empty fields must not close"
    assert not dlg._error.isHidden(), "the validation caption becomes visible"
    assert dlg._error.text() == t("review.messages.label_pattern_required")
    dlg.deleteLater()


def test_missing_only_the_pattern_is_still_invalid(qapp):
    from ui.review_config import ContentRuleDialog

    dlg = ContentRuleDialog(None)
    dlg._label.setText("README")
    dlg.accept()
    assert dlg.result() != QDialog.DialogCode.Accepted
    assert not dlg._error.isHidden()
    dlg.deleteLater()


def test_filling_both_fields_accepts_and_builds_the_rule(qapp):
    """Both required fields filled → accept closes and result_rule yields it."""
    from ui.review_config import ContentRuleDialog

    dlg = ContentRuleDialog(None)
    dlg._label.setText("README")
    dlg._pattern.setText("readme*")
    dlg.accept()
    assert dlg.result() == QDialog.DialogCode.Accepted
    assert dlg._error.isHidden()
    rule = dlg.result_rule()
    assert rule["label"] == "README"
    assert rule["pattern"] == "readme*"
    assert rule["scope"] == ["filenames"]
    assert rule["id"]
    dlg.deleteLater()


def test_existing_values_prefill_the_form(qapp):
    from ui.review_config import ContentRuleDialog

    rule = {
        "label": "Funding",
        "pattern": "\\bCC-BY\\b",
        "level": "optional",
        "scope": ["metadata"],
        "match": "regex",
        "case_sensitive": True,
        "response_template": "Please add funding.",
    }
    dlg = ContentRuleDialog(None, rule)
    assert dlg._label.text() == "Funding"
    assert dlg._pattern.text() == "\\bCC-BY\\b"
    assert dlg._level.currentData() == "optional"
    assert dlg._cb_meta.isChecked()
    assert dlg._match.currentData() == "regex"
    assert dlg._case.isChecked()
    assert dlg._template.toPlainText() == "Please add funding."
    dlg.deleteLater()


def test_exec_cycle_leaves_no_qdialog_children(qapp):
    """An exec/accept cycle frees the dialog (dv-kvjv foundation)."""
    from ui.review_config import ContentRuleDialog

    dlg = ContentRuleDialog(None)

    def drive() -> None:
        dlg._label.setText("README")
        dlg._pattern.setText("readme*")
        dlg.accept()

    QTimer.singleShot(0, drive)
    dlg.exec()
    assert dlg._freed is True, "exec() end must schedule the free"
    _flush_deferred(qapp)
    assert not isValid(dlg), "the dialog must not survive its loop"
    assert _leftover_content_dialogs() == [], "no ContentRuleDialog may survive the cycle"


# ------------------------------------------------------------------ callers


def test_on_content_add_appends_the_rule_without_warning(win, qapp, monkeypatch):
    """Add accepts → the rule lands; show_warning is never called."""
    _fail_if_warning(monkeypatch)
    win._show_review_config()
    rc = win._review_config
    before = len(_current_rules(rc))

    def drive() -> None:
        dlg = _find_dialog()
        assert dlg is not None, "the add dialog opened"
        dlg._label.setText("Funding acknowledgment")
        dlg._pattern.setText("funding")
        dlg.accept()

    QTimer.singleShot(0, drive)
    rc._on_content_add()
    rules = _current_rules(rc)
    assert len(rules) == before + 1, "the accepted rule is appended once"
    assert rules[-1]["label"] == "Funding acknowledgment"
    assert rules[-1]["pattern"] == "funding"


def test_on_content_add_blank_first_keeps_the_dialog_open(win, qapp, monkeypatch):
    """A blank OK keeps the caller's dialog open; editing then completes it."""
    _fail_if_warning(monkeypatch)
    win._show_review_config()
    rc = win._review_config
    before = len(_current_rules(rc))

    def first_pass() -> None:
        dlg = _find_dialog()
        assert dlg is not None
        dlg.accept()  # empty → the guard keeps the modal loop running
        assert dlg.result() != QDialog.DialogCode.Accepted
        assert not dlg._error.isHidden(), "the reason is shown inside the dialog"
        dlg._label.setText("Late entry")
        dlg._pattern.setText("late*")
        QTimer.singleShot(0, dlg.accept)

    QTimer.singleShot(0, first_pass)
    rc._on_content_add()  # returns only after the second (valid) accept
    rules = _current_rules(rc)
    assert len(rules) == before + 1
    assert rules[-1]["label"] == "Late entry"


def test_on_content_edit_updates_the_rule_without_warning(win, qapp, monkeypatch):
    """Edit accepts → the selected rule updates in place; no show_warning."""
    _fail_if_warning(monkeypatch)
    win._show_review_config()
    rc = win._review_config
    rule = _seed_content_rule(
        rc,
        {
            "id": "seed-rule",
            "label": "Old label",
            "pattern": "old*",
            "level": "required",
            "scope": ["filenames"],
            "match": "filename-glob",
            "case_sensitive": False,
            "response_template": "old",
        },
    )

    def drive() -> None:
        dlg = _find_dialog()
        assert dlg is not None, "the edit dialog opened"
        assert dlg._label.text() == "Old label", "the edit form prefills"
        dlg._label.setText("New label")
        dlg._pattern.setText("new*")
        dlg.accept()

    QTimer.singleShot(0, drive)
    rc._on_content_edit()
    assert rule["label"] == "New label"
    assert rule["pattern"] == "new*"


def test_caller_cycles_leave_no_qdialog_children(win, qapp, monkeypatch):
    """After add and edit cycles no QDialog survives the caller path."""
    _fail_if_warning(monkeypatch)
    win._show_review_config()
    rc = win._review_config
    _seed_content_rule(
        rc,
        {
            "id": "cleanup-rule",
            "label": "Cleanup",
            "pattern": "x*",
            "level": "required",
            "scope": ["filenames"],
            "match": "filename-glob",
            "case_sensitive": False,
            "response_template": "",
        },
    )

    def drive() -> None:
        dlg = _find_dialog()
        assert dlg is not None
        dlg._label.setText("A")
        dlg._pattern.setText("*")
        dlg.accept()

    QTimer.singleShot(0, drive)
    rc._on_content_add()
    _flush_deferred(qapp)
    # The add cycle refreshed the list and left nothing selected; the edit
    # call site needs its rule row current or it would fall back to the
    # "select a rule first" notice instead of opening the dialog.
    _select_row_by_id(rc, "cleanup-rule")
    QTimer.singleShot(0, drive)
    rc._on_content_edit()
    _flush_deferred(qapp)

    assert _leftover_content_dialogs() == [], "no ContentRuleDialog may survive the caller cycles"
