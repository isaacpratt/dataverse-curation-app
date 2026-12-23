"""Main window: unified title bar (TopNav + window controls) + stacked views.

TopNav IS the window title bar (custom frame: standard window styles with
the native caption stripped via WM_NCCALCSIZE, so no native chrome): it
holds all navigation (Dashboard, dataset chips, Settings, Requirements,
Log) plus custom minimize / maximize-restore / close buttons at the right
edge. Dragging empty TopNav space moves the window (native HTCAPTION on
Windows so snap/Aero keep working); double-click toggles maximize.
Open datasets show as full-title chips (never truncated to DOI). The status
bar's repository badge always shows the chosen Dataverse (base URL +
collection alias).
"""

from __future__ import annotations

# ctypes at module level: only struct *layouts* live here (no handles), so
# this is safe on every platform; all real Win32 calls stay Windows-gated.
import ctypes
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QEnterEvent,
    QIcon,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from curation.config import Config
from ui.commands import Command, CommandRegistry
from ui.dashboard import DashboardView
from ui.dialogs import show_warning
from ui.i18n import t
from ui.theme import (
    ACTIVE_THEME,
    role,
    transparent_surface_qss,
)
from ui.widgets import (
    AppButton,
    make_caption_label,
    make_split_chip,
    set_chip_room_limited,
    set_icon,
    set_sheet,
)

if TYPE_CHECKING:
    from ui.settings_dialog import SettingsPane


def _declare_dwm_signatures(dwmapi: Any, margins_type: Any) -> None:
    """Declare ctypes signatures for the DWM calls (Windows-only helper).

    Without argtypes ctypes coerces every argument to 32-bit int, silently
    truncating 64-bit HWNDs, so DWM calls fail while reporting nothing
    useful. Declared once here so both the window code and tests share them.
    Never raises.
    """
    try:
        import ctypes
        from ctypes import wintypes

        dwmapi.DwmExtendFrameIntoClientArea.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(margins_type),
        ]
        dwmapi.DwmExtendFrameIntoClientArea.restype = ctypes.HRESULT
        dwmapi.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
        ]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.HRESULT
        dwmapi.DwmGetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
        ]
        dwmapi.DwmGetWindowAttribute.restype = ctypes.HRESULT
    except Exception:
        pass


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


# DWMWA_CLOAK: keep a window out of DWM composition while it is prepared.
_DWMWA_CLOAK = 13


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [
        ("length", ctypes.c_uint),
        ("flags", ctypes.c_uint),
        ("showCmd", ctypes.c_uint),
        ("ptMinPosition", _POINT),
        ("ptMaxPosition", _POINT),
        ("rcNormalPosition", _RECT),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", ctypes.c_uint),
    ]


class _NccalcsizeParams(ctypes.Structure):
    _fields_ = [("rgrc", _RECT * 3), ("lppos", ctypes.c_void_p)]


class _DwmWindow(Protocol):
    """The slice of a window the DWM helpers need.

    The real window (MainWindow) and the test doubles in
    ``ui/tests/test_dwm_frame.py`` both satisfy it, so the frame and cloak
    helpers can be exercised without a live QWidget (dv-hcg.28).
    """

    _hwnd: int

    def winId(self) -> int: ...

    def isMaximized(self) -> bool: ...


_SW_SHOWMAXIMIZED = 3
_MONITOR_DEFAULTTONEAREST = 2


def _user32() -> Any:
    """user32 with the signatures this module needs, configured once."""
    import ctypes
    from ctypes import wintypes

    existing = globals().get("_USER32_CONFIGURED")
    handle = ctypes.windll.user32
    if not existing:
        handle.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        handle.MonitorFromWindow.restype = wintypes.HANDLE
        handle.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)]
        handle.GetMonitorInfoW.restype = wintypes.BOOL
        handle.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(_WINDOWPLACEMENT)]
        handle.GetWindowPlacement.restype = wintypes.BOOL
        globals()["_USER32_CONFIGURED"] = True
    return handle


def _work_area_for_hwnd(hwnd: int) -> tuple[int, int, int, int] | None:
    """Work area (taskbar-excluded) of the monitor holding hwnd.

    Returns (left, top, right, bottom) or None when it cannot be
    determined. Pure ctypes — no Qt, so unit tests can call it with any
    real HWND (e.g. the desktop window) without a display widget.
    """
    try:
        import ctypes
        from ctypes import wintypes

        user32 = _user32()
        monitor = user32.MonitorFromWindow(wintypes.HWND(hwnd), _MONITOR_DEFAULTTONEAREST)
        if not monitor:
            return None
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return None
        rc = info.rcWork
        if rc.right <= rc.left or rc.bottom <= rc.top:
            return None
        return (rc.left, rc.top, rc.right, rc.bottom)
    except Exception:
        return None


def _maximized_client_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """Client rect to enforce while maximized, else None.

    Caption-style windows overscan the screen edges when maximized (to
    hide their borders); since WM_NCCALCSIZE claims the whole window as
    client area, unconstrained content would slide under the taskbar and
    screen edges. Returns the monitor work area when the window is
    maximized so the handler can inset the client rect.
    """
    try:
        import ctypes
        from ctypes import wintypes

        user32 = _user32()
        placement = _WINDOWPLACEMENT()
        placement.length = ctypes.sizeof(_WINDOWPLACEMENT)
        if not user32.GetWindowPlacement(wintypes.HWND(hwnd), ctypes.byref(placement)):
            return None
        if int(placement.showCmd) != _SW_SHOWMAXIMIZED:
            return None
        return _work_area_for_hwnd(hwnd)
    except Exception:
        return None


# Caption-button chrome (the only widgets styled inline in this module).
# [hovered="true"] mirrors :hover because the background must repaint
# deterministically: a cursor that teleports onto the button (SetCursorPos,
# remote sessions) can have its first paint run before Qt settles the
# :hover state, leaving the background white while the cursor sits still.
# The property forces a restyle from enter/leaveEvent instead of relying
# on the state-driven paint.
#
# These are window chrome, not app buttons: a frameless window's caption
# control keeps the square Windows caption face and the red close hover,
# which the kit's button kinds cannot express (the marker at the call
# site records that exception).
# QStyle standard pixmaps: the exact glyphs Windows paints in a native
# caption (text characters never matched them, especially restore).
_CAPTION_GLYPHS = {
    "min": QStyle.StandardPixmap.SP_TitleBarMinButton,
    "max": QStyle.StandardPixmap.SP_TitleBarMaxButton,
    "restore": QStyle.StandardPixmap.SP_TitleBarNormalButton,
    "close": QStyle.StandardPixmap.SP_TitleBarCloseButton,
}

# Caption labels come from the catalogue. The tables keep every lookup
# static — a built-up key ("main.caption." + kind) would hide the key from
# ui/tests/test_strings.py, which proves every referenced key exists.
_CAPTION_KEYS = {
    "min": "main.caption.min",
    "max": "main.caption.max",
    "restore": "main.caption.restore",
    "close": "main.caption.close",
}
_CAPTION_A11Y_KEYS = {
    "min": "main.caption.min_a11y",
    "max": "main.caption.max_a11y",
    "restore": "main.caption.restore_a11y",
    "close": "main.caption.close_a11y",
}


def _tinted_icon(source: QIcon, color: str, size: int = 16) -> QIcon:
    """Recolour an icon to a solid colour, keeping its alpha shape.

    QStyle's caption glyphs are baked in a fixed dark colour; the close
    button needs the native white glyph once its hover fill turns red.
    """
    try:
        pm = source.pixmap(size, size)
        out = QPixmap(pm.size())
        out.fill(Qt.GlobalColor.transparent)
        painter = QPainter(out)
        try:
            # Draw the glyph first, then recolour it: SourceIn keeps the
            # source's alpha but replaces its RGB with the fill colour.
            painter.drawPixmap(0, 0, pm)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(out.rect(), QColor(color))
        finally:
            painter.end()
        return QIcon(out)
    except Exception:
        return source


