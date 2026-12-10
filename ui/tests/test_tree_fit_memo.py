"""AppTree's content fit is latched on the content generation (dv-h94z).

``AppTable.fit_columns_to_content`` already latches; the tree did not, and
the resize paths call it repeatedly. The contract: the same content is
measured once, new content (a new model, a model reset) is measured again,
and the widths are the content's widths.
"""

import os
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytestmark = pytest.mark.skipif(
    os.environ.get("QT_QPA_PLATFORM") != "offscreen",
    reason="tree fit tests need a (offscreen) QApplication",
)


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _model(text: str) -> Any:
    from PySide6.QtGui import QStandardItem, QStandardItemModel

    model = QStandardItemModel()
    model.setHorizontalHeaderLabels(["Name", "Size"])
    for _ in range(3):
        row = [QStandardItem(text), QStandardItem("1 KB")]
        model.appendRow(row)
    return model


def _tree(text: str = "W" * 40) -> Any:
    from ui.widgets import AppTree

    tree = AppTree(row_height=30, flush=True)
    tree.setModel(_model(text))
    tree.resize(600, 300)
    tree.show()
    return tree


def _spy_resize(tree: Any, monkeypatch: Any) -> list[int]:
    """Count the columns the fit actually measured."""
    seen: list[int] = []
    real = tree.resizeColumnToContents

    def spy(column: int) -> None:
        seen.append(column)
        real(column)

    monkeypatch.setattr(tree, "resizeColumnToContents", spy)
    return seen


def test_repeated_fits_compute_once(qapp, monkeypatch):
    tree = _tree()
    seen = _spy_resize(tree, monkeypatch)
    try:
        tree.fit_columns_to_contents()
        first = list(seen)
        assert first  # the first fit measures
        tree.fit_columns_to_contents()
        tree.fit_columns_to_contents()
        assert seen == first  # the same content is not measured again
    finally:
        tree.deleteLater()


def test_a_new_model_recomputes(qapp, monkeypatch):
    tree = _tree("W" * 40)
    seen = _spy_resize(tree, monkeypatch)
    try:
        tree.fit_columns_to_contents()
        first = list(seen)
        tree.setModel(_model("M" * 60))
        tree.fit_columns_to_contents()
        assert len(seen) > len(first)
    finally:
        tree.deleteLater()


def test_a_model_reset_recomputes(qapp, monkeypatch):
    tree = _tree()
    seen = _spy_resize(tree, monkeypatch)
    try:
        tree.fit_columns_to_contents()
        first = list(seen)
        from PySide6.QtGui import QStandardItem

        model = tree.model()
        assert model is not None
        model.clear()  # resets the model: new content under the same view
        model.appendRow([QStandardItem("N" * 10), QStandardItem("1 KB")])
        seen.clear()
        tree.fit_columns_to_contents()
        assert seen  # the reset invalidated the latch
        assert first  # and the first fit did measure
    finally:
        tree.deleteLater()


def test_widths_stay_correct(qapp, monkeypatch):
    tree = _tree("W" * 40)
    try:
        tree.fit_columns_to_contents(floors={0: 260})
        header = tree.header()
        widths = [header.sectionSize(i) for i in range(header.count())]
        assert all(w > 0 for w in widths)
        # The floor is honoured, and the long name column is wider than
        # its 260px floor because the content asks for it.
        assert widths[0] >= 260
        # A second fit leaves the measured widths alone.
        tree.fit_columns_to_contents(floors={0: 260})
        assert [header.sectionSize(i) for i in range(header.count())] == widths
    finally:
        tree.deleteLater()


def test_invalidate_remeasures_without_new_content(qapp, monkeypatch):
    tree = _tree()
    seen = _spy_resize(tree, monkeypatch)
    try:
        tree.fit_columns_to_contents()
        first = list(seen)
        tree.invalidate_content_fit()
        tree.fit_columns_to_contents()
        assert len(seen) > len(first)
    finally:
        tree.deleteLater()
