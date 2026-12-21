"""Probe: the Settings pages keep one rhythm inside a fixed card (dv-sf2d, dv-zif3).

Walks all four Settings tabs offscreen, prints every visible row (widget
name, y, height, gap to the previous row, font size) and checks the
contract the approved mockups set:

* one heading scale everywhere - the card band carries the 22px page
  title (HeadlineLG), section headings are 16px (HeadlineMD), and no tab
  mixes two sizes at one level;
* the shared field-to-field gap (theme.FIELD_GAP), field-to-hint gap
  (theme.HINT_GAP) and page inset (theme.PAGE_PADDING) on every tab;
* section separation is the theme SECTION_GAP on the frameless help/about
  tabs, and the framed-tab card gap on connection/libraries (each section
  is its own rounded frame, dv-zif3);
* the per-tab section order matches the mockups (A/B/C/D).

Then it checks the fixed-card geometry (dv-zif3): the settings card hangs
on the window inset at any height, only the selected tab's content
scrolls inside the card, and the overflow lives in that inner scroll
area - never in a window-level scrollbar. It also checks the rounded pale
page fill (dv-99lj): every tab's page root carries the themed
``page_background`` sheet hook, and the frameless Help page's painted
corner sits on the card surface instead of a square pale slab, in both
light and dark.

Finally it checks the Libraries content fit (dv-p05t): after the real
versions land (resolved synchronously, the worker is stubbed), the
package names are single-drawn (link label alone, empty item underneath)
and the Version column re-fits to the longest real version plus padding,
with the Stretch Used-for column yielding the slack.

A screenshot of each tab lands in ``reports/probes/`` next to the other
probe screenshots.

Run: python tools/probes/probe_settings_layout.py
"""

from __future__ import annotations

import sys

from _common import Report, boot, save_artifact
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QProgressBar,
    QSlider,
    QTableView,
    QTableWidget,
    QTextBrowser,
    QWidget,
)

#: objectNames that mark a section heading (vs. the caption/body tokens).
_HEADING_OBJECTS = {"HeadlineLG", "HeadlineMD"}
#: Small muted/primary labels that make a row read as a hint when they lead it.
_CAPTION_OBJECTS = {"CaptionSM", "HintSM", "BodySM"}

_LEAF_TYPES = (
    QLabel,
    QLineEdit,
    QComboBox,
    QAbstractButton,
    QProgressBar,
    QListWidget,
    QSlider,
    QTextBrowser,
    QPlainTextEdit,
)
_TABLE_TYPES = (QTableWidget, QTableView)

#: The framed tabs separate their rounded section cards by this gap,
#: measured between a section's last row and the next section's heading
#: ink (dv-zif3): 8px frame inset + 1px border + 12px page raster + 1px
#: border + 8px inset + the 4px rise of the heading's painted ink = 34px.
FRAMED_SECTION_GAP = 34
#: The libraries quiet footer (refresh status) below the tools frame:
#: 8px frame inset + 1px border + 12px page raster = 21px.
FRAMED_FOOTER_GAP = 21


def _visible_leaves(root: QWidget) -> list[QWidget]:
    """Collect the visible leaf widgets under ``root`` (tables included)."""
    found: list[QWidget] = []

    def walk(w: QWidget) -> None:
        for child in w.children():
            if not isinstance(child, QWidget):
                continue
            if isinstance(child, (_TABLE_TYPES, _LEAF_TYPES)):
                found.append(child)
                continue
            walk(child)

    walk(root)
    return [w for w in found if w.isVisibleTo(root)]


def _ink_top(page: QWidget, w: QWidget) -> int:
    """Y of the widget's first painted pixel (label ink, else the top)."""
    if isinstance(w, QLabel):
        return w.mapTo(page, w.contentsRect().topLeft()).y()
    return w.mapTo(page, QPoint(0, 0)).y()


