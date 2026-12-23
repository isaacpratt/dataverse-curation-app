"""Settings → Extensions: status badges and the Version column (dv-bld, dv-sf2d).

The Status column shows a word plus a badge for every package (never
icon-only); the Version column shows the installed version of detected
packages; external binaries live in their own table.
"""

from typing import Any

import pytest


@pytest.fixture
def pane(qapp, tmp_path, monkeypatch):
    # The probe worker is NOT stubbed here: the version assertions need
    # the real background probe (fake metadata/imports above).
    import builtins
    import importlib.metadata

    from curation.config import Config
    from ui.settings_dialog import SettingsPane

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "h5py":
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    def fake_version(name):
        if name == "pyreadstat":
            return "1.2.3"
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.setattr(importlib.metadata, "version", fake_version)
    # Both external tools report "not found".
    monkeypatch.setattr(SettingsPane, "_detect_tool", staticmethod(lambda key, configured: ""))

    cfg = Config()
    cfg.dataverse.base_url = "https://demo.borealisdata.ca"
    cfg.dataverse.api_token = ""
    cfg.dataverse.collection = "dv"
    cfg.app.workspace = tmp_path
    cfg.app.tesseract = ""
    cfg.app.exiftool = ""
    widget = SettingsPane(cfg)
    widget.resize(1100, 900)
    # The Extensions page is hidden at construction; Qt only lays out the
    # current page, so bring it forward before measuring the table.
    widget.select_page("extensions")
    widget.show()
    # Versions are resolved by a background worker now; wait for it so the
    # assertions see real values rather than the initial placeholder.
    widget._start_probe_worker()
    if widget._probe_worker is not None:
        widget._probe_worker.wait(5000)
    # The done signal is queued; drain events until the version lands. Ten
    # iterations was not enough on a loaded CI worker (intermittent flake).
    for _ in range(100):
        qapp.processEvents()
        if widget._ext_probe_cache.get("pyreadstat", (None, "", ""))[1] == "1.2.3":
            break
    for _ in range(5):
        qapp.processEvents()
    yield widget
    widget.close()
    widget.deleteLater()


def _row(pane: Any, package: Any):
    for row in range(pane.ext_table.rowCount()):
        item = pane.ext_table.item(row, 0)
        if item is not None and item.text() == package:
            return row
        # A URL row's item is an empty placeholder — the name lives in the
        # LinkLabel cell widget, which is the only painted layer (dv-p05t).
        cell = pane.ext_table.cellWidget(row, 0)
        if cell is not None and getattr(cell, "text", lambda: "")() == package:
            return row
    raise AssertionError(f"row for {package!r} not found")


def _status_cell_text(cell: Any) -> str:
    """Return the status text from the badge label in the status host cell."""
    from PySide6.QtWidgets import QLabel

    labels = cell.findChildren(QLabel)
    assert len(labels) == 1, labels
    return str(labels[0].text())


def test_status_badges_and_version_column(pane):
    # pyreadstat: installed (metadata reports 1.2.3) — Status "Installed", Version 1.2.3.
    row = _row(pane, "pyreadstat")
    status_cell = pane.ext_table.cellWidget(row, 1)
    assert status_cell is not None
    assert _status_cell_text(status_cell) == "Installed"
    assert pane.ext_table.item(row, 2).text() == "1.2.3"

    # h5py: not installed — Status "Not installed".
    row = _row(pane, "h5py")
    status_cell = pane.ext_table.cellWidget(row, 1)
    assert status_cell is not None
    assert _status_cell_text(status_cell) == "Not installed"


def test_installed_but_unversioned_package_reads_module_version(pane):
    # chardet imports fine but metadata is faked away: installed (check)
    # with the module's own __version__ instead of a bare dash (dv-lo3l).
    row = _row(pane, "chardet")
    status_cell = pane.ext_table.cellWidget(row, 1)
    assert status_cell is not None
    assert _status_cell_text(status_cell) == "Installed"
    assert pane.ext_table.item(row, 2).text() not in ("", "…")


def test_tools_rows_show_status_and_dash_version(pane):
    for row in range(pane.tools_table.rowCount()):
        status_cell = pane.tools_table.cellWidget(row, 1)
        assert status_cell is not None
        assert _status_cell_text(status_cell) == "Not installed"
        assert pane.tools_table.item(row, 2).text() == "—"


def test_missing_tesseract_used_for_names_the_reduction(pane):
    from ui.i18n import t

    # Both tools are missing in this fixture; the mockup C row for a
    # missing Tesseract replaces its Used-for description.
    assert pane.tools_table.item(0, 3).text() == t("settings.extensions.used_for_tesseract_missing")
    # ExifTool's Used-for is unchanged.
    assert pane.tools_table.item(1, 3).text() == t("settings.extensions.tool_exiftool_desc")


def test_extensions_header_has_version_column(pane):
    headers = [
        pane.ext_table.horizontalHeaderItem(i).text() for i in range(pane.ext_table.columnCount())
    ]
    assert headers == ["Package", "Status", "Version", "Used for", "Action"]


def test_every_row_fits_its_buttons(pane):
    from PySide6.QtWidgets import QPushButton

    table = pane.ext_table
    for row in range(table.rowCount()):
        cell = table.cellWidget(row, 4)
        assert cell is not None, f"row {row} action cell missing"
        buttons = cell.findChildren(QPushButton)
        assert buttons, f"row {row} carries no buttons"
        min_button_h = max(b.sizeHint().height() for b in buttons)
        assert table.rowHeight(row) >= min_button_h + 12, (
            f"row {row} too short for its buttons ({min_button_h}px + 12)"
        )


