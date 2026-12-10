"""Review configuration: the Check dropdown and entry-check params (dv-5id).

A field rule may carry the ``looks_correct`` handler with ``params``; the
rules table's Check column (moved there by dv-7zv) switches a field between
checks, and the Response card shows the params panel only while "looks
plausibly correct" is picked. Edits round-trip straight into the rule dict
(JSON on disk), which is what the Response draft evaluates.
"""

import copy
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit


def _type_min(rc, text: str) -> None:
    """Edit the min-length field the way a curator does (type, then Enter)."""
    edit = rc._p_min._spin.findChild(QLineEdit)
    edit.setFocus()
    edit.clear()
    QTest.keyClicks(edit, text)
    QTest.keyClick(edit, Qt.Key.Key_Return)


def _row_combo(rc: Any, block: Any, field: Any, column: Any):
    """Open one field row's dropdown (1 = Level, 2 = Check) and return it."""
    for item in rc._iter_rows():
        data = rc._row_data(item)
        if data.get("block") == block and data.get("field") == field:
            combo = rc._open_cell_editor(item, column)
            assert combo is not None, f"row {block}.{field} has no dropdown in {column}"
            return combo
    raise AssertionError(f"no tree row for {block}.{field}")


def _with_rule(win: Any, qapp: Any, fn: Any):
    """Inject a looks_correct rule, run fn(rc), restore the ruleset after."""
    win._show_review_config()
    win.resize(1440, 900)
    for _ in range(3):
        qapp.processEvents()
    rc = win._review_config
    rs = rc._current_ruleset()
    snapshot = copy.deepcopy(rs.get("field_rules") or [])
    probe = {
        "block": "citation",
        "field": "alternativeUrl",
        "label": "Alternative URL",
        "level": "required",
        "requirement": "Requirement",
        "handler": "looks_correct",
        "params": {"min_length": 10},
        "response_template": "Fix it",
    }
    try:
        rs.setdefault("field_rules", []).append(probe)
        rc._refresh_field_table()
        rc._sel_kind = "field"
        rc._sel_key = rc._rule_sel_key("citation", "alternativeUrl", "looks_correct")
        rc._show_template_for_selection()
        return fn(rc, probe)
    finally:
        rs["field_rules"] = snapshot
        rc._refresh_field_table()
        rc._sel_kind = "field"
        rc._sel_key = ""
        rc._show_template_for_selection()
        # The session-scoped window is shared: leave no dirty marker behind.
        rc._clear_dirty()


def test_params_panel_shows_only_for_looks_correct(win, qapp):
    def _check(rc, probe):
        check = _row_combo(rc, "citation", "alternativeUrl", 2)
        assert check.currentData() == "looks_correct"
        assert not rc._params_panel.isHidden()
        # Switch the check to nonempty: params panel hides, the row stays.
        check.setCurrentIndex(check.findData("nonempty"))
        assert rc._params_panel.isHidden()
        assert probe["handler"] == "nonempty"
        # Params survive the round trip (engine ignores them, JSON keeps them).
        assert probe["params"] == {"min_length": 10}

    _with_rule(win, qapp, _check)


def test_params_round_trip_into_the_rule(win, qapp):
    def _check(rc, probe):
        assert rc._p_min.value() == 10
        _type_min(rc, "50")
        assert probe["params"]["min_length"] == 50

        rc._p_regex.setText(r"^10\.\d+/\S+$")
        rc._p_regex_full.setChecked(True)
        assert probe["params"]["regex"] == r"^10\.\d+/\S+$"
        assert probe["params"]["regex_mode"] == "full"

        rc._p_not_common_placeholders.setChecked(True)
        rc._p_url.setChecked(True)
        assert probe["params"]["not_common_placeholders"] is True
        assert probe["params"]["url"] is True

        # Phrase lists are chip fields: one entry at a time, display order
        # preserved, and both keys survive the JSON round trip.
        rc._p_blocklist.setValues(["todo", "TBD"])
        rc._p_vocab.setValues(["doi", "url"])
        assert probe["params"]["blocklist"] == ["todo", "TBD"]
        assert probe["params"]["controlled_vocabulary"] == ["doi", "url"]

        # Clearing every knob removes params wholesale (fail closed: the
        # engine reports [no entry checks configured]).
        _type_min(rc, "0")
        rc._p_regex.setText("")
        rc._p_regex_full.setChecked(False)
        rc._p_not_common_placeholders.setChecked(False)
        rc._p_url.setChecked(False)
        rc._p_blocklist.setValues([])
        rc._p_vocab.setValues([])
        assert "params" not in probe

    _with_rule(win, qapp, _check)


def test_handler_picker_seeds_a_sensible_default(win, qapp):
    def _check(rc, probe):
        # Start from plain nonempty: params panel hidden, seeded nothing.
        probe["handler"] = "nonempty"
        probe.pop("params", None)
        rc._refresh_field_table()
        rc._sel_key = rc._rule_sel_key("citation", "alternativeUrl", "nonempty")
        rc._show_template_for_selection()
        assert rc._params_panel.isHidden()
        check = _row_combo(rc, "citation", "alternativeUrl", 2)
        check.setCurrentIndex(check.findData("looks_correct"))
        assert probe["handler"] == "looks_correct"
        assert probe["params"] == {"not_common_placeholders": True}
        assert not rc._params_panel.isHidden()

    _with_rule(win, qapp, _check)


def test_engine_reads_what_the_ui_writes(win, qapp):
    import curation.review_rules as rr

    def _check(rc, probe):
        _type_min(rc, "60")
        rc._p_not_common_placeholders.setChecked(True)
        rs = {"field_rules": [probe]}
        meta = {
            "latestVersion": {
                "metadataBlocks": {
                    "citation": {
                        "fields": [
                            {
                                "typeName": "alternativeUrl",
                                "value": "Results of the 2024 soil survey and everything else worth saying here",
                            },
                        ]
                    }
                },
            },
        }
        row = next(
            r
            for r in rr.evaluate_ruleset(meta, rs, [])
            if r["rule_id"] == "field:citation.alternativeUrl:looks_correct"
        )
        assert row["status"] == "complete"
        meta["latestVersion"]["metadataBlocks"]["citation"]["fields"][0]["value"] = (
            "no description yet"
        )
        row = next(
            r
            for r in rr.evaluate_ruleset(meta, rs, [])
            if r["rule_id"] == "field:citation.alternativeUrl:looks_correct"
        )
        assert row["status"] == "incomplete"
        assert "[too short" in row["value"]

    _with_rule(win, qapp, _check)