def _rows_for(page: QWidget) -> list[dict]:
    """Group the visible leaves into rows with gaps to the previous row."""
    placed = []
    for w in _visible_leaves(page):
        top_left = w.mapTo(page, QPoint(0, 0))
        placed.append(
            {
                "widget": w,
                "top": _ink_top(page, w),
                "bottom": top_left.y() + w.height(),
                "left": top_left.x(),
            }
        )
    placed.sort(key=lambda r: (r["top"], r["left"]))
    rows: list[dict] = []
    for item in placed:
        if rows and item["top"] < rows[-1]["bottom"] - 1:
            row = rows[-1]
            row["widgets"].append(item["widget"])
            row["bottom"] = max(row["bottom"], item["bottom"])
            row["top"] = min(row["top"], item["top"])
            continue
        rows.append({"widgets": [item["widget"]], "top": item["top"], "bottom": item["bottom"]})
    out: list[dict] = []
    prev = None
    for row in rows:
        row["gap"] = None if prev is None else row["top"] - prev["bottom"]
        row["leftmost"] = min(row["widgets"], key=lambda w: w.mapTo(page, QPoint(0, 0)).x())
        out.append(row)
        prev = row
    return out


def _is_heading(w: QWidget) -> bool:
    """Whether ``w`` is a section heading (marked and in the heading tokens)."""
    return (
        isinstance(w, QLabel)
        and bool(w.property("sectionHeading"))
        and w.objectName() in _HEADING_OBJECTS
    )


def _is_caption_like(w: QWidget) -> bool:
    """Whether ``w`` is a small muted/primary label."""
    return isinstance(w, QLabel) and w.objectName() in _CAPTION_OBJECTS


def _has_field(row: dict) -> bool:
    """Whether the row's widgets include a field control."""
    return any(isinstance(w, (QLineEdit, QComboBox, QSlider)) for w in row["widgets"])


def _is_hint_row(rows: list[dict], index: int) -> bool:
    """Return True for a caption-led row that continues a field→hint chain."""
    if index == 0:
        return False
    row = rows[index]
    if not all(_is_caption_like(w) or isinstance(w, QAbstractButton) for w in row["widgets"]):
        return False
    if not _is_caption_like(row["leftmost"]):
        return False
    prev = rows[index - 1]
    return _has_field(prev) or _is_hint_row(rows, index - 1)


def _row_label(page: QWidget, row: dict) -> str:
    """One-line description of a row's widgets."""
    parts = []
    for w in sorted(row["widgets"], key=lambda w: w.mapTo(page, QPoint(0, 0)).x()):
        name = w.objectName() or type(w).__name__
        text = ""
        if isinstance(w, QLabel):
            text = w.text()[:44].replace("\n", " ")
        parts.append(f"{name}<{text}>" if text else name)
    return " | ".join(parts)


def _font_size(w: QWidget) -> int:
    """Font pixel size (falling back to the point size)."""
    size = w.font().pixelSize()
    return size if size > 0 else w.font().pointSize()


def _font_family(w: QWidget) -> str:
    """Lower-cased font family of the widget."""
    return w.font().family().lower()


def _section_texts(rows: list[dict]) -> list[str]:
    """Return the section-heading texts, top to bottom."""
    return [
        w.text()
        for row in rows
        for w in row["widgets"]
        if _is_heading(w) and w.objectName() == "HeadlineMD"
    ]


def _gap_failures(
    page: QWidget,
    rows: list[dict],
    section_gap: int,
    footer_gap: int | None = None,
) -> list[str]:
    """Rows whose gap breaks the rhythm (section/field/hint, per-tab footer)."""
    from ui.theme import FIELD_GAP, HINT_GAP

    bad: list[str] = []
    for i, row in enumerate(rows):
        if row["gap"] is None:
            continue
        widgets = row["widgets"]
        if any(_is_heading(w) for w in widgets):
            want, kind = section_gap, "section"
        elif footer_gap is not None and i == len(rows) - 1:
            # The last row of the libraries tab is the quiet footer under
            # the tools frame, separated by the frame inset + page raster.
            want, kind = footer_gap, "footer"
        elif _is_hint_row(rows, i):
            want, kind = HINT_GAP, "hint"
        else:
            want, kind = FIELD_GAP, "field"
        if abs(row["gap"] - want) > 1:
            bad.append(
                f"row {i} ({kind}, gap {row['gap']}px != {want}px): {_row_label(page, row)[:80]}"
            )
    return bad


