"""Probe: one empty/error block, consistent spacing (dv-wmcp).

The dashboard's first-run card, the file manifest, the version log and the
response letter all render the same block. This probe measures one of each
and proves the geometry matches: same inner padding, same 8px gap between
the title row, the sentence and the action, and the same action height.

Run: python tools/probes/probe_empty_state.py
"""

from __future__ import annotations

import sys

from _common import Report, boot, save_artifact


def _measure(card) -> dict[str, object]:
    """Return the geometry that must agree across every empty state."""
    layout = card.layout()
    margins = layout.contentsMargins()
    return {
        "left": margins.left(),
        "top": margins.top(),
        "right": margins.right(),
        "bottom": margins.bottom(),
        "spacing": layout.spacing(),
        "action_height": card.action_button.height() if card.action_button else 0,
    }


def main() -> int:
    app, cfg = boot()
    from ui.dataset import DatasetDetailView
    from ui.widgets import make_empty_state

    report = Report("one empty/error block")

    # The reference block: what the kit builds.
    reference = make_empty_state(
        "database",
        "No datasets loaded yet",
        "Add a Dataverse instance in Settings, then refresh.",
        "Open Settings",
    )
    reference.resize(520, 200)
    reference.show()
    for _ in range(4):
        app.processEvents()
    base = _measure(reference)
    report.check(base["left"] == 32, "the block keeps its 32px inset", str(base["left"]))
    report.check(base["spacing"] == 8, "the rows are 8px apart", str(base["spacing"]))
    save_artifact(reference, "empty_state.png")

    # The dashboard's first-run card is that block.
    from ui.main_window import MainWindow

    window = MainWindow(cfg)
    window.show()
    for _ in range(10):
        app.processEvents()
    dash_card = window._dashboard._empty_card
    dash = _measure(dash_card)
    report.check(dash == base, "the dashboard card matches the kit", str(dash))

    # The file manifest's zero-file state.
    DatasetDetailView._on_load_metadata = lambda self: None  # type: ignore[method-assign]
    view = DatasetDetailView(cfg, "doi:10.5072/FK2/EMPTYPROBE", "Empty probe", cached_inventory=[])
    view.resize(1400, 900)
    view.show()
    for _ in range(8):
        app.processEvents()
    files = _measure(view._file_empty)
    report.check(files == base, "the file manifest matches the kit", str(files))
    report.check(view._file_empty.isVisibleTo(view), "the manifest shows the block")
    report.check(not view._file_tree.isVisibleTo(view), "the empty tree is replaced")

    # The version log's placeholder (its body is a layout, not a widget).
    from ui.widgets import EmptyStateCard

    placeholders = [
        view._version_body.itemAt(index).widget()
        for index in range(view._version_body.count())
        if view._version_body.itemAt(index).widget() is not None
    ]
    placeholders = [w for w in placeholders if isinstance(w, EmptyStateCard)]
    if placeholders:
        versions = _measure(placeholders[0])
        report.check(
            all(
                versions[key] == base[key] for key in ("left", "top", "right", "bottom", "spacing")
            ),
            "the version log matches the kit",
            str(versions),
        )
    else:
        report.check(False, "the version log shows the block")

    # The response letter's empty state (not the loading caption).
    composer = view._response_composer
    composer.set_waiting(False)
    composer.set_data([], ruleset={})
    for _ in range(4):
        app.processEvents()
    report.check(composer._empty.isVisibleTo(composer), "the empty letter shows the block")
    report.check(
        not composer._waiting_hint.isVisibleTo(composer),
        "waiting for metadata is a caption, not an empty state",
    )
    letters = _measure(composer._empty)
    report.check(
        all(letters[key] == base[key] for key in ("left", "top", "right", "bottom", "spacing")),
        "the response letter matches the kit",
        str(letters),
    )

    view.close()
    window.close()
    for _ in range(4):
        app.processEvents()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
