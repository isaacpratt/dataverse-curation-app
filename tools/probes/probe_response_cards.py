"""Probe: Response card polish (dv-mxx5), measured.

The Draft response letter and Recommendations cards wear the File
checks card footer (same construction, sheet, margins and painted
background in light and dark); Regenerate is a standard button; the
letter editors carry the grey control-edge outline; the header hint
sits one line to the right of the info button; and Link highlights /
Reset templates live in the Recommendations footer and still work.

Run: python tools/probes/probe_response_cards.py
"""

from __future__ import annotations

import sys

from _common import Report, boot, save_artifact


def _grab(widget):
    from PySide6.QtGui import QPixmap

    pm = QPixmap(max(1, widget.width()), max(1, widget.height()))
    widget.render(pm)
    return pm.toImage()


def _pump(app, rounds: int = 8) -> None:
    for _ in range(rounds):
        app.processEvents()


def _section(sid: str, message: str) -> dict:
    return {
        "id": sid,
        "kind": "metadata",
        "label": f"Field {sid}",
        "field": f"Field {sid}",
        "level": "required",
        "requirement": "x",
        "message": message,
        "template": message,
        "default_message": message,
        "finding_key": sid,
        "disposition": "",
        "included": True,
    }


def _footer_pixel(footer) -> str:
    img = _grab(footer)
    return img.pixelColor(6, footer.height() // 2).name().lower()


def _top_edge_pixel(editor) -> str:
    # grab(), not render(): a text viewport serves its cached pixmap to
    # render() after a sheet swap, stale by one theme.
    img = editor.grab().toImage()
    return img.pixelColor(editor.width() // 2, 0).name().lower()


def main() -> int:
    app, cfg = boot()
    from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QToolButton

    from ui import theme
    from ui.dataset import DatasetDetailView
    from ui.theme import button_qss, role

    report = Report("response cards (dv-mxx5)")
    view = DatasetDetailView(
        cfg,
        "doi:10.5072/FK2/RESPONSE",
        "Response probe",
        cached_metadata={"id": 1},
        cached_inventory=[],
    )
    view.resize(1400, 900)
    view.show()
    _pump(app, 10)
    view._show_response_page()
    _pump(app, 10)
    composer = view._response_composer
    composer.set_data(
        [
            _section("title", "A title is required."),
            _section("description", "A description is recommended."),
        ],
        ruleset={"response_header": "Hello,", "response_footer": "Thank you."},
        title="A dataset",
        persistent_id="doi:10.5072/FK2/RESPONSE",
    )
    _pump(app, 10)

    file_footer = view._file_footer_left.parentWidget()
    letter_footer = composer._letter_footer
    rec_footer = composer._recommendations_footer

    # 1. Regenerate is the standard secondary md button.
    regen = next(b for b in letter_footer.findChildren(QPushButton) if b.text() == "Regenerate")
    report.check(
        regen.objectName() == "SecondaryButton" and regen.height() == 36,
        "Regenerate wears the standard secondary button (object role, md height)",
        f"object={regen.objectName()} h={regen.height()}",
    )
    report.check(
        regen.styleSheet() == button_qss("secondary", selector="QPushButton"),
        "Regenerate sheet is the kit secondary sheet",
        regen.styleSheet()[:70],
    )

    # 2. Both Response footers are the File checks footer (light).
    for label, footer in (("letter", letter_footer), ("recommendations", rec_footer)):
        report.check(
            footer.styleSheet() == file_footer.styleSheet()
            and footer.layout().contentsMargins() == file_footer.layout().contentsMargins(),
            f"{label} footer sheet+margins equal the File checks footer (light)",
            f"sheet={footer.styleSheet()[:60]}",
        )
    page_light = role("SURFACE_PAGE", "light").lower()
    report.check(
        _footer_pixel(letter_footer)
        == _footer_pixel(file_footer)
        == _footer_pixel(rec_footer)
        == page_light,
        "all three card footers paint the page surface (light)",
        f"letter={_footer_pixel(letter_footer)} file={_footer_pixel(file_footer)} "
        f"rec={_footer_pixel(rec_footer)} page={page_light}",
    )

    # 3. Grey outline on the letter editors (light pixels).
    edge_light = role("BORDER_CONTROL", "light").lower()
    editor = composer._rows["title"].editor
    report.check(
        _top_edge_pixel(editor) == edge_light
        and _top_edge_pixel(composer._header_edit) == edge_light,
        "letter editors paint the control-edge outline (light)",
        f"row={_top_edge_pixel(editor)} header={_top_edge_pixel(composer._header_edit)} "
        f"edge={edge_light}",
    )

    # 4. The header hint: literal, right of the (i), one line.
    header = composer._letter_card.findChild(QFrame, "CardTopBar")
    hints = [lbl for lbl in header.findChildren(QLabel) if lbl.text() == "Edit your message below."]
    info = header.findChild(QToolButton, "InfoTip")
    report.check(
        len(hints) == 1 and info is not None and info.toolTip() != "",
        "header carries the literal hint and the info button keeps its help",
        f"hints={len(hints)} info_tip={bool(info and info.toolTip())}",
    )
    if hints and info is not None:
        hint = hints[0]
        report.check(
            hint.x() >= info.x() + info.width() and hint.height() <= info.height(),
            "hint sits one line to the right of the info button",
            f"hint=({hint.x()},{hint.y()},{hint.width()}x{hint.height()}) "
            f"info=({info.x()},{info.y()},{info.width()}x{info.height()})",
        )

    # 5. Recommendations footer controls: placement and behaviour.
    reset = next(b for b in rec_footer.findChildren(QPushButton) if b.text() == "Reset templates")
    report.check(
        rec_footer.isAncestorOf(composer._highlights_toggle)
        and rec_footer.isAncestorOf(reset)
        and any(lbl.text() == "Link highlights" for lbl in rec_footer.findChildren(QLabel)),
        "Link highlights and Reset templates are footer children",
        f"toggle_in={rec_footer.isAncestorOf(composer._highlights_toggle)}",
    )
    for section in composer.sections():
        section["message"] = "Rewritten."
    reset.click()
    _pump(app)
    report.check(
        all(s["message"] == s["default_message"] for s in composer.sections()),
        "Reset templates in the footer still restores every paragraph",
        "",
    )
    composer._highlights_toggle.setChecked(False)
    _pump(app, 3)
    report.check(
        composer._highlights is False and not composer._arrows.isVisible(),
        "Link highlights toggle in the footer still hides the arrows",
        f"highlights={composer._highlights}",
    )
    composer._highlights_toggle.setChecked(True)
    _pump(app, 3)

    save_artifact(composer, "response_cards.png")

    # 6. Dark: footers and outline repaint; backgrounds still match.
    # (Re-fetch the row editor: the Reset click above rebuilt the rows.)
    editor = composer._rows["title"].editor
    theme.set_active_theme("dark")
    theme.apply_theme(app, "dark", retheme=True)
    _pump(app, 10)
    page_dark = role("SURFACE_PAGE", "dark").lower()
    edge_dark = role("BORDER_CONTROL", "dark").lower()
    report.check(
        _footer_pixel(letter_footer) == page_dark
        and _footer_pixel(rec_footer) == page_dark
        and letter_footer.styleSheet() == rec_footer.styleSheet(),
        "Response footers paint the dark page surface (dark)",
        f"letter={_footer_pixel(letter_footer)} rec={_footer_pixel(rec_footer)} page={page_dark}",
    )
    report.check(
        _top_edge_pixel(editor) == edge_dark
        and _top_edge_pixel(composer._header_edit) == edge_dark,
        "letter editors paint the control-edge outline (dark)",
        f"row={_top_edge_pixel(editor)} edge={edge_dark}",
    )
    # The File checks page was hidden for the switch: showing it repaints
    # its deferred footer, which must land on the same dark pixels.
    view._show_review_page()
    _pump(app, 10)
    report.check(
        _footer_pixel(file_footer) == page_dark
        and file_footer.styleSheet() == letter_footer.styleSheet(),
        "File checks footer repaints to the same dark footer (dark)",
        f"file={_footer_pixel(file_footer)} sheet={file_footer.styleSheet()[:60]}",
    )
    theme.set_active_theme("light")
    theme.apply_theme(app, "light", retheme=True)
    _pump(app, 8)

    view.close()
    app.processEvents()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