def _check_page(
    key: str,
    page: QWidget,
    expected: list[str],
    report: Report,
    heading_sizes: dict[str, set[int]],
    section_gap: int,
    footer_gap: int | None = None,
) -> None:
    """Print one page's rows and check its order, rhythm and heading scale."""
    from ui.theme import FIELD_GAP, HINT_GAP

    rows = _rows_for(page)
    print(f"\n== page: {key}  ({len(rows)} rows)")
    for i, row in enumerate(rows):
        gap = row["gap"]
        gap_s = "  - " if gap is None else f"+{gap:3d}"
        headings = [w for w in row["widgets"] if _is_heading(w)]
        mark = "HEADING" if headings else "       "
        sizes = sorted({_font_size(w) for w in row["widgets"]})
        print(
            f"  [{i:02d}] y={row['top']:4d} h={row['bottom'] - row['top']:3d} "
            f"gap={gap_s} {mark} px={sizes}  {_row_label(page, row)}"
        )
    for w in [w for row in rows for w in row["widgets"] if _is_heading(w)]:
        heading_sizes.setdefault(w.objectName(), set()).add(_font_size(w))

    report.check(
        _section_texts(rows) == expected,
        f"{key}: section order matches the mockup",
        f"expected {expected!r}, got {_section_texts(rows)!r}",
    )
    bad = _gap_failures(page, rows, section_gap, footer_gap)
    report.check(
        not bad,
        f"{key}: every row sits on the shared rhythm "
        f"(section={section_gap}, field={FIELD_GAP}, hint={HINT_GAP})",
        "; ".join(bad) if bad else "all gaps on the grid",
    )
    for w in [w for row in rows for w in row["widgets"] if _is_heading(w)]:
        want = 22 if w.objectName() == "HeadlineLG" else 16
        report.check(
            _font_size(w) == want,
            f"{key}: {w.objectName()} is {want}px",
            f"got {_font_size(w)}px on {w.text()[:40]!r}",
        )
        report.check(
            "fraunces" in _font_family(w),
            f"{key}: {w.objectName()} wears Fraunces",
            _font_family(w),
        )


def _check_libraries_fit(pane, app, report) -> None:
    """Check the Libraries tables' single-drawn names and Version re-fit (dv-p05t).

    The package name is drawn by the link label alone: the item underneath
    is an empty placeholder, so the table's own 13px paint cannot
    double-draw blurry glyphs over the 12px accent face at the same origin.
    And the Version column re-fits to the longest real version after the
    probe lands — the Stretch Used-for column yields instead of the Version
    column being crushed. The fit measures the widest real cell plus
    padding; it never papers over a clip with a bigger column.
    """
    from ui.settings_dialog import SettingsPane
    from ui.widgets import LinkLabel

    pane.select_page("libraries")
    for _ in range(5):
        app.processEvents()

    # The probe worker is stubbed (no thread); resolve the real versions
    # synchronously — the same code the worker runs — and drive
    # _on_probe_done so the post-probe re-fit path runs end to end.
    real = {
        pip_name: SettingsPane._probe_extension(pip_name, import_name)
        for pip_name, import_name, _desc in SettingsPane.EXTENSIONS
    }
    pane._on_probe_done(real)
    for _ in range(10):
        app.processEvents()

    ext = pane.ext_table
    bad_name: list[str] = []
    for row, (pip_name, _import_name, _desc) in enumerate(SettingsPane.EXTENSIONS):
        url = SettingsPane.EXTENSION_URLS.get(pip_name)
        item = ext.item(row, 0)
        widget = ext.cellWidget(row, 0)
        if url:
            if item is not None and item.text() != "":
                bad_name.append(f"row {row} {pip_name}: item text {item.text()!r} double-draws")
            if not isinstance(widget, LinkLabel):
                bad_name.append(f"row {row} {pip_name}: no link label")
            elif widget.width() < widget.sizeHint().width():
                bad_name.append(
                    f"row {row} {pip_name}: label {widget.width()}px "
                    f"< sizeHint {widget.sizeHint().width()}px"
                )
        elif item is None or item.text() != pip_name or widget is not None:
            bad_name.append(f"row {row} {pip_name}: expected plain item text")
    report.check(
        not bad_name,
        "libraries: package names single-drawn (link or plain), labels fit their cells",
        "; ".join(bad_name) or "every name cell is correct",
    )

    # Version column: the post-probe re-fit keeps the natural content width
    # for the longest real version plus the cell padding, and re-locks the
    # content columns to Fixed — the Stretch Used-for column takes the slack.
    hdr = ext.horizontalHeader()
    ver_width = hdr.sectionSize(2)
    # The table's 13px face is what the item draws; measure with it.
    fm = ext.fontMetrics()
    worst = max(fm.horizontalAdvance(ext.item(r, 2).text()) for r in range(ext.rowCount()))
    version_padding = 24  # the cell padding the focus test asserts too
    mode = hdr.sectionResizeMode(2)
    report.check(
        ver_width >= worst + version_padding
        and mode == QHeaderView.ResizeMode.Fixed
        and hdr.sectionResizeMode(3) == QHeaderView.ResizeMode.Stretch,
        "libraries: Version column holds the longest real version + padding, re-locked Fixed",
        f"width {ver_width} >= {worst}+{version_padding}px, mode {mode}, "
        f"Used-for {hdr.sectionResizeMode(3)}",
    )


