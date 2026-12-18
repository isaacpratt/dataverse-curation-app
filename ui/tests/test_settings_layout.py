"""Settings tabs: one rhythm, section order per mockup (dv-sf2d).

The geometry itself is proven by tools/probes/probe_settings_layout.py;
this unit suite pins the contract the probe re-checks: the shared
spacing constants from the mockups, the heading font scale, and the
section order each tab's mockup specifies.
"""

from typing import Any

import pytest


def _expected_orders() -> dict[str, list[str]]:
    from ui.i18n import t

    return {
        "connection": [
            t("settings.sections.dataverse"),
            t("settings.sections.identity"),
            t("settings.sections.workspace"),
            t("settings.sections.appearance"),
        ],
        "libraries": [
            t("settings.extensions.libraries"),
            t("settings.extensions.external_tools"),
        ],
        "help": [t("help.docs_heading"), t("help.problem_heading"), t("help.shortcuts_heading")],
        "about": [t("about.updates.title"), t("about.changelog.title")],
    }


def _page_of(pane: Any, key: str) -> Any:
    if key == "connection":
        return pane._tabs.widget(0)
    if key == "libraries":
        return pane._ext_tab
    if key == "help":
        return pane._help_page
    return pane._about_page


def _section_headings(page: Any) -> list[str]:
    """Section headings of a page, top to bottom."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QLabel

    headings = [
        lbl
        for lbl in page.findChildren(QLabel)
        if bool(lbl.property("sectionHeading")) and lbl.objectName() in {"HeadlineLG", "HeadlineMD"}
    ]
    headings.sort(key=lambda lbl: lbl.mapTo(page, QPoint(0, 0)).y())
    return [lbl.text() for lbl in headings]


def test_spacing_constants_match_the_mockup():
    from ui.theme import FIELD_GAP, HINT_GAP, SECTION_GAP

    assert SECTION_GAP == 16, SECTION_GAP
    assert FIELD_GAP == 12, FIELD_GAP
    assert HINT_GAP == 4, HINT_GAP


def test_heading_tokens_match_the_mockup_scale():
    from ui.theme import FONT_BODY, FONT_HEADLINE, FONT_SMALL, FONT_TITLE

    # Fraunces 22px page title, 16px section headings, Inter
    # 13px body, 12px semibold labels and buttons.
    assert FONT_HEADLINE == 22
    assert FONT_TITLE == 16
    assert FONT_BODY == 13
    assert FONT_SMALL == 12


@pytest.fixture
def pane(qapp, tmp_path, monkeypatch):
    from curation.config import Config
    from ui.settings_dialog import SettingsPane

    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self, **_kw: None)
    cfg = Config()
    cfg.app.workspace = tmp_path
    widget = SettingsPane(cfg)
    widget.resize(1152, 860)
    yield widget
    widget.close()
    widget.deleteLater()


@pytest.mark.parametrize("key", ["connection", "libraries", "help", "about"])
def test_section_order_matches_the_mockup(pane, qapp, key):
    expected = _expected_orders()[key]
    pane.select_page(key)
    for _ in range(5):
        qapp.processEvents()
    headings = _section_headings(_page_of(pane, key))
    assert headings == expected, f"{key}: expected {expected!r}, got {headings!r}"


def test_no_tab_mixes_heading_sizes(pane, qapp):
    """Each tab uses the one heading scale.

    16px (HeadlineMD) section headings inside the pages (the 22px page
    title lives in the card band, not on a tab page).
    """
    from PySide6.QtWidgets import QLabel

    for key in _expected_orders():
        pane.select_page(key)
        for _ in range(5):
            qapp.processEvents()
        sizes = {
            lbl.objectName()
            for lbl in _page_of(pane, key).findChildren(QLabel)
            if bool(lbl.property("sectionHeading"))
        }
        assert sizes == {"HeadlineMD"}, f"{key}: heading tokens {sizes}"


def test_section_headings_carry_the_shared_marker(pane, qapp):
    """The section helpers mark their labels.

    So the probe (and this suite) can tell a section heading from a
    caption or body label.
    """
    from PySide6.QtWidgets import QLabel

    for key in _expected_orders():
        pane.select_page(key)
        for _ in range(5):
            qapp.processEvents()
        page = _page_of(pane, key)
        marked = [lbl for lbl in page.findChildren(QLabel) if bool(lbl.property("sectionHeading"))]
        assert marked, f"{key}: no section heading carries the marker"
        for lbl in marked:
            assert lbl.objectName() in {"HeadlineLG", "HeadlineMD"}
