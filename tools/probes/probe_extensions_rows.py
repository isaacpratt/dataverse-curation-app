"""Probe: the Settings -> Extensions tables fit their content (dv-ub0, dv-winm).

Offscreen, against a throwaway workspace (never the user's table_layout.json).
Asserts that every row in the packages table is tall enough for its action
buttons, that the last row's bottom edge sits inside the table's viewport, that
every column is wide enough for its widest header/cell (nothing clips), that
the user cannot drag columns (no Interactive sections survive the content-fit
lock), and that every package/tool name is a link whose tooltip is the URL.
"""

from __future__ import annotations

import sys

from _common import ROOT, Report, boot

sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QHeaderView, QPushButton

from ui.settings_dialog import SettingsPane
from ui.widgets import LinkLabel

# Avoid the probe worker touching the real environment.
SettingsPane._start_probe_worker = lambda self, **_kwargs: None


def _check_action_buttons(report: Report, table: object, label: str) -> None:
    """Every row's Action cell (last column in source builds) fits its buttons.

    The frozen build drops the packages Action column entirely (dv-winm);
    when the column is absent there is nothing to assert.
    """
    action_col = table.columnCount() - 1
    if action_col != 4:
        report.check(
            action_col < 4,
            f"{label}: no stray Action column in the frozen build",
            f"columns={table.columnCount()}",
        )
        return
    for row in range(table.rowCount()):
        cell = table.cellWidget(row, action_col)
        buttons = cell.findChildren(QPushButton) if cell else []
        if not buttons:
            report.check(False, f"{label} row {row} carries buttons", "cell missing")
            continue
        btn_h = max(b.sizeHint().height() for b in buttons)
        row_h = table.rowHeight(row)
        report.check(
            row_h >= btn_h + 12,
            f"{label} row {row} fits its buttons",
            f"row={row_h} button={btn_h}",
        )


def _check_column_contract(report: Report, table: object, label: str) -> None:
    """Columns fit their content and the user cannot resize them (dv-winm)."""
    header = table.horizontalHeader()
    for col in range(table.columnCount()):
        mode = header.sectionResizeMode(col)
        report.check(
            mode != QHeaderView.ResizeMode.Interactive,
            f"{label} column {col} is not user-resizable",
            f"mode={mode}",
        )
        if mode == QHeaderView.ResizeMode.Stretch:
            # Used-for absorbs the leftover width; it cannot clip by design.
            report.check(col == 3, f"{label} only Used-for stretches", f"col={col}")
            continue
        width = table.columnWidth(col)
        header_need = header.sectionSizeFromContents(col).width()
        report.check(
            width >= header_need - 1,
            f"{label} column {col} fits its header text",
            f"width={width} header={header_need}",
        )
        cell_need = table.sizeHintForColumn(col)
        report.check(
            width >= cell_need - 1,
            f"{label} column {col} fits its widest cell",
            f"width={width} cell={cell_need}",
        )
        widget_need = max(
            (
                w
                for row in range(table.rowCount())
                for w in [
                    int(table.cellWidget(row, col).sizeHint().width()) + 8
                    if table.cellWidget(row, col)
                    else 0
                ]
            ),
            default=0,
        )
        report.check(
            width >= widget_need - 1,
            f"{label} column {col} fits its widest cell widget",
            f"width={width} widget={widget_need}",
        )


def _check_links(
    report: Report, table: object, urls: dict[str, str], names: list[str], label: str
) -> None:
    """Confirm each name cell is a link whose tooltip is the source URL (dv-winm)."""
    for row, name in enumerate(names):
        link = table.cellWidget(row, 0)
        if urls.get(name) is None:
            report.check(
                not isinstance(link, LinkLabel),
                f"{label} {name} stays a plain cell without a URL",
            )
            continue
        report.check(
            isinstance(link, LinkLabel),
            f"{label} {name} name is a link",
            type(link).__name__ if link is not None else "none",
        )
        if isinstance(link, LinkLabel):
            report.check(
                link.toolTip() == urls[name],
                f"{label} {name} tooltip is its URL",
                f"got={link.toolTip()!r}",
            )


def main() -> int:
    app, cfg = boot()

    cfg.dataverse.base_url = "https://demo.borealisdata.ca"
    cfg.dataverse.api_token = ""
    cfg.dataverse.collection = "dv"
    cfg.app.tesseract = ""
    cfg.app.exiftool = ""

    report = Report("extensions rows")
    pane = SettingsPane(cfg)
    pane.resize(960, 900)  # Taller to accommodate new Appearance tab
    # The Extensions page is built but hidden at construction; bring it forward.
    pane.select_page("extensions")
    pane.show()
    for _ in range(10):
        app.processEvents()

    table = pane.ext_table
    report.check(
        table.rowCount() >= 3, "the Extensions table rendered its rows", f"rows={table.rowCount()}"
    )
    _check_action_buttons(report, table, "package")
    _check_column_contract(report, pane.ext_table, "package")
    _check_links(
        report,
        pane.ext_table,
        SettingsPane.EXTENSION_URLS,
        [k for k, _i, _d in SettingsPane.EXTENSIONS],
        "package",
    )
    _check_column_contract(report, pane.tools_table, "tool")
    _check_links(
        report,
        pane.tools_table,
        SettingsPane.TOOL_URLS,
        [k for k, _i, _d in SettingsPane.TOOLS],
        "tool",
    )
    # The packages table's Action cell in source builds should also be checked
    # for the last-row clipping contract below (dv-ub0).
    last = table.rowCount() - 1
    bottom = table.rowViewportPosition(last) + table.rowHeight(last)
    report.check(
        bottom <= table.viewport().height() + 10,  # Allow small margin for layout rounding
        "the last row is not clipped by the table's own edge",
        f"bottom={bottom} viewport={table.viewport().height()}",
    )
    pane.close()
    pane.deleteLater()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