def _settle(table, app) -> None:
    """Give the view enough geometry passes to lay cell widgets out.

    ``fit_columns_to_content`` sets section widths synchronously, but Qt
    moves each cell widget to the item content box on the *next* layout
    pass — measuring right after the fit reads stale widget widths. A few
    geometry passes settle them before any width assertion (dv-alir).
    """
    for _ in range(20):
        table.updateGeometries()
        table.viewport().update()
        app.processEvents()


def _widget_need(table, col: int) -> int:
    """Return a widget column's required width: widest cell + padding carve.

    Qt lays a cell widget inside the item *content box*, which the item
    padding insets by 2× the horizontal value, so a content-fit must add
    that carve back (dv-alir). Returns 0 for an item-text column that has
    no cell widgets.
    """
    pad_x = int(getattr(table, "_kit_item_pad_x", 12))
    hints = [
        int(cell.sizeHint().width())
        for row in range(table.rowCount())
        if (cell := table.cellWidget(row, col)) is not None
    ]
    return max(hints) + 2 * pad_x if hints else 0


def _clipped_cell_text(table) -> list[str]:
    """Describe every cell widget rendered narrower than its sizeHint."""
    out: list[str] = []
    for row in range(table.rowCount()):
        for col in range(table.columnCount()):
            cell = table.cellWidget(row, col)
            if cell is not None and cell.width() < cell.sizeHint().width():
                out.append(
                    f"r{row}c{col}: cell {cell.width()} < sizeHint {cell.sizeHint().width()}"
                )
    return out


def _widget_need_by_table(pane) -> dict[str, list[int]]:
    """Return the per-column widget need of both Libraries widget tables."""
    return {
        tbl_name: [
            0 if table.horizontalHeader().isSectionHidden(col) else _widget_need(table, col)
            for col in range(table.columnCount())
        ]
        for tbl_name, table in (("ext", pane.ext_table), ("tools", pane.tools_table))
    }


def _wide_fit_problems(pane, wide_need: dict[str, list[int]]) -> list[str]:
    """Flag widget sections below need or absurdly wider, at the default width."""
    problems: list[str] = []
    for tbl_name, table in (("ext", pane.ext_table), ("tools", pane.tools_table)):
        hdr = table.horizontalHeader()
        for col, w in enumerate(wide_need[tbl_name]):
            if w <= 0 or hdr.sectionResizeMode(col) == QHeaderView.ResizeMode.Stretch:
                continue
            section = hdr.sectionSize(col)
            # The floor (*at least* max sizeHint + the 2·pad_x carve) is
            # the real regression guard: the old +8 constant left every
            # widget section 16px under it and clipped. Above the floor,
            # allow slack — the tools Action column measures a wider
            # sizeHint at fit time and keeps that deliberate 168px floor,
            # so it out-grows max settled sizeHint + carve (~56px on the
            # probes' hit). 80px of ceiling still flags real waste.
            if section < w - 1 or section > w + 80:
                problems.append(
                    f"{tbl_name} col {col}: section {section} outside "
                    f"[{w - 1}, {w + 80}] (widget need {w})"
                )
        problems.extend(f"{tbl_name} {text}" for text in _clipped_cell_text(table))
    return problems


