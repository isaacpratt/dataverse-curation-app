"""Shared Qt fixtures: one offscreen app + one MainWindow for the session.

Promoted from the probe scripts (probe33/34/35/40) so the critique-fix
contracts stay verified in `pytest`. Every test sets its own preconditions
on the shared window. Nothing here touches the network: dashboard reload,
settings reload, and detail loaders only run on explicit nav/save paths
the tests never call (detail loaders fire async and are never awaited).
"""

import os
import tempfile
from pathlib import Path
from typing import cast

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _platform_font_dir() -> str:
    """Return the platform's font directory, or "" when there is none.

    Qt 6 ships no fonts, so an offscreen run without this falls back to a
    substitute face and logs ``QFontDatabase: Cannot find font directory``.
    Tests assert geometry, and the warning gate fails on unclassified Qt
    messages (dv-bjj), so point Qt at the real fonts before the app exists.
    ``tools/probes/_common.py`` does the same for the probes.
    """
    if os.name == "nt":
        candidates = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")]
    elif os.sys.platform == "darwin":  # type: ignore[attr-defined]
        candidates = ["/System/Library/Fonts", "/Library/Fonts"]
    else:
        candidates = ["/usr/share/fonts", "/usr/local/share/fonts"]
    for candidate in candidates:
        if os.path.isdir(candidate):
            return candidate
    return ""


if not os.environ.get("QT_QPA_FONTDIR"):
    _font_dir = _platform_font_dir()
    if _font_dir:
        os.environ["QT_QPA_FONTDIR"] = _font_dir


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    try:
        from ui.theme import apply_theme

        apply_theme(cast(QApplication, app))
    except Exception:
        pass
    return app


@pytest.fixture(autouse=True)
def _drain_events(qapp):
    """Drain posted events between tests, and drop stuck key modifiers.

    Enumerating ``topLevelWidgets()`` to hide leaked windows is no longer
    done: on Windows xdist workers that enumeration faulted (heap corruption
    0xc0000374) once enough wrappers had accumulated. Leaked windows are
    harmless now that the app stylesheet is palette-based and installed once.

    ``QTest.keyClick`` with modifiers can leave them set in
    ``QGuiApplication.keyboardModifiers()`` on the offscreen platform (a
    Ctrl+Shift+O click leaves Shift held, indefinitely). Item-view
    selection commands read that global state, so a stuck Shift silently
    turned ``selectRow(0)`` into a range select from an invalid anchor —
    a no-op — in whichever later test shared the worker (dv-agcx).
    Releasing the modifier keys here keeps every test's precondition the
    same as isolation: no modifiers held.
    """
    yield
    qapp.processEvents()
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.keyboardModifiers() != Qt.KeyboardModifier.NoModifier:
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QWidget

        # A throwaway receiver: QTest updates the platform modifier state
        # regardless of the target's visibility or focus, and a fresh
        # widget has no handlers that could react to the releases.
        _probe = QWidget()
        for _key in (
            Qt.Key.Key_Shift,
            Qt.Key.Key_Control,
            Qt.Key.Key_Alt,
            Qt.Key.Key_Meta,
        ):
            QTest.keyRelease(_probe, _key)
        _probe.deleteLater()
        qapp.processEvents()


@pytest.fixture(autouse=True)
def _no_release_notes_fetch(monkeypatch):
    """Keep the About changelog off the network.

    ``AboutPane`` fetches the repo's GitHub releases the first time its tab
    is shown. Tests open About for identity/layout assertions and never
    await that fetch, so replace the loader the way the detail view's
    metadata load is replaced below.
    """
    monkeypatch.setattr("ui.about_pane.AboutPane._start_changelog_load", lambda self, **kw: None)


@pytest.fixture
def gallery_without_app_theme(monkeypatch):
    """Build the gallery's two palettes without swapping the app stylesheet.

    ``GalleryWindow`` switches ``ACTIVE_THEME`` while it builds each
    column, and scoped sheets resolve through that. Replacing the
    application stylesheet as well would re-polish every live widget in
    the test process for a view the test is not checking (dv-gkt).
    """
    monkeypatch.setattr("ui.theme.apply_theme", lambda *a, **k: None)


@pytest.fixture(scope="session")
def win(qapp):
    from curation.config import Config
    from ui.main_window import MainWindow

    try:
        cfg = Config.load(None)
    except Exception:
        cfg = Config()
    # The session window must not read a developer's saved table layout or
    # local state: either can re-sort/replace rows mid-test (2026-11-25).
    cfg.app.workspace = Path(tempfile.mkdtemp(prefix="docent-ui-session-"))
    window = MainWindow(cfg)
    try:
        # A detail view constructed without cached metadata fires its load
        # on a 100 ms timer as soon as the event loop runs. Tests never
        # await that fetch; left live it hits the real configured instance
        # from the test process and can take it down with an access
        # violation mid-suite (seen as "Windows fatal exception" on the
        # CI runner). Keep the suite off the network.
        from ui.dataset import DatasetDetailView as _DetailView

        _DetailView._on_load_metadata = lambda self: None  # type: ignore[method-assign]
    except Exception:
        pass
    # Shown so layouts activate (geometry assertions in the status-bar
    # tests) — offscreen, so no real window appears.
    window.show()
    for _ in range(10):
        qapp.processEvents()
    yield window
    window.close()
    window.deleteLater()
    qapp.processEvents()