class _CaptionButton(QPushButton):
    """Windows caption button (minimize / maximize / restore / close).

    The glyphs are painted as the thin, 1px shapes a modern Windows caption
    uses. QStyle's standard pixmaps are the older, heavy outlined variants
    (a filled square, an X in a box), which do not match the system chrome
    on current Windows (dv-gl4p). The close glyph flips to white-on-red on
    hover/press, like the real thing.
    """

    def __init__(self, kind: str, parent: QWidget | None = None) -> None:
        super().__init__("", parent)
        self._kind = kind
        self._hovered = False
        # Windows caption buttons run the full height of the title bar;
        # TopNav is 48px, so the hover fill meets both edges (no floating
        # 32px chip in the middle of the bar).
        self.setFixedSize(46, 48)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(t(_CAPTION_KEYS.get(kind, _CAPTION_KEYS["close"])))
        self.setAccessibleName(t(_CAPTION_A11Y_KEYS.get(kind, _CAPTION_A11Y_KEYS["close"])))
        self.setIconSize(QSize(14, 14))
        # theme-allow: a frameless window's caption button is window chrome,
        # not an app button (square caption face, red close hover) — the kit's
        # button kinds cannot express it.
        set_sheet(self, "caption_button", kind)
        self.setIcon(QIcon())  # glyphs are painted directly in paintEvent
        self._apply_icon()

    def set_glyph(self, kind: str) -> None:
        """Swap the glyph (maximize <-> restore) and its labels.

        The accessible name follows the action, not the button: a screen
        reader must hear "Restore window" once the window is maximized, not
        "Maximize window" on a button that restores it.
        """
        if kind == self._kind:
            return
        self._kind = kind
        self.setToolTip(t(_CAPTION_KEYS.get(kind, _CAPTION_KEYS["close"])))
        self.setAccessibleName(t(_CAPTION_A11Y_KEYS.get(kind, _CAPTION_A11Y_KEYS["close"])))
        self._apply_icon()

    def _apply_icon(self) -> None:
        """Repaint the hand-drawn glyph (colour depends on hover/theme)."""
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        # Let QSS paint the square caption face and the close hover first.
        super().paintEvent(event)
        hot = self._kind == "close" and (self._hovered or self.underMouse() or self.isDown())
        ink = QColor(role("TEXT_ON_ACCENT") if hot else role("TEXT_PRIMARY"))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(QPen(ink, 1, Qt.PenStyle.SolidLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = self.width() // 2, self.height() // 2
        if self._kind == "min":
            painter.drawLine(cx - 5, cy, cx + 5, cy)
        elif self._kind == "max":
            painter.drawRect(cx - 5, cy - 5, 10, 10)
        elif self._kind == "restore":
            painter.drawRect(cx - 6, cy - 6, 8, 8)
            painter.drawRect(cx - 3, cy - 3, 8, 8)
        else:  # close
            painter.drawLine(cx - 5, cy - 5, cx + 5, cy + 5)
            painter.drawLine(cx + 5, cy - 5, cx - 5, cy + 5)
        painter.end()

    def set_hovered(self, on: bool) -> None:
        """Mirror hover into a dynamic property and force the restyle.

        Qt's :hover state paint can be left stale when the cursor
        teleports onto the button (see ``caption_button_qss``); the property
        rule repaints deterministically from enter/leaveEvent instead.
        """
        on = bool(on)
        if on == self._hovered:
            return
        self._hovered = on
        try:
            self.setProperty("hovered", "true" if on else "false")
            self.style().unpolish(self)
            self.style().polish(self)
        except Exception:
            pass
        self._apply_icon()

    def enterEvent(self, event: QEnterEvent) -> None:
        super().enterEvent(event)
        self.set_hovered(True)

    def leaveEvent(self, event: QEvent) -> None:
        super().leaveEvent(event)
        self.set_hovered(False)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        super().mousePressEvent(event)
        self._apply_icon()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        self._apply_icon()


class _UpdateBadge(QLabel):
    """A small accent dot over the Settings gear when an update is pending.

    Painted, not styled: the dot is part of the nav button it sits on, and
    its fill is the theme's STATE_ERROR_GRAPHIC role, so no palette hex or
    sheet lives in the view.
    """

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setFixedSize(10, 10)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def paintEvent(self, event: QPaintEvent) -> None:
        from ui.theme import role

        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(role("STATE_ERROR_GRAPHIC")))
            painter.drawEllipse(0, 0, self.width() - 1, self.height() - 1)
        finally:
            painter.end()


class MainWindow(QMainWindow):
    def __init__(self, config: Config) -> None:
        super().__init__()
        self._config = config
        self._metadata_cache: dict[str, tuple[dict[str, Any], list[dict[str, Any]]]] = {}
        self._open_pids: list[tuple[str, str]] = []
        # One restore attempt per window (dv-y9ev).
        self._last_view_restored = False
        # One palette and one shortcut map at a time (dv-4w4g): the refs are
        # nulled when the widget is destroyed, so reopening always builds a
        # fresh dialog instead of stacking another on top.
        self._palette: QWidget | None = None
        self._shortcuts_overlay: QWidget | None = None
        self.setWindowTitle(t("main.window_title"))
        # Window-level icon so the Windows taskbar always shows the 16x16
        # mark (main.py also sets it on QApplication; dialogs inherit).
        try:
            from PySide6.QtGui import QIcon

            from ui.theme import mark_icon_path

            _icon = mark_icon_path()
            if _icon:
                self.setWindowIcon(QIcon(_icon))
        except Exception:
            pass
        self.resize(1320, 860)
        # Floor the window so layout minimums (tall detail header, Response
        # page editors) cannot force-grow it past a usable size; content
        # that needs more room scrolls inside its pane instead.
        self.setMinimumSize(960, 640)
        # Custom frame, standard behavior: keep the normal window styles
        # (caption + thick frame) so DWM draws the border/shadow/snap, and
        # strip the native caption via WM_NCCALCSIZE in nativeEvent — the
        # TopNav below doubles as the title bar (custom min/max/close at
        # its right edge). Native resize/snap is restored via WM_NCHITTEST;
        # Qt fallback drag in eventFilter. A bare FramelessWindowHint window
        # (WS_POPUP, no caption) gets NO DWM shadow even with an extended
        # glass frame, which is how the border/shadow went missing before.
        self.setWindowFlags(Qt.WindowType.Window)
        self._drag_pos: QPoint | None = None
        self._border_width = 8
        # Native handle cache for use inside nativeEvent: NEVER call winId()
        # from a WindowProc callback — forcing native creation there re-enters
        # message processing and recurses until the stack blows up (killed
        # the app once via exactly this path). _apply_dwm_frame refreshes it
        # from safe (non-callback) contexts.
        self._hwnd = 0

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- TopNav doubles as the title bar (compact so nav + caption
        # buttons fit one 48px row; right margin 0 so Close meets the corner)
        self._topnav = QFrame()
        self._topnav.setObjectName("TopNav")
        self._topnav.setFixedHeight(48)
        nav_lay = QHBoxLayout(self._topnav)
        nav_lay.setContentsMargins(12, 0, 0, 0)
        nav_lay.setSpacing(6)

        self._nav_dashboard = AppButton(t("main.nav.dashboard"), kind="nav-active", size=None)
        self._nav_dashboard.setCursor(Qt.CursorShape.PointingHandCursor)
        self._nav_dashboard.setFixedHeight(32)
        self._nav_dashboard.setToolTip(t("main.nav.dashboard_tip"))
        self._nav_dashboard.clicked.connect(self._show_dashboard)
        nav_lay.addWidget(self._nav_dashboard)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        set_sheet(sep, "rule", "QFrame", "BORDER_SUBTLE")
        sep.setFixedWidth(1)
        nav_lay.addWidget(sep)

        # Nav group: Settings, Review configuration, Log. Icon-only: Lucide
        # glyph, label lives in the tooltip. (Help and About live in Settings.)
        self._nav_settings = AppButton("", kind="nav", size=None)
        self._nav_settings.setCheckable(True)
        self._nav_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self._nav_settings.setFixedSize(32, 32)
        self._nav_settings.setToolTip(t("main.nav.settings"))
        self._nav_settings.setAccessibleName(t("main.nav.settings"))
        self._nav_settings.toggled.connect(self._on_settings_toggled)
        nav_lay.addWidget(self._nav_settings)
        # Pending-update dot on the gear. Cleared when the user opens
        # About; re-armed on the next launch while an update stays pending.
        self._update_badge_cleared = False
        self._settings_badge = _UpdateBadge(self._nav_settings)
        self._settings_badge.move(22, 1)

        self._nav_requirements = AppButton("", kind="nav", size=None)
        self._nav_requirements.setCursor(Qt.CursorShape.PointingHandCursor)
        self._nav_requirements.setFixedSize(32, 32)
        self._nav_requirements.setToolTip(t("main.nav.rules"))
        self._nav_requirements.setAccessibleName(t("main.nav.rules"))
        self._nav_requirements.clicked.connect(self._show_review_config)
        nav_lay.addWidget(self._nav_requirements)

        self._nav_log = AppButton("", kind="nav", size=None)
        self._nav_log.setCheckable(True)
        self._nav_log.setCursor(Qt.CursorShape.PointingHandCursor)
        self._nav_log.setFixedSize(32, 32)
        self._nav_log.setToolTip(t("main.nav.log"))
        self._nav_log.setAccessibleName(t("main.nav.log"))
        self._nav_log.toggled.connect(self._on_log_toggled)
        nav_lay.addWidget(self._nav_log)

        # Help and About are settings pages now (dv-mqts): they are no longer
        # separate top-level destinations, so the nav bar carries no buttons
        # for them. ``_show_pane("help"/"about")`` still routes to Settings.
        self._nav_help_index = None
        self._nav_help = None
        self._sync_nav_icons()

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.VLine)
        set_sheet(sep2, "rule", "QFrame", "BORDER_SUBTLE")
        sep2.setFixedWidth(1)
        nav_lay.addWidget(sep2)

        # Open dataset chips — full titles, never DOI-truncated
        self._chips_wrap = QWidget()
        self._chips_wrap.setObjectName("ChipsWrap")
        self._chips_wrap.setStyleSheet(transparent_surface_qss("ChipsWrap", theme=ACTIVE_THEME))
        self._chips_wrap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._chips_lay = QHBoxLayout(self._chips_wrap)
        self._chips_lay.setContentsMargins(4, 0, 8, 0)
        self._chips_lay.setSpacing(8)
        nav_lay.addWidget(self._chips_wrap, 1)

        # ---- Unified window controls (replace the native title bar) ----
        # 46x32 Windows-standard caption buttons, zero gap, flush to the
        # top-right corner (nav layout right margin is 0 for this reason).
        self._win_controls = QWidget()
        self._win_controls.setObjectName("WinControls")
        self._win_controls.setStyleSheet(transparent_surface_qss("WinControls", theme=ACTIVE_THEME))
        win_lay = QHBoxLayout(self._win_controls)
        win_lay.setContentsMargins(6, 0, 0, 0)
        win_lay.setSpacing(0)
        self._btn_min = _CaptionButton("min", self)
        self._btn_min.clicked.connect(self.showMinimized)
        win_lay.addWidget(self._btn_min)
        self._btn_max = _CaptionButton("max", self)
        self._btn_max.clicked.connect(self._on_max_restore)
        win_lay.addWidget(self._btn_max)
        self._btn_close = _CaptionButton("close", self)
        self._btn_close.clicked.connect(self.close)
        win_lay.addWidget(self._btn_close)
        nav_lay.addWidget(self._win_controls, 0)
        # Fallback drag for non-Windows (Windows uses HTCAPTION in
        # nativeEvent so snap/Aero keep working).
        self._topnav.installEventFilter(self)

        root.addWidget(self._topnav)

        # ---- Stacked pages (full-page views) ----
        self._stack = QStackedWidget()
        root.addWidget(self._stack, 1)

        # Hide the native menu bar — everything is in TopNav now
        try:
            self.menuBar().setVisible(False)
        except Exception:
            pass

        # Keyboard shortcuts previously on menu actions. Keep refs so Qt
        # does not garbage-collect them (required on some bindings).
        # The list is the app-level half of the shortcut map (dv-khjy): the
        # palette and the ? overlay are built from the same commands.
        # All five are WindowShortcuts, so they fire from any child widget
        # (settings pages, the detail view, the response composer). The "?"
        # chord is a real QShortcut too (dv-efdz): a type-ahead list swallows
        # the key before MainWindow.keyPressEvent ever sees it, and Qt's
        # ShortcutOverride keeps the same shortcut out of text fields.
        try:
            self._shortcuts = [
                QShortcut(
                    QKeySequence("Ctrl+,", QKeySequence.SequenceFormat.PortableText),
                    self,
                    self._open_settings,
                ),
                QShortcut(
                    QKeySequence("Ctrl+L", QKeySequence.SequenceFormat.PortableText),
                    self,
                    self._show_log,
                ),
                QShortcut(
                    QKeySequence("Alt+Left", QKeySequence.SequenceFormat.PortableText),
                    self,
                    self._show_dashboard,
                ),
                QShortcut(
                    QKeySequence("Ctrl+K", QKeySequence.SequenceFormat.PortableText),
                    self,
                    self.open_command_palette,
                ),
                QShortcut(
                    QKeySequence("?", QKeySequence.SequenceFormat.PortableText),
                    self,
                    self.show_shortcut_overlay,
                ),
            ]
        except Exception:
            self._shortcuts = []

        # Hide the native menu bar — everything is in TopNav now
        try:
            self.menuBar().setVisible(False)
        except Exception:
            pass
        # No status bar: repository scope lives in the dashboard title.

        self._dashboard = DashboardView(config)
        self._dashboard.openRequested.connect(self._open_dataset)
        # First-run empty-state card: "Open Settings" jumps to the API key pane.
        self._dashboard.settingsRequested.connect(self._open_settings)
        self._stack.addWidget(self._dashboard)
        # Every other page is built on first use. Building all five up front
        # cost roughly 0.7 s before the first frame (Review configuration
        # alone lays out a 112-row rules table), and none of them is needed
        # to show the dashboard. The lazy builders below add a page to the
        # stack the first time its nav entry is used.
        self._review_config: Any = None
        self._settings: Any = None
        self._settings_page: Any = None
        # Help and About are hosted inside Settings now (dv-mqts); these are
        # aliases to the hosted panes, kept for callers that reach for them.
        self._about: Any = None
        self._help: Any = None
        self._log_page: Any = None
        # Content role to return to when a settings/log page closes.
        self._pane_return: str | None = None
        self._detail: Any = None

        # First run with no instance configured: Settings is the only useful
        # page, so build it now (this is the one deliberate eager pane).
        if not self._config.dataverse.base_url:
            self._open_settings()

        # Create the native window now and keep it out of DWM composition
        # until reveal(). Mapping a window shows its client before Qt's first
        # paint (~100 ms of empty window), and the native caption can flash
        # for a frame before WM_NCCALCSIZE is re-asserted; neither can happen
        # while the window is cloaked.
        self._revealed = False
        self._cloaked = False
        try:
            self._hwnd = int(self.winId())
            self._apply_dwm_frame()
            self._cloaked = self._cloak_window(True)
        except Exception:
            self._cloaked = False

        # "Auto" used to read the OS once, when Settings was saved. Qt can
        # report changes live, so follow them while the mode is auto.
        self._install_os_theme_watcher()

        # Update badge on the Settings gear: visible from launch while an
        # update stays pending, re-armed after every restart, and hidden
        # for the rest of the session once the user opens About.
        try:
            from ui import updater

            updater.bus().stateChanged.connect(lambda *_args: self._sync_update_badge())
        except Exception:
            pass
        self._sync_update_badge()

    def _install_os_theme_watcher(self) -> None:
        """Follow the OS colour scheme while the configured mode is auto."""
        from PySide6.QtWidgets import QApplication

        app = cast(Any, QApplication.instance())
        if not isinstance(app, QApplication):
            return
        try:
            app.styleHints().colorSchemeChanged.connect(self._on_os_theme_changed)
        except Exception:
            # Older Qt has no signal; the setting still applies on save.
            pass

    def _on_os_theme_changed(self, *_args: object) -> None:
        """Repaint for a live OS scheme change, but only in Auto mode."""
        from PySide6.QtWidgets import QApplication

        if getattr(self._config.app, "theme_mode", "light") != "auto":
            return
        app = cast(Any, QApplication.instance())
        if not isinstance(app, QApplication):
            return
        from ui.theme import apply_theme, detect_os_theme, set_active_theme

        name = detect_os_theme()
        set_active_theme(name)
        apply_theme(app, name, retheme=True)

    # -- status / repo badge -------------------------------------------

    @staticmethod
    def _wrap_pane_page(pane: QWidget) -> QWidget:
        """Scroll-wrapped stack page for a tall pane.

        The scroll area (not the pane) joins the stack, so the page's
        sizeHint stays small and opening it never resizes the window —
        overflow scrolls instead.
        """
        scroll = QScrollArea()
        scroll.setObjectName("PanePageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        # One sheet: the page background for the viewport plus the page
        # lane for its scrollbar (dv-nvt4). Two set_sheet calls would
        # leave only the lane sheet in place (dv-f5yx follow-up).
        set_sheet(
            scroll,
            "page_background_with_lane",
            "QScrollArea#PanePageScroll",
            "SURFACE_PAGE",
        )
        scroll.setWidget(pane)
        return scroll

    # -- command palette and shortcut map (dv-lv0m, dv-khjy) --------------

    def command_registry(self) -> CommandRegistry:
        """Every action the palette and the shortcut map can run right now.

        Built fresh on each open: the recent datasets and the detail page's
        commands change with where the curator is, and a stale list is how a
        palette starts lying.
        """
        registry = CommandRegistry()
        registry.extend(self._app_commands())
        detail = getattr(self, "_detail", None)
        if detail is not None:
            try:
                registry.extend(detail.commands())
            except Exception as exc:
                from curation.applog import log

                log(f"command_registry: dataset commands unavailable: {exc}")
        return registry

    def _app_commands(self) -> list[Command]:
        """Return the commands that do not depend on an open dataset."""
        app = t("command.group.app")
        review = t("command.group.review")
        recent = t("command.group.recent")
        commands = [
            Command(
                "cmd.palette",
                t("command.palette.title"),
                app,
                self.open_command_palette,
                "Ctrl+K",
            ),
            Command(
                "cmd.settings",
                t("main.nav.settings"),
                app,
                self._open_settings,
                "Ctrl+,",
            ),
            Command(
                "cmd.review_config",
                t("review.title"),
                app,
                self._show_review_config,
            ),
            Command("cmd.log", t("main.nav.log"), app, self._show_log, "Ctrl+L"),
            Command(
                "cmd.dashboard",
                t("main.nav.dashboard"),
                app,
                self._show_dashboard,
                "Alt+Left",
            ),
            Command(
                "cmd.shortcuts",
                t("command.shortcuts.title"),
                app,
                self.show_shortcut_overlay,
                "?",
            ),
        ]
        if getattr(self, "_detail", None) is not None:
            commands.append(
                Command(
                    "cmd.next_unreviewed",
                    t("command.label.next_unreviewed"),
                    review,
                    self._next_unreviewed,
                )
            )
            commands.append(
                Command(
                    "cmd.previous_unreviewed",
                    t("command.label.previous_unreviewed"),
                    review,
                    self._previous_unreviewed,
                )
            )
        for index, (pid, title) in enumerate(list(getattr(self, "_open_pids", []) or [])):
            label = str(title or pid).strip() or pid
            commands.append(
                Command(
                    f"cmd.recent.{index}",
                    label,
                    recent,
                    self._open_recent(pid, label),
                    tip=pid,
                )
            )
        return commands

    def _open_recent(self, pid: str, title: str) -> Callable[[], None]:
        """Return a closure that reopens one recent dataset (never a lambda)."""

        def _open() -> None:
            self._open_dataset(pid, title)

        return _open

    def open_command_palette(self) -> None:
        """Show the searchable action list (Ctrl+K), one at a time (dv-4w4g)."""
        from ui.command_palette import build_command_palette

        existing = self._palette
        if existing is not None and existing.isVisible():
            # Already open: bring it to the front rather than stacking a
            # second palette on top of the first.
            existing.raise_()
            existing.activateWindow()
            return
        if existing is not None:
            existing.close()
            existing.deleteLater()

        # Activation goes through _run_command - the one path the app and
        # the tests share. Keep a reference so the dialog (and its registry)
        # outlives this call.
        palette = build_command_palette(
            self.command_registry(), self, on_activate=self._run_command
        )
        self._palette = palette
        # Null the ref when the widget is destroyed, so a later open always
        # builds fresh. Identity-guarded: a destroyed signal from a replaced
        # palette can arrive after the new one was assigned (dv-4w4g).
        palette.destroyed.connect(lambda *_a, w=palette: self._drop_palette(w))
        palette.show()

    def _drop_palette(self, widget: QWidget) -> None:
        """Forget a destroyed palette reference (identity-guarded, dv-4w4g)."""
        if self._palette is widget:
            self._palette = None

    def show_shortcut_overlay(self) -> None:
        """Show the shortcut map (?), one at a time (dv-4w4g)."""
        from ui.command_palette import build_shortcut_overlay

        existing = self._shortcuts_overlay
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            return
        if existing is not None:
            existing.close()
            existing.deleteLater()

        overlay = build_shortcut_overlay(self.command_registry(), self)
        self._shortcuts_overlay = overlay
        # Same single-instance discipline as the palette: null the ref on
        # destroy so the next open builds fresh (dv-4w4g).
        overlay.destroyed.connect(lambda *_a, w=overlay: self._drop_overlay(w))
        overlay.show()

    def _drop_overlay(self, widget: QWidget) -> None:
        """Forget a destroyed overlay reference (identity-guarded, dv-4w4g)."""
        if self._shortcuts_overlay is widget:
            self._shortcuts_overlay = None

    def _run_command(self, command_id: str) -> None:
        """Run one palette entry through the registry it came from.

        Failures are not swallowed here: they propagate to the palette,
        which logs them, shows them and stays open (dv-8eh9). This method
        is the thin find-then-run half of that path.
        """
        command = self.command_registry().find(command_id)
        if command is None:
            return
        command.handler()

    # -- the review loop (dv-lv0m) ----------------------------------------

    def _reviewed_pids(self) -> set[str]:
        """Datasets that already carry a committed decision."""
        from curation.storage import open_state

        try:
            return open_state(Path(self._config.app.workspace)).list_action_datasets("decision")
        except Exception:
            return set()

    def _queue_pids(self) -> list[str]:
        """Return the queue in the order the curator sees it."""
        out: list[str] = []
        try:
            for row in getattr(self._dashboard, "_datasets", None) or []:
                if isinstance(row, dict):
                    pid = str(row.get("persistent_id") or "")
                    if pid:
                        out.append(pid)
        except Exception:
            pass
        return out

    def _step_unreviewed(self, step: int) -> None:
        """Open the next/previous dataset in the queue without a decision."""
        pids = self._queue_pids()
        if not pids:
            self._note_unreviewed("command.note.queue_empty")
            return
        reviewed = self._reviewed_pids()
        current = ""
        detail = getattr(self, "_detail", None)
        if detail is not None:
            current = str(getattr(detail, "_pid", "") or "")
        start = 0
        if current in pids:
            start = (pids.index(current) + step) % len(pids)
        ordered = [pids[(start + i * step) % len(pids)] for i in range(len(pids))]
        for pid in ordered:
            if pid not in reviewed:
                self._open_dataset(pid, self._title_for(pid))
                return
        self._note_unreviewed("command.note.nothing_unreviewed")

    def _note_unreviewed(self, key: str) -> None:
        """Surface a review-loop dead-end on the page the curator is on (dv-biyj).

        The review-loop commands only exist while a dataset page is open, so
        at the end of a review session the curator is on the detail page -
        writing the note to the dashboard's status pill hid it on the page
        underneath. When the detail page is the current page, route the note
        to its header status chip; otherwise fall back to the dashboard note.
        """
        detail = getattr(self, "_detail", None)
        if detail is not None and self._content_role() == "detail":
            set_status = getattr(detail, "_set_status", None)
            if set_status is not None:
                set_status(t(key), tone="info")
                return
        self._dashboard.show_note(t(key))

    def _title_for(self, pid: str) -> str:
        row = None
        try:
            row = self._dashboard.dataset_row(pid)
        except Exception:
            row = None
        if isinstance(row, dict):
            return str(row.get("title") or "").strip() or pid
        return pid

    def _next_unreviewed(self) -> None:
        """Open the next dataset in the queue that still needs a decision."""
        self._step_unreviewed(1)

    def _previous_unreviewed(self) -> None:
        """Open the previous dataset in the queue that still needs a decision."""
        self._step_unreviewed(-1)

    # -- lazy pages -----------------------------------------------------
    #
    # Each builder is idempotent and returns the pane itself (the stack page
    # for the scroll-wrapped panes lives beside it). Keeping this off the
    # construction path is what lets the window appear before the heavy
    # widgets exist.

    def _ensure_settings(self) -> SettingsPane:
        """Build the Settings pane on first use and return it."""
        if self._settings is None:
            from ui.settings_dialog import SettingsPane

            self._settings = SettingsPane(self._config)
            self._settings.saved.connect(self._on_settings_saved)
            self._settings.configurationChanged.connect(self._on_configuration_changed)
            # The Help page's one signal: the request log. Its shortcut map
            # gets the same live registry the palette and the ? overlay use.
            self._settings.open_log_requested.connect(self._show_log)
            self._settings.set_help_command_provider(self.command_registry)
            # The pane is its own fixed card: each settings tab scrolls
            # inside it (dv-zif3), so the pane joins the stack directly —
            # no outer scroll wrapper that could add a page-wide scrollbar.
            self._settings_page = self._settings
            self._stack.addWidget(self._settings_page)
        return cast("SettingsPane", self._settings)

    def _ensure_about(self) -> QWidget:
        """Return the About page, hosted inside Settings (dv-mqts)."""
        self._show_pane("about")
        pane = getattr(getattr(self, "_settings", None), "_about_pane", None)
        self._about = pane
        return cast(QWidget, pane)

    def _ensure_help(self) -> QWidget:
        """Return the Help page, hosted inside Settings (dv-mqts)."""
        self._show_pane("help")
        pane = getattr(getattr(self, "_settings", None), "_help_pane", None)
        self._help = pane
        return cast(QWidget, pane)

    def _ensure_log(self) -> QWidget:
        """Build the full-page log view on first use and return it."""
        if self._log_page is None:
            from ui.log_panel import LogPage

            self._log_page = LogPage(self)
            self._stack.addWidget(self._log_page)
        return cast(QWidget, self._log_page)

    def start_background_load(self) -> None:
        """Paint the cached dashboard, then start the first crawl.

        Called once by main.py after the window's first frame, so startup
        never waits for the cache apply, local state reads or the network.
        Idempotent; tests and embedded windows may skip it entirely.
        """
        try:
            self._dashboard.start_background_load()
        except Exception:
            pass

        # The cached queue is in place now, so the last open dataset can be
        # resolved against it (dv-y9ev). A miss is quiet: the dashboard is
        # where the curator already is.
        self.restore_last_view()

        # The Settings module pulls in curation.client/requests on first
        # import (~400ms). Warm it while the dashboard paints so clicking
        # Settings never pays that cost (dv-sfkb).
        def _warm_settings() -> None:
            try:
                import ui.settings_dialog  # noqa: F401
            except Exception:
                pass

        QTimer.singleShot(0, _warm_settings)

    # -- last open dataset (dv-y9ev) --------------------------------------

    def _last_view_record(self) -> dict[str, Any] | None:
        """Return the persisted last view when it belongs to this instance+token."""
        from curation.storage import last_view_for

        try:
            workspace = Path(self._config.app.workspace)
            base_url = str(getattr(self._config.dataverse, "base_url", "") or "")
            token = str(getattr(self._config.dataverse, "api_token", "") or "")
            return last_view_for(workspace, base_url, token)
        except Exception:
            return None

    def _remember_last_view(self, persistent_id: str, page: str, section: str) -> None:
        """Persist where the curator is (best-effort, never raises)."""
        from curation.storage import write_last_view

        try:
            title = ""
            detail = getattr(self, "_detail", None)
            if detail is not None and getattr(detail, "_pid", None) == persistent_id:
                title = str(getattr(detail, "_title", "") or "")
            write_last_view(
                Path(self._config.app.workspace),
                str(getattr(self._config.dataverse, "base_url", "") or ""),
                str(getattr(self._config.dataverse, "api_token", "") or ""),
                persistent_id,
                page,
                section,
                title,
            )
        except Exception:
            pass

    def _forget_last_view(self, persistent_id: str = "") -> None:
        """Drop the record when it is stale or the curator left the dataset."""
        from curation.storage import clear_last_view, read_last_view

        try:
            if persistent_id:
                record = read_last_view(Path(self._config.app.workspace))
                if record is not None and record.get("pid") != persistent_id:
                    return
            clear_last_view(Path(self._config.app.workspace))
        except Exception:
            pass

    def _resolve_last_view(self, persistent_id: str) -> tuple[str, dict[str, Any] | None] | None:
        """(title, queue row) when the dataset still resolves, else None.

        Resolution is local only: the crawled queue first (the row carries
        the title and the state the header wants), then the metadata this
        workspace already holds. Nothing here touches the network.
        """
        try:
            row = self._dashboard.dataset_row(persistent_id)
            if isinstance(row, dict):
                title = str(row.get("title") or "").strip() or persistent_id
                return title, row
        except Exception:
            pass
        cached: str | None = None
        try:
            from ui.dataset import cached_dataset_title

            cached = cached_dataset_title(self._config, persistent_id)
        except Exception:
            cached = None
        if cached:
            return str(cached), None
        return None

    def restore_last_view(self) -> bool:
        """Reopen the last (dataset, page, section) when it still resolves.

        Returns True when a dataset was reopened. A record from another
        instance or account is ignored, and a pid that no longer resolves
        is dropped with one quiet line in the dashboard's status pill
        (dv-y9ev).
        """
        if getattr(self, "_last_view_restored", False):
            return False
        self._last_view_restored = True
        record = self._last_view_record()
        if record is None:
            return False
        pid = str(record.get("pid") or "")
        resolved = self._resolve_last_view(pid)
        if resolved is None:
            self._forget_last_view(pid)
            try:
                self._dashboard.show_note(t("main.restore.unavailable"))
            except Exception:
                pass
            return False
        title, row = resolved
        try:
            self._open_dataset(pid, title, row)
        except Exception:
            return False
        detail = getattr(self, "_detail", None)
        if detail is not None:
            try:
                detail.restore_location(
                    str(record.get("page") or "review"), str(record.get("section") or "")
                )
            except Exception:
                pass
            self._remember_last_view(
                pid,
                str(record.get("page") or "review"),
                str(record.get("section") or ""),
            )
        return True

    def _on_detail_location(self, page: str, section: str) -> None:
        """Remember where the detail page moved, for the next launch."""
        detail = getattr(self, "_detail", None)
        pid = getattr(detail, "_pid", None) if detail is not None else None
        if pid:
            self._remember_last_view(str(pid), page, section)

    # -- slots ----------------------------------------------------------

    def _content_role(self) -> str:
        """Which content the stack shows: dashboard/detail/review/settings/log."""
        try:
            cur = self._stack.currentWidget()
        except Exception:
            return "dashboard"
        if cur is getattr(self, "_settings_page", None):
            return "settings"
        if cur is getattr(self, "_log_page", None):
            return "log"
        if getattr(self, "_review_config", None) is not None and cur is self._review_config:
            return "review"
        if self._detail is not None and cur is self._detail:
            return "detail"
        return "dashboard"

    def _role_widget(self, role: str | None) -> QWidget:
        """Stack widget for a content role (dashboard fallback, never raises)."""
        try:
            if role == "review" and getattr(self, "_review_config", None) is not None:
                return cast(QWidget, self._review_config)
            if role == "detail" and self._detail is not None:
                return cast(QWidget, self._detail)
        except Exception:
            pass
        return self._dashboard

    def _refresh_nav_state(self) -> None:
        """Highlight the active location tab + sync pane toggles with reality."""
        try:
            role = self._content_role()
        except Exception:
            role = "dashboard"
        try:
            self._nav_dashboard.setObjectName("NavActive" if role == "dashboard" else "NavItem")
            self._nav_dashboard.style().unpolish(self._nav_dashboard)
            self._nav_dashboard.style().polish(self._nav_dashboard)
        except Exception:
            pass
        try:
            self._nav_requirements.setObjectName("NavActive" if role == "review" else "NavItem")
            self._nav_requirements.style().unpolish(self._nav_requirements)
            self._nav_requirements.style().polish(self._nav_requirements)
        except Exception:
            pass
        for btn, on in (
            (self._nav_log, role == "log"),
            (self._nav_settings, role == "settings"),
        ):
            try:
                btn.blockSignals(True)
                btn.setChecked(bool(on))
            except Exception:
                pass
            finally:
                try:
                    btn.blockSignals(False)
                except Exception:
                    pass
        self._sync_nav_icons()

    def _set_nav_icon(self, btn: QPushButton, name: str, active: bool) -> None:
        """Lucide glyph for a nav button, tinted to its active state."""
        try:
            color = "TEXT_ON_SECONDARY" if active else "TEXT_MUTED"
            set_icon(btn, name, color=color, size=16)
            btn.setIconSize(QSize(16, 16))
        except Exception:
            pass

    def _sync_nav_icons(self) -> None:
        """Match each icon's tint to the text colour its state uses."""
        try:
            self._set_nav_icon(self._nav_settings, "settings", self._nav_settings.isChecked())
            self._set_nav_icon(
                self._nav_requirements,
                "square-pen",
                self._nav_requirements.objectName() == "NavActive",
            )
            self._set_nav_icon(self._nav_log, "square-text", self._nav_log.isChecked())
        except Exception:
            pass

    def _pending_update_version(self) -> str | None:
        try:
            from ui import updater

            return updater.pending_version()
        except Exception:
            return None

    def _sync_update_badge(self) -> None:
        """Show the gear dot while an update waits and the user has not seen About."""
        badge = getattr(self, "_settings_badge", None)
        if badge is None:
            return
        pending = self._pending_update_version()
        badge.setVisible(bool(pending) and not getattr(self, "_update_badge_cleared", False))

    def _clear_update_badge(self) -> None:
        """User opened About: hide the dot for the rest of this session."""
        self._update_badge_cleared = True
        badge = getattr(self, "_settings_badge", None)
        if badge is not None:
            badge.hide()

    def _can_leave_settings(self) -> bool:
        """Guard every exit from a dirty Settings pane."""
        if self._content_role() != "settings":
            return True
        pane = getattr(self, "_settings", None)
        if pane is None:
            return True
        try:
            return bool(pane.confirm_leave(self))
        except Exception:
            return True

    def _show_pane(self, name: str | None) -> bool:
        """Show one pane exclusively (settings/log) or return to content.

        Help and About are Settings pages now (dv-mqts). Returns False when a
        dirty Settings pane cancelled the switch.
        """
        try:
            role = self._content_role()
            if role == "settings" and name != "settings" and not self._can_leave_settings():
                self._refresh_nav_state()
                return False
            if name in ("settings", "about", "help"):
                if name == "about":
                    self._clear_update_badge()
                self._open_settings_page(name, role)
            elif name == "log":
                self._open_log_page(role)
            elif name is None and role in ("settings", "about", "help", "log"):
                # Close pane: return to previous content.
                self._stack.setCurrentWidget(self._role_widget(getattr(self, "_pane_return", None)))
                self._pane_return = None
            # Any other name: stack untouched.
        except Exception:
            pass
        self._refresh_nav_state()
        return True

    def _open_settings_page(self, name: str, role: str) -> None:
        """Show Settings, with Help or About selected when asked (dv-mqts)."""
        if role not in ("settings", "about", "help"):
            self._pane_return = role
        self._ensure_settings()
        if name in ("about", "help"):
            try:
                self._settings.select_page(name)
                if name == "about":
                    self._about = self._settings._about_pane
                else:
                    self._help = self._settings._help_pane
            except Exception:
                pass
        if self._stack.currentWidget() is not self._settings_page:
            self._stack.setCurrentWidget(self._settings_page)

    def _open_log_page(self, role: str) -> None:
        """Switch to the log page, remembering where we came from."""
        if role not in ("log", "settings", "about", "help"):
            self._pane_return = role
        page = self._ensure_log()
        if self._stack.currentWidget() is not page:
            self._stack.setCurrentWidget(page)

    def _on_log_toggled(self, checked: bool) -> None:
        self._show_pane("log" if checked else None)

    def _on_settings_toggled(self, checked: bool) -> None:
        if not self._show_pane("settings" if checked else None):
            # Cancel kept the pane open; snap the toggle back without
            # re-entering this handler.
            try:
                self._nav_settings.blockSignals(True)
                self._nav_settings.setChecked(True)
            finally:
                try:
                    self._nav_settings.blockSignals(False)
                except Exception:
                    pass
                self._refresh_nav_state()

    def _show_about(self) -> None:
        self._show_pane("about")
        self._about = getattr(getattr(self, "_settings", None), "_about_pane", None)

    def _show_help(self) -> None:
        self._show_pane("help")
        self._help = getattr(getattr(self, "_settings", None), "_help_pane", None)

    def _open_settings(self) -> None:
        self._show_pane("settings")

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Pass unhandled keys on to Qt's default handling.

        The "?" shortcut map used to live here, reached only when no child
        consumed the key - a type-ahead list (the Settings nav) swallowed it
        first, so the map could not open from there. It is a WindowShortcut
        on the window now (dv-efdz), which fires from every child widget
        while Qt's ShortcutOverride keeps it out of text fields.
        """
        try:
            super().keyPressEvent(event)
        except Exception:
            pass

    def _on_configuration_changed(self) -> None:
        # A different server or account invalidates the last open dataset
        # (dv-y9ev): the record is keyed, so a mismatch is never restored,
        # and dropping it keeps a later switch back from reopening a stale pid.
        self._forget_last_view_on_config_change()
        try:
            self._dashboard.reload()
        except Exception as exc:
            show_warning(
                self,
                t("main.warnings.dashboard_title"),
                t("main.warnings.dashboard_refresh", exc=exc),
            )

    def _on_settings_saved(self) -> None:
        # Autosave emits `saved` on every persist (debounce, editingFinished,
        # theme toggle): closing the pane here ejected the curator from
        # Settings mid-edit. The explicit nav toggle still closes it via
        # _on_settings_toggled -> _show_pane(None) after confirm_leave.
        self._forget_last_view_on_config_change()

    def _forget_last_view_on_config_change(self) -> None:
        """Drop the last view when the instance or the token changed."""
        from curation.storage import clear_last_view, last_view_for, read_last_view

        try:
            workspace = Path(self._config.app.workspace)
            if read_last_view(workspace) is None:
                return
            base_url = str(getattr(self._config.dataverse, "base_url", "") or "")
            token = str(getattr(self._config.dataverse, "api_token", "") or "")
            if last_view_for(workspace, base_url, token) is None:
                clear_last_view(workspace)
        except Exception:
            pass

    def _open_dataset(
        self, persistent_id: str, title: str, row: dict[str, Any] | None = None
    ) -> None:
        # A dirty Settings pane must be resolved before the stack switches.
        if not self._can_leave_settings():
            self._refresh_nav_state()
            return
        # Imported here, not at module level: the detail view drags in the
        # whole network stack (requests, dataverse_client, download manager,
        # metadata rules). None of it is needed to show the dashboard.
        from ui.dataset import DatasetDetailView

        if self._detail is not None:
            # Adopt still-running workers so destroying the view cannot kill
            # a live QThread ("Destroyed while thread is still running").
            # Their slots belong to the dying view, so late signals are
            # dropped safely; deleteLater reaps them on completion.
            self._adopt_running_workers(self._detail)
            # Stop the deferred first load too: it must not start a worker
            # on a view that is about to be destroyed (dv-n1d).
            try:
                self._detail.cancel_pending_loads()
            except Exception:
                pass
            self._stack.removeWidget(self._detail)
            self._detail.deleteLater()
            self._detail = None
        # Update title if we already track this pid (metadata may have loaded)
        found = False
        for i, (pid, _t) in enumerate(self._open_pids):
            if pid == persistent_id:
                self._open_pids[i] = (persistent_id, title or _t or persistent_id)
                found = True
                break
        if not found:
            self._open_pids.append((persistent_id, title or persistent_id))
            if len(self._open_pids) > 6:
                self._open_pids = self._open_pids[-6:]
        cached = self._metadata_cache.get(persistent_id)
        cached_meta, cached_inv = cached if cached else (None, None)
        self._detail = DatasetDetailView(
            self._config,
            persistent_id,
            title,
            cached_metadata=cached_meta,
            cached_inventory=cached_inv,
            dataset_hint=row if isinstance(row, dict) else None,
        )
        self._detail.backRequested.connect(self._show_dashboard)
        self._detail.metadataLoaded.connect(self._cache_metadata)
        self._detail.titleChanged.connect(self._on_detail_title)
        # Where the curator is inside the dataset outlives the launch (dv-y9ev).
        self._detail.locationChanged.connect(self._on_detail_location)
        self._stack.addWidget(self._detail)
        # Swap pages with painting suspended: the new page's first frame would
        # otherwise show the default palette for a moment (the "flash" when
        # opening a dataset) (dv-34xr).
        self._stack.setUpdatesEnabled(False)
        try:
            self._stack.setCurrentWidget(self._detail)
        finally:
            self._stack.setUpdatesEnabled(True)
            self._stack.update()
        # Direct navigation abandons any pane return target.
        self._pane_return = None
        # Rebuild chips AFTER _detail is set so the active one highlights
        self._rebuild_chips()
        self._style_nav_for_detail(True)
        # A dataset the curator opened is where the next launch resumes
        # (dv-y9ev). The page/section refine it as they change.
        self._remember_last_view(persistent_id, "review", "")

    def _on_detail_title(self, pid: str, title: str) -> None:
        for i, (p, _t) in enumerate(self._open_pids):
            if p == pid and title and title != _t:
                self._open_pids[i] = (p, title)
        self._rebuild_chips()

    def _rebuild_chips(self) -> None:
        while self._chips_lay.count():
            item = self._chips_lay.takeAt(0)
            w = item.widget() if item is not None else None
            if w:
                w.deleteLater()
        if not self._open_pids:
            hint = make_caption_label(t("main.no_dataset"))
            self._chips_lay.addWidget(hint)
            self._chips_lay.addStretch()
            return
        # No dataset chip reads active while the dashboard is showing — the
        # Dashboard tab owns the highlight there.
        if self._stack.currentWidget() is self._dashboard or (
            getattr(self, "_review_config", None) is not None
            and self._stack.currentWidget() is self._review_config
        ):
            active_pid = None
        elif self._detail is not None:
            active_pid = getattr(self._detail, "_pid", None)
        else:
            active_pid = None
        for pid, title in self._open_pids:
            # FULL title, never DOI-truncated; tooltip carries the persistent ID.
            # Each chip has an x-icon button to close that dataset.
            label = (title or pid).strip() or pid
            is_active = active_pid is not None and pid == active_pid

            # The chip is two halves of one control: the label opens the
            # dataset, the x closes it. The kit owns that shape.
            # Explicit functions (not lambdas) so mypy can type the defaulted
            # parameters that bind this chip's pid/title.
            def _open(_c: bool = False, p: str = pid, title_: str = title) -> None:
                self._open_dataset(p, title_)

            def _close(_c: bool = False, p: str = pid) -> None:
                self._close_dataset(p)

            chip = make_split_chip(
                label,
                active=is_active,
                tip=t("main.chip_open", label=label, pid=pid),
                close_tip=t("main.chip_close", label=label),
                on_open=_open,
                on_close=_close,
            )
            chip = self._dress_chip(chip)
            self._chips_lay.addWidget(chip)
        self._chips_lay.addStretch()

    def _dress_chip(self, chip: Any) -> Any:
        """Show a chip's full title while the bar has room (dv-gfx.19).

        Qt squeezes the chips proportionally the moment they are added, so
        a short title in an empty nav bar still read "Selecti…". Each chip
        is only allowed to elide once the chips together need more room
        than the row has; the measurement uses each chip's full-title
        request, which ``_ElidedChipButton.sizeHint`` keeps stable.
        """
        wanted = 0
        for i in range(self._chips_lay.count()):
            item = self._chips_lay.itemAt(i)
            widget = item.widget() if item is not None else None
            if widget is not None:
                wanted += widget.sizeHint().width() + self._chips_lay.spacing()
        limited = wanted > max(0, self._chips_wrap.width() - 16)
        set_chip_room_limited(chip, limited)
        return chip

    def closeEvent(self, event: QCloseEvent) -> None:
        # Do not lose unsaved Settings edits on window close.
        if not self._can_leave_settings():
            event.ignore()
            return
        # Never destroy a running QThread: stop the dashboard crawl and
        # adopted workers, requesting interruption and waiting boundedly.
        # Note: QThread.quit() is a no-op for overridden run() loops without
        # an event loop — interruption + wait is what actually stops them.
        try:
            self._dashboard.stop()
        except Exception:
            pass
        workers: list[Any] = []
        try:
            if self._detail is not None:
                workers.extend(self._detail.take_running_workers())
        except Exception:
            pass
        try:
            workers.extend(getattr(self, "_adopted_workers", []) or [])
        except Exception:
            pass
        for worker in workers:
            try:
                worker.requestInterruption()
                # quit() harmless for event-loop workers; wait() covers
                # run()-override workers via interruption polling.
                try:
                    worker.quit()
                except Exception:
                    pass
                worker.wait(5000)
            except Exception:
                pass
        super().closeEvent(event)

    def _adopt_running_workers(self, view: Any) -> None:
        """Reparent live workers so destroying their view cannot kill a QThread."""
        try:
            if not hasattr(self, "_adopted_workers"):
                self._adopted_workers: list[Any] = []
            for worker in view.take_running_workers():
                worker.setParent(self)
                self._adopted_workers.append(worker)
                # deleteLater on finish + drop from tracking.
                worker.finished.connect(worker.deleteLater)
                worker.error.connect(worker.deleteLater)
                try:
                    worker.finished.connect(lambda *a, w=worker: self._forget_worker(w))
                    worker.error.connect(lambda *a, w=worker: self._forget_worker(w))
                except Exception:
                    pass
        except Exception:
            pass

    def _forget_worker(self, worker: Any) -> None:
        try:
            tracked = getattr(self, "_adopted_workers", [])
            if worker in tracked:
                tracked.remove(worker)
        except Exception:
            pass

    def _close_dataset(self, pid: str) -> None:
        """Close one open dataset chip; leaves the detail view if it was active."""
        self._open_pids = [(p, t) for p, t in self._open_pids if p != pid]
        if self._detail is not None and getattr(self._detail, "_pid", None) == pid:
            # Same adoption as _open_dataset: closing mid-metadata/download/
            # checks must not destroy a running QThread.
            self._adopt_running_workers(self._detail)
            # ... and the deferred first load must not start on a view
            # that is about to go (dv-n1d).
            try:
                self._detail.cancel_pending_loads()
            except Exception:
                pass
            was_showing = self._stack.currentWidget() is self._detail
            try:
                self._stack.removeWidget(self._detail)
                self._detail.deleteLater()
            except Exception:
                pass
            self._detail = None
            if was_showing:
                # Detail was on screen: fall back to the dashboard. A
                # settings/about/help page stays put (only its return updates).
                self._stack.setCurrentWidget(self._dashboard)
                self._pane_return = None
            elif getattr(self, "_pane_return", None) == "detail":
                self._pane_return = "dashboard"
            self._style_nav_for_detail(False)
            # The curator closed this dataset: do not reopen it next launch.
            self._forget_last_view(pid)
        self._rebuild_chips()

    def _style_nav_for_detail(self, in_detail: bool) -> None:
        # Legacy entry point: nav state is derived from the stack now.
        try:
            self._refresh_nav_state()
        except Exception:
            pass

    def _cache_metadata(
        self, pid: str, metadata: dict[str, Any], inventory: list[dict[str, Any]]
    ) -> None:
        self._metadata_cache[pid] = (metadata, inventory)

    def _show_dashboard(self) -> None:
        if not self._can_leave_settings():
            self._refresh_nav_state()
            return
        # Leaving the dataset on purpose is a decision about the next launch
        # too: start at the queue (dv-y9ev).
        detail = getattr(self, "_detail", None)
        if detail is not None and self._stack.currentWidget() is detail:
            self._forget_last_view(str(getattr(detail, "_pid", "") or ""))
        self._stack.setCurrentWidget(self._dashboard)
        self._pane_return = None
        self._style_nav_for_detail(False)
        self._rebuild_chips()
        # Pick up sizes/download state recorded while a dataset was open.
        try:
            self._dashboard.refresh_local_columns()
        except Exception:
            pass

    def _show_log(self) -> None:
        # Toggle log page via Ctrl+L
        role = self._content_role()
        self._show_pane(None if role == "log" else "log")

    # -- unified title bar: window controls + drag/resize ----------------

    def _on_max_restore(self) -> None:
        try:
            if self.isMaximized():
                self.showNormal()
            else:
                self.showMaximized()
        except Exception:
            pass
        self._update_max_icon()
        self._apply_dwm_frame()

    def _update_max_icon(self) -> None:
        try:
            if self.isMaximized():
                self._btn_max.set_glyph("restore")
            else:
                self._btn_max.set_glyph("max")
        except Exception:
            pass

    def changeEvent(self, event: QEvent) -> None:
        try:
            super().changeEvent(event)
        except Exception:
            pass
        try:
            if event.type() == QEvent.Type.WindowStateChange:
                self._update_max_icon()
                self._apply_dwm_frame()
                QTimer.singleShot(300, self._heal_caption_strip)
        except Exception:
            pass

    def showEvent(self, event: QShowEvent) -> None:
        # Re-assert the cloak before the first map (normally set in __init__
        # already): a cloaked window is never composited, so neither an empty
        # client nor a transient native caption can flash on screen.
        try:
            if not getattr(self, "_revealed", False):
                self._cloaked = self._cloak_window(True) or bool(getattr(self, "_cloaked", False))
        except Exception:
            pass
        try:
            super().showEvent(event)
        except Exception:
            pass
        # HWND + DWM are ready here; also re-applied on every
        # maximize/restore (see _on_max_restore/changeEvent).
        self._apply_dwm_frame()
        # Strip any caption right away (while still cloaked), then keep the
        # delayed heal for recalculation paths that land after the reveal.
        self._heal_caption_strip()
        QTimer.singleShot(300, self._heal_caption_strip)
        # Safety net for hosts that show the window without main.py's
        # reveal(): never leave it cloaked and invisible.
        if not getattr(self, "_revealed", False):
            QTimer.singleShot(700, self.reveal)

    def reveal(self) -> None:
        """Uncloak the window once its first frame is painted.

        The window is created cloaked (out of DWM composition), so mapping it
        cannot show an empty client or a native caption. main.py calls this
        after the first event-loop pass; the timer in showEvent covers every
        other host. Idempotent and never raises.
        """
        if getattr(self, "_revealed", False):
            return
        self._revealed = True
        try:
            # processEvents() can return before the window's first WM_PAINT,
            # which would reveal a blank client; paint synchronously first.
            self.repaint()
        except Exception:
            pass
        try:
            if getattr(self, "_cloaked", False) and self._cloak_window(False):
                self._cloaked = False
        except Exception:
            pass

    def _heal_caption_strip(self) -> None:
        """Re-assert the stripped frame if Windows ever re-adds a caption.

        WM_NCCALCSIZE must strip non-client space on every recalculation;
        if any path misses it (window recreation, restore from maximized),
        a native title bar reappears above TopNav — the "two bars" bug.
        Measures the real client origin while restored and, when the client
        is inset from the window edge, nudges the frame calculation with
        SWP_FRAMECHANGED so our handler strips it again. No-op off Windows
        or when already correct — never raises.
        """
        try:
            import sys as _sys

            if not _sys.platform.startswith("win") or self.isMaximized():
                return
            hwnd = int(getattr(self, "_hwnd", 0) or 0) or int(self.winId())
            if not hwnd:
                return
            import ctypes
            from ctypes import wintypes

            user32 = _user32()
            wr = wintypes.RECT()
            pt = wintypes.POINT(0, 0)
            user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(wr))
            user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(pt))
            if (pt.y - wr.top) <= 0:
                return  # client starts at the window edge: already stripped
            SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER = 0x0001, 0x0002, 0x0004
            SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x0010, 0x0020
            user32.SetWindowPos(
                wintypes.HWND(hwnd),
                wintypes.HWND(0),
                0,
                0,
                0,
                0,
                SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
        except Exception:
            pass

    def _cloak_window(self: _DwmWindow, cloaked: bool) -> bool:
        """Add or remove this window from DWM composition (Windows only).

        A cloaked window keeps painting normally but is never composited, so
        the first frame can be prepared unseen and revealed in one step.
        Returns True when the attribute was accepted; never raises.
        """
        try:
            import sys as _sys

            if not _sys.platform.startswith("win"):
                return False
            import ctypes
            from ctypes import wintypes

            hwnd = int(getattr(self, "_hwnd", 0) or 0) or int(self.winId())
            if not hwnd:
                return False
            dwmapi = ctypes.windll.dwmapi
            _declare_dwm_signatures(dwmapi, _MARGINS)
            flag = wintypes.BOOL(1 if cloaked else 0)
            hr = dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd),
                _DWMWA_CLOAK,
                ctypes.byref(flag),
                ctypes.sizeof(flag),
            )
            return int(hr) == 0
        except Exception:
            return False

    def _apply_dwm_frame(self: _DwmWindow) -> None:
        """Restore the standard Windows border + drop shadow.

        Frameless windows lose the DWM frame entirely (no border, no
        shadow, square corners). Extending the frame 1px into the client
        area brings back the system-drawn 1px border and shadow while the
        custom TopNav keeps working; maximized windows get zero margins
        (standard: no shadow/border when maximized). Win11 also gets the
        standard rounded corners. No-ops off Windows or when DWM is
        unavailable — never raises.
        """
        try:
            import sys as _sys

            if not _sys.platform.startswith("win"):
                return
            import ctypes
            from ctypes import wintypes

            try:
                hwnd = int(self.winId())
            except Exception:
                return
            if not hwnd:
                return
            self._hwnd = hwnd
            dwmapi = ctypes.windll.dwmapi

            # NOTE: argtypes are REQUIRED here and are configured before any
            # handle is touched (also so tests can assert the declarations).
            # Without them ctypes passes every argument as 32-bit int,
            # truncating the 64-bit HWND, so both calls below fail on 64-bit
            # Python — previously with no trace, which is exactly how the
            # border/shadow went missing.
            _declare_dwm_signatures(dwmapi, _MARGINS)

            margins = _MARGINS(0, 0, 0, 0) if self.isMaximized() else _MARGINS(1, 1, 1, 1)
            dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(margins))
            # Win11 22000+: standard rounded corners (fails harmlessly on
            # Win10, where the attribute does not exist — silent, not raised).
            # DWM frame management is infrastructure, not a Dataverse API
            # call/response, so neither call writes to the app log.
            _DWMWA_WINDOW_CORNER_PREFERENCE = 33
            _DWMWCP_ROUND = 2
            pref = ctypes.c_int(_DWMWCP_ROUND)
            dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd),
                _DWMWA_WINDOW_CORNER_PREFERENCE,
                ctypes.byref(pref),
                ctypes.sizeof(pref),
            )
        except Exception:
            pass

    def _topnav_is_interactive(self, topnav_pos: QPoint) -> bool:
        """Check whether the TopNav point sits on a clickable control."""
        try:
            for btn in self._topnav.findChildren(QPushButton):
                try:
                    if not btn.isVisible():
                        continue
                    # topnav_pos is TopNav-local; map into the button.
                    mapped = btn.mapFrom(self._topnav, topnav_pos)
                    if btn.rect().contains(mapped):
                        return True
                except Exception:
                    continue
        except Exception:
            pass
        return False

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        # Fallback drag for platforms without nativeEvent (non-Windows).
        # Windows uses HTCAPTION in nativeEvent, so this is a no-op there.
        try:
            import sys as _sys

            if obj is self._topnav and not _sys.platform.startswith("win"):
                event = cast(QMouseEvent, event)
                etype = event.type()
                if (
                    etype == QEvent.Type.MouseButtonPress
                    and event.button() == Qt.MouseButton.LeftButton
                ):
                    if not self.isMaximized() and not self._topnav_is_interactive(
                        event.position().toPoint()
                    ):
                        self._drag_pos = (
                            event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                        )
                        return True
                elif etype == QEvent.Type.MouseMove:
                    if (
                        self._drag_pos is not None
                        and event.buttons() & Qt.MouseButton.LeftButton
                        and not self.isMaximized()
                    ):
                        self.move(event.globalPosition().toPoint() - self._drag_pos)
                        return True
                elif etype == QEvent.Type.MouseButtonRelease:
                    self._drag_pos = None
                elif etype == QEvent.Type.MouseButtonDblClick and not self._topnav_is_interactive(
                    event.position().toPoint()
                ):
                    self._on_max_restore()
                    return True
        except Exception:
            pass
        try:
            return super().eventFilter(obj, event)
        except Exception:
            return False

    def nativeEvent(  # noqa: C901 - grandfathered; complexity burns down as dv-hcg decomposition lands
        self, event_type: Any, message: int
    ) -> object:
        """Custom-frame handling on Windows.

        WM_NCCALCSIZE strips the native caption/borders (whole window becomes
        client area); maximized windows are inset to the monitor work area.
        WM_NCHITTEST returns HTCAPTION over empty TopNav space (native drag,
        double-click maximize, Aero snap) and HT* edge codes over the window
        border (native resize). Points over actual buttons stay HTCLIENT so
        clicks work.
        """
        try:
            import sys as _sys

            if _sys.platform.startswith("win"):
                etype = ""
                try:
                    etype = bytes(event_type).decode("ascii", "ignore")
                except Exception:
                    try:
                        etype = event_type.data().decode("ascii", "ignore")
                    except Exception:
                        etype = str(event_type)
                if "windows_generic_MSG" in etype:
                    import ctypes

                    try:
                        addr = message.__int__()
                    except Exception:
                        addr = int(message)
                    msg = ctypes.wintypes.MSG.from_address(addr)
                    WM_NCCALCSIZE = 0x83
                    if msg.message == WM_NCCALCSIZE:
                        # Strip the native caption/borders: the whole window
                        # becomes client area, leaving TopNav as the only
                        # chrome. DWM keeps drawing border/shadow/snap around
                        # it because the underlying caption/thickframe styles
                        # are intact (a bare FramelessWindowHint popup gets
                        # none of that even with extended glass).
                        #
                        # CAUTION: never call winId() (or anything that can
                        # force native window creation) from in here — it
                        # re-enters this callback and overflows the stack.
                        # Use the cached handle from _apply_dwm_frame; when
                        # it is not known yet, strip without insetting (the
                        # window cannot be maximized before first show).
                        #
                        # BOTH wParam forms are handled here and every path
                        # returns True, 0: wParam FALSE (lParam = plain RECT)
                        # used to fall through to super(), whose default
                        # processing subtracts a full native caption — the
                        # "two bars" regression (a system title bar drawn
                        # above TopNav). A stripped frame beats a duplicate
                        # bar in every fallback case.
                        try:
                            hwnd = int(getattr(self, "_hwnd", 0) or 0)
                            target = _maximized_client_rect(hwnd) if hwnd else None
                            if target is not None:
                                # Maximized caption windows overscan the
                                # screen edges; inset the client rect to the
                                # monitor work area so content never slides
                                # under the taskbar or off-screen.
                                if msg.wParam:
                                    rct = ctypes.cast(
                                        int(msg.lParam),
                                        ctypes.POINTER(_NccalcsizeParams),
                                    ).contents.rgrc[0]
                                else:
                                    rct = ctypes.cast(
                                        int(msg.lParam), ctypes.POINTER(_RECT)
                                    ).contents
                                (rct.left, rct.top, rct.right, rct.bottom) = target
                        except Exception:
                            pass
                        return True, 0
                    WM_NCHITTEST = 0x84
                    if msg.message == WM_NCHITTEST:
                        HTCLIENT, HTCAPTION = 1, 2
                        HTLEFT, HTRIGHT, HTTOP = 10, 11, 12
                        HTTOPLEFT, HTTOPRIGHT = 13, 14
                        HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = 15, 16, 17
                        raw = msg.lParam & 0xFFFFFFFF
                        x = raw & 0xFFFF
                        y = (raw >> 16) & 0xFFFF
                        if x >= 0x8000:
                            x -= 0x10000
                        if y >= 0x8000:
                            y -= 0x10000
                        global_pt = QPoint(x, y)
                        if not self.rect().contains(self.mapFromGlobal(global_pt)):
                            return super().nativeEvent(event_type, message)
                        # Buttons under the point stay HTCLIENT: that is
                        # what keeps them out of the HTCAPTION drag path
                        # below, and it gives standard client behavior.
                        # The three window buttons used to report
                        # HTMINBUTTON/HTMAXBUTTON/HTCLOSE for "native
                        # caption" semantics, but non-client hits route
                        # the cursor as NC — Qt then never delivers client
                        # enter/move, so :hover never fired (no red close,
                        # no glyph tint, no tooltips) and NC presses
                        # stalled inside system processing (a posted
                        # WM_NCLBUTTONDOWN blocked for 30s+). Real caption
                        # affordances (drag/snap) come from HTCAPTION on
                        # empty TopNav space, which is unchanged.
                        try:
                            for btn in self._topnav.findChildren(QPushButton):
                                try:
                                    if not (
                                        btn.isVisible()
                                        and btn.rect().contains(btn.mapFromGlobal(global_pt))
                                    ):
                                        continue
                                    return True, HTCLIENT
                                except Exception:
                                    continue
                        except Exception:
                            pass
                        if self.isMaximized():
                            # Borders don't resize when maximized; TopNav
                            # still drags (restore-on-drag handled by Windows).
                            try:
                                topnav_rect = self._topnav.rect()
                                topnav_tl = self._topnav.mapToGlobal(topnav_rect.topLeft())
                                from PySide6.QtCore import QRect as _QRect

                                if _QRect(topnav_tl, topnav_rect.size()).contains(global_pt):
                                    return True, HTCAPTION
                            except Exception:
                                pass
                            return True, HTCLIENT
                        bw = int(getattr(self, "_border_width", 8) or 8)
                        local = self.mapFromGlobal(global_pt)
                        r = self.rect()
                        left = local.x() < bw
                        right = local.x() >= r.width() - bw
                        top = local.y() < bw
                        bottom = local.y() >= r.height() - bw
                        if top and left:
                            return True, HTTOPLEFT
                        if top and right:
                            return True, HTTOPRIGHT
                        if bottom and left:
                            return True, HTBOTTOMLEFT
                        if bottom and right:
                            return True, HTBOTTOMRIGHT
                        if left:
                            return True, HTLEFT
                        if right:
                            return True, HTRIGHT
                        if top:
                            return True, HTTOP
                        if bottom:
                            return True, HTBOTTOM
                        try:
                            topnav_rect = self._topnav.rect()
                            topnav_tl = self._topnav.mapToGlobal(topnav_rect.topLeft())
                            from PySide6.QtCore import QRect as _QRect

                            if _QRect(topnav_tl, topnav_rect.size()).contains(global_pt):
                                return True, HTCAPTION
                        except Exception:
                            pass
                        return True, HTCLIENT
        except Exception:
            pass
        try:
            return super().nativeEvent(event_type, message)
        except Exception:
            return False, 0

    def _show_review_config(self) -> None:
        """Show the full-page Review configuration (replaces the old dialog)."""
        if not self._can_leave_settings():
            self._refresh_nav_state()
            return
        try:
            if getattr(self, "_review_config", None) is None:
                from ui.review_config import ReviewConfigView

                self._review_config = ReviewConfigView(self._config)
                self._review_config.saved.connect(self._on_review_config_saved)
                self._stack.addWidget(self._review_config)
            self._review_config.refresh_for_dataverse()
            self._stack.setCurrentWidget(self._review_config)
            self._pane_return = None
            self._style_nav_for_detail(True)
            self._rebuild_chips()
        except Exception as exc:
            show_warning(
                self,
                t("main.warnings.review_title"),
                t("main.warnings.review_open", exc=exc),
            )

    def _on_review_config_saved(self) -> None:
        if self._detail is not None:
            try:
                if getattr(self._detail, "_metadata", None) is not None:
                    self._detail.refresh_rules()
            except Exception:
                pass

    def _edit_requirements(self) -> None:
        # Back-compat entry point (old nav slot): route to the full page.
        self._show_review_config()