def _narrow_fit_problems(pane, wide_need: dict[str, list[int]]) -> list[str]:
    """Flag columns crushed at a narrow window; tools cells must still fit."""
    problems: list[str] = []
    min_width_floor = 48  # fit_columns_to_content's per-column floor
    for tbl_name, table in (("ext", pane.ext_table), ("tools", pane.tools_table)):
        hdr = table.horizontalHeader()
        for col, w in enumerate(wide_need[tbl_name]):
            if (
                hdr.isSectionHidden(col)
                or hdr.sectionResizeMode(col) == QHeaderView.ResizeMode.Stretch
            ):
                continue
            section = hdr.sectionSize(col)
            if section < min_width_floor:
                problems.append(f"{tbl_name} col {col} below floor: {section}")
            # The downscale shortens every fitted column; one column must
            # not keep full width while a sibling is crushed. 0.8x need is
            # well inside the ~0.89 ratio a 1152px window produces.
            if w > 0 and section < 0.8 * w:
                problems.append(f"{tbl_name} col {col}: section {section} < 0.8x need {w}")
        # The tools table still has slack at 1152: every widget must fit.
        if tbl_name == "tools":
            problems.extend(f"{tbl_name} {text}" for text in _clipped_cell_text(table))
    return problems


def _refit(pane, app, width: int, height: int) -> None:
    """Resize, drive the post-probe re-fit, and settle both tables."""
    from ui.settings_dialog import SettingsPane

    pane.resize(width, height)
    for _ in range(10):
        app.processEvents()
    pane.select_page("libraries")
    for _ in range(5):
        app.processEvents()
    real = {
        pip_name: SettingsPane._probe_extension(pip_name, import_name)
        for pip_name, import_name, _desc in SettingsPane.EXTENSIONS
    }
    pane._on_probe_done(real)
    for _ in range(10):
        app.processEvents()
    for _tbl_name, table in (("ext", pane.ext_table), ("tools", pane.tools_table)):
        _settle(table, app)


def _check_widget_fit(pane, app, report) -> None:
    """Check widget columns fit their widest cell + the item padding (dv-alir).

    Qt lays a cell widget inside the item *content box*, so a content-fit
    must size a widget column to at least ``widest widget sizeHint + 2×
    the item's horizontal padding`` — the old hardcoded +8 left every
    widget column 16px too narrow and clipped "Tesseract" to "Tesser".
    Checks that floor (and a generous ceiling — the tools Action column
    knowingly prefers its 168px sizeHint floor) and that no cell widget
    ends up narrower than its sizeHint, at the app-default window width
    where the natural content fits, and again the designed downscale on
    a fresh fit at a narrow window.
    """
    _refit(pane, app, 1320, 860)
    wide_need = _widget_need_by_table(pane)
    problems = _wide_fit_problems(pane, wide_need)
    report.check(
        not problems,
        "libraries: widget columns fit widest cell + item padding, no clipped cells (default window)",
        "; ".join(problems) or "every widget cell fits at 1320x860",
    )

    # --- Narrow window (fresh fit must downscale, not crush) -------------
    _refit(pane, app, 1152, 480)
    narrow_problems = _narrow_fit_problems(pane, wide_need)
    report.check(
        not narrow_problems,
        "libraries: narrow window keeps every column above the floor and downscales together",
        "; ".join(narrow_problems) or "tools fitted whole, ext downscaled proportionally",
    )


