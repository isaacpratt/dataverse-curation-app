"""Probe: the Settings pages keep one rhythm (dv-sf2d).

Walks all four Settings tabs offscreen, prints every visible row (widget
name, y, height, gap to the previous row, font size) and checks the
contract the approved mockups set:

* one heading scale everywhere - the card band carries the 22px page
  title (HeadlineLG), section headings are 16px (HeadlineMD), and no tab
  mixes two sizes at one level;
* one section-heading gap on every tab (theme.SECTION_GAP);
* one field-to-hint gap on every tab (theme.HINT_GAP);
* every other row gap is the one field gap (theme.FIELD_GAP);
* one shared page inset on every tab (theme.PAGE_PADDING);
* the per-tab section order matches the mockups (A/B/C/D).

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


def _gap_failures(page: QWidget, rows: list[dict]) -> list[str]:
    """Rows whose gap breaks the shared rhythm (section/field/hint)."""
    from ui.theme import FIELD_GAP, HINT_GAP, SECTION_GAP

    bad: list[str] = []
    for i, row in enumerate(rows):
        if row["gap"] is None:
            continue
        widgets = row["widgets"]
        if any(_is_heading(w) for w in widgets):
            want, kind = SECTION_GAP, "section"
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
) -> None:
    """Print one page's rows and check its order, rhythm and heading scale."""
    from ui.theme import FIELD_GAP, HINT_GAP, SECTION_GAP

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
    bad = _gap_failures(page, rows)
    report.check(
        not bad,
        f"{key}: every row sits on the shared rhythm "
        f"(section={SECTION_GAP}, field={FIELD_GAP}, hint={HINT_GAP})",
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
        "connection": pane._tabs.widget(0),
        "libraries": pane._ext_tab,
        "help": pane._help_page,
        "about": pane._about_page,
    }

    report = Report("settings layout: one rhythm across the four tabs")
    heading_sizes: dict[str, set[int]] = {}

    for key, page in page_keys.items():
        pane.select_page(key)
        for _ in range(5):
            app.processEvents()
        _check_page(key, page, expected_sections[key], report, heading_sizes)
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

    # One shared page inset on all four tabs (dv-yckw).
    from ui.theme import PAGE_PADDING

    for key, page in page_keys.items():
        margins = page.layout().contentsMargins()
        sides = (margins.left(), margins.top(), margins.right(), margins.bottom())
        report.check(
            all(side == PAGE_PADDING for side in sides),
            f"{key}: page pane padded by PAGE_PADDING on all four sides",
            f"margins {sides}, expected {PAGE_PADDING}",
        )

    pane.close()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
