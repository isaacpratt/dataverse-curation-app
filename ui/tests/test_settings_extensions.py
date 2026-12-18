"""Settings → Extensions: status badges and the Version column (dv-bld, dv-sf2d).

The Status column shows a word plus a badge for every package (never
icon-only); the Version column shows the installed version of detected
packages; external binaries live in their own table.
"""

import json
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

    # h5py: not installed — Status "Missing".
    row = _row(pane, "h5py")
    status_cell = pane.ext_table.cellWidget(row, 1)
    assert status_cell is not None
    assert _status_cell_text(status_cell) == "Missing"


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
        assert _status_cell_text(status_cell) == "Missing"
        assert pane.tools_table.item(row, 2).text() == "?"


def test_missing_tesseract_used_for_names_the_reduction(pane):
    from ui.i18n import t

    # Both tools are missing in this fixture; the mockup C row for a
    # missing Tesseract replaces its Used-for description.
    assert pane.tools_table.item(0, 3).text() == t("settings.extensions.used_for_tesseract_missing")
    # ExifTool's Used-for is unchanged.
    assert pane.tools_table.item(1, 3).text() == t("settings.extensions.tool_exiftool_desc")


def test_reordered_saved_layout_is_remapped_onto_new_shape(qapp, tmp_path, monkeypatch):
    from curation.config import Config
    from ui.settings_dialog import SettingsPane

    # A layout saved before the Status column replaced Installed and the
    # Size column left: six widths for the old shape
    # [Package, Installed, Version, Size, Used for, Action].
    legacy = {"v": 1, "widths": [110, 80, 90, 90, 200, 300], "order": [0, 1, 2, 3, 4, 5]}
    (tmp_path / "table_layout.json").write_text(
        json.dumps({"extensions": legacy}), encoding="utf-8"
    )

    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self: None)
    monkeypatch.setattr(SettingsPane, "_detect_tool", staticmethod(lambda key, configured: ""))
    import importlib.metadata

    monkeypatch.setattr(
        importlib.metadata,
        "version",
        lambda name: (_ for _ in ()).throw(importlib.metadata.PackageNotFoundError(name)),
    )
    import builtins

    real_import = builtins.__import__

    def blocked_import(name, *args, **kwargs):
        # Only the extension import probes may fail; pytest itself imports freely.
        if name in {
            "pyreadstat",
            "netCDF4",
            "h5py",
            "tifffile",
            "PIL",
            "pypdf",
            "lxml",
            "openpyxl",
            "chardet",
            "piigex",
            "hush",
        }:
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked_import)

    cfg = Config()
    cfg.dataverse.base_url = "https://demo.borealisdata.ca"
    cfg.dataverse.api_token = ""
    cfg.dataverse.collection = "dv"
    cfg.app.workspace = tmp_path
    cfg.app.tesseract = ""
    cfg.app.exiftool = ""
    widget = SettingsPane(cfg)
    try:
        header = widget.ext_table.horizontalHeader()
        # The remapped entry re-keys onto the new shape
        # [Package, Status, Version, Used for, Action]. The Used-for
        # column is the Stretch section, so its restored width is
        # viewport-dependent, not the saved one.
        assert [header.sectionSize(i) for i in (0, 1, 2, 4)] == [110, 80, 90, 300]
    finally:
        widget.deleteLater()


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