def main() -> int:
    app, cfg = boot()

    from pathlib import Path

    import ui.updater as updater

    # The probe is about geometry; keep the updater and the probe worker
    # out of the way (same stubs the other probes use).
    updater._resolve_workspace = lambda ws: Path(cfg.app.workspace)
    updater.make_update_manager = lambda: None

    from ui.about_pane import AboutPane
    from ui.i18n import t
    from ui.settings_dialog import SettingsPane
    from ui.theme import PAGE_PADDING, SECTION_GAP

    SettingsPane._start_probe_worker = lambda self, **kwargs: None
    AboutPane._start_changelog_load = lambda self, **kwargs: None

    pane = SettingsPane(cfg)
    # The Help page's shortcut map is built from the live command registry;
    # feed it a registry with chorded commands so the grid rows render and
    # are measured on the shared rhythm (dv-62fo).
    from ui.commands import Command, CommandRegistry

    def _noop() -> None:
        pass

    _registry = CommandRegistry(
        [
            Command(
                "cmd.palette", t("command.palette.title"), t("command.group.app"), _noop, "Ctrl+K"
            ),
            Command(
                "cmd.settings", t("main.nav.settings"), t("command.group.app"), _noop, "Ctrl+,"
            ),
            Command("cmd.log", t("main.nav.log"), t("command.group.app"), _noop, "Ctrl+L"),
            Command(
                "cmd.dashboard", t("main.nav.dashboard"), t("command.group.app"), _noop, "Alt+Left"
            ),
            Command(
                "cmd.shortcuts", t("command.shortcuts.title"), t("command.group.app"), _noop, "?"
            ),
        ]
    )
    pane.set_help_command_provider(lambda: _registry)
    pane.resize(1152, 860)
    pane.show()
    for _ in range(10):
        app.processEvents()

    expected_sections = {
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
    page_keys = {
        # Each page is the tab's scroll area; the inner widget carries the
        # shared PAGE_PADDING inset and the scroll owns the overflow (dv-zif3).
        "connection": pane._tabs.widget(0),
        "libraries": pane._ext_tab,
        "help": pane._help_page,
        "about": pane._about_page,
    }
    # Section separation: the framed tabs (connection, libraries) part their
    # rounded cards by the card gap; the frameless help/about tabs keep the
    # theme SECTION_GAP. Field/hint gaps and the page inset are shared by all.
    page_rhythm = {
        "connection": (FRAMED_SECTION_GAP, None),
        "libraries": (FRAMED_SECTION_GAP, FRAMED_FOOTER_GAP),
        "help": (SECTION_GAP, None),
        "about": (SECTION_GAP, None),
    }

    report = Report("settings layout: one rhythm inside a fixed card")
    heading_sizes: dict[str, set[int]] = {}

    for key, page in page_keys.items():
        pane.select_page(key)
        for _ in range(5):
            app.processEvents()
        section_gap, footer_gap = page_rhythm[key]
        _check_page(
            key, page, expected_sections[key], report, heading_sizes, section_gap, footer_gap
        )
        save_artifact(pane, f"settings-{key}.png")

    # The page band carries exactly one 22px title.
    band_titles = [
        lbl
        for lbl in pane.findChildren(QLabel)
        if lbl.objectName() == "HeadlineLG" and lbl.isVisible()
    ]
    report.check(
        len(band_titles) == 1 and _font_size(band_titles[0]) == 22,
        "one 22px HeadlineLG page title in the card band",
        f"found {len(band_titles)}",
    )

    # One heading scale across tabs.
    report.check(
        heading_sizes.get("HeadlineMD", {16}) == {16}
        and heading_sizes.get("HeadlineLG", {22}) == {22},
        "no tab mixes two sizes at the heading levels",
        f"HeadlineMD sizes: {sorted(heading_sizes.get('HeadlineMD', set()))}, "
        f"HeadlineLG sizes: {sorted(heading_sizes.get('HeadlineLG', set()))}",
    )

    # Settings nav labels step to their own FONT_NAV face (dv-hwrp): the
    # nav item rule declares that face semibold - not the 13px FONT_BODY -
    # and the collected content (glyph + label + the item's 12px side
    # padding) still fits the fixed 200px rail at that larger face.
    from PySide6.QtGui import QFont, QFontMetrics

    from ui.theme import FONT_FAMILY, FONT_NAV, global_qss

    nav_qss = global_qss().split("QListWidget#SettingsNav::item", 1)
    nav_rule = nav_qss[1].split("}", 1)[0] if len(nav_qss) > 1 else ""
    nav_throws = f"font-size: {FONT_NAV}px" in nav_rule and "font-size: 13" not in nav_rule
    nav_weight = "font-weight: 600" in nav_rule
    nav = pane._nav
    _nav_font = QFont(FONT_FAMILY)
    _nav_font.setPixelSize(FONT_NAV)
    _nav_font.setWeight(QFont.Weight.DemiBold)
    _nav_fm = QFontMetrics(_nav_font)
    worst_label = max(_nav_fm.horizontalAdvance(nav.item(r).text()) for r in range(nav.count()))
    nav_fits = worst_label + 16 + 24 <= nav.width()
    report.check(
        nav_throws and nav_weight and nav_fits,
        "settings nav: items render at their own 14px semibold and fit the 200px rail",
        f"rule {'14px/600' if nav_throws and nav_weight else 'wrong face'}; "
        f"widest label {worst_label}px +16 glyph +24 padding = "
        f"{worst_label + 16 + 24}px vs a {nav.width()}px rail",
    )

    # One shared page inset on all four tabs (dv-yckw): the scroll's inner
    # widget carries the all-side padding (the scroll area itself has none).
    for key, page in page_keys.items():
        inner = page.widget()
        margins = inner.layout().contentsMargins()
        sides = (margins.left(), margins.top(), margins.right(), margins.bottom())
        report.check(
            all(side == PAGE_PADDING for side in sides),
            f"{key}: page pane padded by PAGE_PADDING on all four sides",
            f"margins {sides}, expected {PAGE_PADDING}",
        )

    # Fixed-card geometry (dv-zif3): the card hangs on the window's outer
    # inset and only the selected tab's content scrolls, inside the card.
    # The pane's own layout uses the 24x20x24x20 inset (settings_dialog).
    pane.resize(1152, 860)
    for _ in range(10):
        app.processEvents()
    card_tl = pane._card.mapTo(pane, QPoint(0, 0))
    save_tl = pane._save_status.mapTo(pane, QPoint(0, 0))
    report.check(
        (card_tl.x(), card_tl.y()) == (24, 20)
        and card_tl.y() + pane._card.height() <= pane.height() - 20
        and save_tl.y() + pane._save_status.height() <= pane.height() - 20,
        "the card is a fixed frame on the window inset (24,20)",
        f"card ({card_tl.x()},{card_tl.y()}) {pane._card.width()}x{pane._card.height()} "
        f"window {pane.width()}x{pane.height()} save bottom {save_tl.y() + pane._save_status.height()}",
    )

    # Short window: every tab's content overflows its own scroll area - the
    # overflow is exactly widget minus viewport, with the horizontal bar off -
    # and the card stays put on the window frame.
    pane.resize(1152, 480)
    for _ in range(10):
        app.processEvents()
    all_scroll = True
    overflow_exact = True
    no_hbar = True
    for key, page in page_keys.items():
        pane.select_page(key)
        for _ in range(5):
            app.processEvents()
        vbar = page.verticalScrollBar()
        all_scroll = all_scroll and vbar.maximum() > 0
        expected_max = max(0, page.widget().height() - page.viewport().height())
        overflow_exact = overflow_exact and vbar.maximum() == expected_max
        no_hbar = no_hbar and not page.horizontalScrollBar().isVisible()
    card_tl = pane._card.mapTo(pane, QPoint(0, 0))
    save_tl = pane._save_status.mapTo(pane, QPoint(0, 0))
    card_stays = (
        (card_tl.x(), card_tl.y()) == (24, 20)
        and card_tl.y() + pane._card.height() <= (pane.height() - 20)
        and save_tl.y() + pane._save_status.height() <= pane.height() - 20
    )
    report.check(
        all_scroll,
        "short window: every tab scrolls inside its card",
        " "
        + "; ".join(f"{k}: max={page_keys[k].verticalScrollBar().maximum()}" for k in page_keys),
    )
    report.check(
        overflow_exact and no_hbar,
        "overflow lives in the inner scroll only (exact max, no horizontal bar)",
        " ".join(f"{k}: {page_keys[k].verticalScrollBar().maximum()}" for k in page_keys),
    )
    report.check(
        card_stays,
        "the card does not move or leave the window at a short height",
        f"card ({card_tl.x()},{card_tl.y()}) {pane._card.width()}x{pane._card.height()} "
        f"window {pane.width()}x{pane.height()} save bottom {save_tl.y() + pane._save_status.height()}",
    )

    # Rounded pale page fill (dv-99lj): each tab's page root paints the pale
    # fill clipped to the card radius (the page_background sheet), so the
    # scroll corner shows the card through the round clip instead of a square
    # pale slab - the scroll lane itself cannot honour a QSS border-radius, so
    # the fill moved to a root that can. The page root fills the viewport and
    # carries the sheet's object-name hook; the frameless help page exposes
    # the fill directly at its corner, so sample it there in both themes.
    from PySide6.QtCore import Qt as _Qt
    from PySide6.QtGui import QColor

    from ui.theme import apply_theme, role, set_active_theme

    page_root_names = {
        "connection": "SettingsConnectionPage",
        "libraries": "SettingsLibrariesPage",
        "help": "SettingsHelpPage",
        "about": "SettingsAboutPage",
    }
    roots_ok = True
    for key, scroll in page_keys.items():
        root = scroll.widget()
        ok = (
            root.objectName() == page_root_names[key]
            and root.testAttribute(_Qt.WidgetAttribute.WA_StyledBackground)
        )
        roots_ok = roots_ok and ok
        if not ok:
            print(
                f"  FAIL page root {key}: objectName={root.objectName()!r} "
                f"styledBackground={root.testAttribute(_Qt.WidgetAttribute.WA_StyledBackground)}"
            )
    report.check(
        roots_ok,
        "every settings tab's page root carries the rounded-fill sheet hook",
        "",
    )

    def _closer_to_card(img, theme_name: str) -> tuple[bool, bool, str, str]:
        def _rgb(color: QColor) -> tuple[int, int, int]:
            return (color.red(), color.green(), color.blue())

        def _dist(a, b) -> int:
            ca, cb = _rgb(a), _rgb(b)
            return (ca[0] - cb[0]) ** 2 + (ca[1] - cb[1]) ** 2 + (ca[2] - cb[2]) ** 2

        scroll = page_keys["help"]
        w = scroll.width()
        p_tl = scroll.mapTo(pane, QPoint(1, 1))
        p_top = scroll.mapTo(pane, QPoint(w // 2, 6))
        card = QColor(role("SURFACE_CARD", theme_name))
        page = QColor(role("SURFACE_PAGE", theme_name))
        corner = QColor(img.pixelColor(p_tl.x(), p_tl.y()))
        top = QColor(img.pixelColor(p_top.x(), p_top.y()))
        clipped = _dist(corner, card) < _dist(corner, page)
        fill = top == page
        return clipped, fill, corner.name(), top.name()

    pane.resize(1152, 860)
    for theme_name in ("light", "dark"):
        set_active_theme(theme_name)
        apply_theme(app, theme_name, retheme=True)
        pane.select_page("help")
        for _ in range(5):
            app.processEvents()
        clipped, fill, corner_name, top_name = _closer_to_card(pane.grab().toImage(), theme_name)
        report.check(
            clipped and fill,
            f"help page fill rounds to the card in {theme_name}",
            f"corner(1,1)={corner_name} top-edge={top_name} "
            f"(card={role('SURFACE_CARD', theme_name).lower()} "
            f"page={role('SURFACE_PAGE', theme_name).lower()})",
        )
    set_active_theme("light")
    apply_theme(app, "light", retheme=True)

    # Libraries content fit (dv-p05t): single-drawn names + Version re-fit.
    _check_libraries_fit(pane, app, report)

    # Widget-column fit past the item padding carve (dv-alir): at the
    # app-default window every cell widget fits its column exactly, and a
    # narrow fresh fit downscales every column together.
    _check_widget_fit(pane, app, report)

    pane.close()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
