"""The file-manifest tree build is deferred until the file checks view is used (dv-dmmc).

Opening a dataset page with a cached inventory populates the file rows
(counts, filters) but must not build the file-manifest tree model
(``build_tree_model`` plus the expand, column-fit, caret and height
passes). The tree is built on first use of the file checks view.
"""

from pathlib import Path
from typing import Any

PID = "doi:10.5072/FK2/MFTREE"

INVENTORY = [
    {"path": "a.csv", "size_bytes": 10, "mimeType": "text/csv"},
    {"path": "b.csv", "size_bytes": 20, "mimeType": "text/csv"},
]


def _build_view(qapp: Any, tmp_path: Path, monkeypatch: Any, inventory: list[dict[str, Any]]):
    from curation.config import Config
    from ui.dataset import DatasetDetailView

    cfg = Config()
    cfg.dataverse.base_url = "https://demo.borealisdata.ca"
    cfg.dataverse.api_token = ""
    cfg.app.workspace = tmp_path

    import ui.checks_tree as checks_tree

    real = checks_tree.build_tree_model
    calls: list[Any] = []

    def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append((args, kwargs))
        return real(*args, **kwargs)

    monkeypatch.setattr(checks_tree, "build_tree_model", spy)

    view = DatasetDetailView(
        cfg,
        PID,
        "Manifest defer",
        cached_metadata={"id": 1},
        cached_inventory=inventory,
    )
    return view, calls


def _tree_texts(view: Any) -> list[str]:
    model = view._file_tree.model()
    if model is None:
        return []
    out: list[str] = []
    for r in range(model.rowCount()):
        item = model.item(r, 0)
        if item is not None:
            out.append(str(item.text()))
    return out


def test_open_with_cached_inventory_defers_the_tree_build(qapp, tmp_path, monkeypatch):
    view, calls = _build_view(qapp, tmp_path, monkeypatch, INVENTORY)
    try:
        # Row population (counts, filters) is kept on the open path.
        assert len(view._all_file_rows) == len(INVENTORY)
        assert not calls  # no build_tree_model while opening
        assert "Showing 2 of 2 files" in view._file_footer_left.text()
        # First use of the file checks view forces the tree build.
        view._apply_file_filter_internal()
        assert calls
        model = view._file_tree.model()
        assert model is not None
        assert model.rowCount() == len(INVENTORY)
        texts = _tree_texts(view)
        assert any("a.csv" in t for t in texts)
        # The forced build leaves a usable view: columns are fitted.
        header = view._file_tree.header()
        widths = [header.sectionSize(i) for i in range(header.count())]
        assert all(w > 0 for w in widths)
    finally:
        view.deleteLater()


def test_ensure_file_tree_built_builds_the_tree(qapp, tmp_path, monkeypatch):
    view, calls = _build_view(qapp, tmp_path, monkeypatch, INVENTORY)
    try:
        assert not calls
        view._ensure_file_tree_built()
        assert calls
        model = view._file_tree.model()
        assert model is not None
        assert model.rowCount() == len(INVENTORY)
        assert any("a.csv" in t for t in _tree_texts(view))
    finally:
        view.deleteLater()


def test_programmatic_filter_set_does_not_build_the_tree(qapp, tmp_path, monkeypatch):
    """Only a user edit filters; a programmatic set is not a use (dv-zazk)."""
    view, calls = _build_view(qapp, tmp_path, monkeypatch, INVENTORY)
    try:
        assert not calls
        # A restore or a clear sets the text without the curator typing:
        # it must not force the deferred tree build.
        view._file_filter.setText("a")
        assert not calls
        assert view._file_tree_built is False
        # The immediate path still builds it on demand.
        view._apply_file_filter_internal()
        assert calls
    finally:
        view.deleteLater()


def test_refresh_files_placeholder_forces_the_tree_build(qapp, tmp_path, monkeypatch):
    view, calls = _build_view(qapp, tmp_path, monkeypatch, INVENTORY)
    try:
        assert not calls
        # Refreshing the file checks section is a use: the tree is
        # built, and the rows are not duplicated by the refresh.
        view._refresh_files_placeholder()
        assert calls
        assert len(view._all_file_rows) == len(INVENTORY)
        model = view._file_tree.model()
        assert model is not None
        assert model.rowCount() == len(INVENTORY)
        assert any("a.csv" in t for t in _tree_texts(view))
    finally:
        view.deleteLater()


def test_open_refreshes_download_state_without_building_the_tree(qapp, tmp_path, monkeypatch):
    """Only the tree build is deferred: header state still refreshes at open (dv-7b79)."""
    staged = tmp_path / "downloads" / PID.replace(":", "_").replace("/", "_") / "files"
    staged.mkdir(parents=True, exist_ok=True)
    (staged / "a.csv").write_text("a,b\n1,2\n")
    (staged / "b.csv").write_text("a,b\n3,4\n")

    view, calls = _build_view(qapp, tmp_path, monkeypatch, INVENTORY)
    try:
        assert not calls
        assert view._dl_btn.text() == "Verify Files"
        assert view._staged_total == 2
        assert view._file_tree_built is False
    finally:
        view.deleteLater()


def test_inventory_refresh_rebuilds_an_already_built_tree(qapp, tmp_path, monkeypatch):
    """A refresh that swaps the inventory updates a tree already built (dv-7b79)."""
    view, calls = _build_view(qapp, tmp_path, monkeypatch, INVENTORY)
    try:
        view._ensure_file_tree_built()
        assert any("a.csv" in t for t in _tree_texts(view))
        before = len(calls)

        view._inventory = [{"path": "b.csv", "size_bytes": 20, "mimeType": "text/csv"}]
        view._populate_from_inventory()
        texts = _tree_texts(view)
        assert any("b.csv" in t for t in texts)
        assert not any("a.csv" in t for t in texts)
        assert len(calls) > before
    finally:
        view.deleteLater()