def test_last_row_is_not_clipped_by_the_table_edge(pane):
    table = pane.ext_table
    last = table.rowCount() - 1
    bottom = table.rowViewportPosition(last) + table.rowHeight(last)
    # Allow small margin for layout rounding (6px observed on Windows offscreen)
    assert bottom <= table.viewport().height() + 10, (
        f"last row bottom {bottom} exceeds viewport height {table.viewport().height()}"
    )


def test_frozen_packages_table_drops_the_action_column(qapp, tmp_path, monkeypatch):
    import sys

    from curation.config import Config
    from ui.settings_dialog import SettingsPane

    # A frozen build cannot pip-install, so the packages table has no
    # Action column: it ends at Used-for (dv-winm).
    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self, **_kw: None)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    cfg = Config()
    cfg.app.workspace = tmp_path
    cfg.app.tesseract = ""
    cfg.app.exiftool = ""
    widget = SettingsPane(cfg)
    try:
        widget._refresh_extensions()
        assert widget._frozen_build is True
        headers = []
        for i in range(widget.ext_table.columnCount()):
            _header_item = widget.ext_table.horizontalHeaderItem(i)
            assert _header_item is not None
            headers.append(_header_item.text())
        assert headers == ["Package", "Status", "Version", "Used for"]
        assert widget.ext_table.rowCount() == len(widget.EXTENSIONS)
        # Column 4 no longer exists for packages; the external-tools table
        # keeps its five columns (Browse… action included).
        for row in range(widget.ext_table.rowCount()):
            assert widget.ext_table.cellWidget(row, 4) is None, f"row {row} has an action cell"
        assert widget.tools_table.columnCount() == 5
    finally:
        widget.close()
        widget.deleteLater()


def test_package_and_tool_names_link_to_their_home_pages(pane):
    from ui.widgets import LinkLabel

    # dv-winm: the package-name cells are clickable accent links whose
    # tooltip names the browser target, so a hover tells the curator where
    # a click goes.
    row = _row(pane, "pyreadstat")
    pkg_link = pane.ext_table.cellWidget(row, 0)
    assert isinstance(pkg_link, LinkLabel)
    assert pkg_link.toolTip() == "https://pypi.org/project/pyreadstat/"

    # External binaries link to their project pages.
    tesseract_link = pane.tools_table.cellWidget(0, 0)
    assert isinstance(tesseract_link, LinkLabel)
    assert tesseract_link.toolTip() == "https://github.com/tesseract-ocr/tesseract"
    exif_link = pane.tools_table.cellWidget(1, 0)
    assert isinstance(exif_link, LinkLabel)
    assert exif_link.toolTip() == "https://exiftool.org/"


def test_name_link_labels_are_the_single_drawn_layer(pane):
    """dv-p05t: the URL rows' name cells hold an empty item beneath the LinkLabel.

    The 13px table face then never paints under the 12px AccentSM label at
    the same origin — the double-draw that read as blurry/overlapping glyphs.
    Non-URL names still live in the item.
    """
    from ui.widgets import LinkLabel

    row = _row(pane, "pyreadstat")
    label = pane.ext_table.cellWidget(row, 0)
    assert isinstance(label, LinkLabel)
    assert pane.ext_table.item(row, 0).text() == ""

    tesseract_link = pane.tools_table.cellWidget(0, 0)
    assert isinstance(tesseract_link, LinkLabel)
    assert pane.tools_table.item(0, 0).text() == ""


def test_version_column_refits_to_the_longest_real_version(pane):
    """dv-p05t: the Version column re-fits to the widest string and re-locks Fixed.

    Once the probe lands real versions, the column must not freeze at the
    placeholder width, which clipped e.g. netCDF4's 1.7.5.1.post1.
    """
    from PySide6.QtWidgets import QHeaderView

    long_version = "1.7.5.1.post1"
    cache = dict(pane._ext_probe_cache)
    cache["netCDF4"] = (True, long_version, "ok")
    pane._on_probe_done(cache)

    fm = pane.ext_table.fontMetrics()
    # The flush-table rule pads each cell "0px 12px" (24px left + right).
    padding = 24
    for row in range(pane.ext_table.rowCount()):
        text = pane.ext_table.item(row, 2).text()
        width = pane.ext_table.columnWidth(2)
        assert fm.horizontalAdvance(text) <= width - padding, (
            f"Version cell {text!r} ({fm.horizontalAdvance(text)}px) "
            f"clipped by a {width}px column (padding {padding}px)"
        )
    header = pane.ext_table.horizontalHeader()
    assert header.sectionResizeMode(2) == QHeaderView.ResizeMode.Fixed


def test_content_fit_locks_every_non_stretch_column(pane):
    from PySide6.QtWidgets import QHeaderView

    # The first content fit locks every non-hidden, non-Stretch column to
    # Fixed so a repaint cannot reflow the rows; the Used-for column (3)
    # stays Stretch to absorb slack (dv-winm). The tools table locks the
    # same way (its Action column stays fixed).
    for table in (pane.ext_table, pane.tools_table):
        pane._lock_content_columns(table)
        header = table.horizontalHeader()
        for col in range(table.columnCount()):
            if col == 3:
                assert header.sectionResizeMode(col) == QHeaderView.ResizeMode.Stretch, f"col {col}"
            else:
                assert header.sectionResizeMode(col) == QHeaderView.ResizeMode.Fixed, f"col {col}"
