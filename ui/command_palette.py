"""Command palette and shortcut map (dv-lv0m, dv-khjy).

Two views over one :class:`ui.commands.CommandRegistry`:

- ``CommandPalette`` - Ctrl+K, a searchable list of the real actions, each
  row showing the chord it already has;
- ``ShortcutOverlay`` - ``?``, the same actions grouped and listed with
  their chords, so the map and the palette can never disagree.

Both are non-modal overlays built on the shared dialog chrome (surface,
border, radius and elevation from the kit, dv-4w4g): no scrim, no focus
trap - Esc closes, and the palette's search keeps focus on open. A live
theme switch and the focus ring behave like every other surface.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt
from PySide6.QtGui import QKeyEvent, QShowEvent
from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.commands import Command, CommandRegistry
from ui.i18n import t
from ui.theme import FIELD_GAP, RADIUS_XL, SHADOW_BLUR, SHADOW_DY, selectable_labels
from ui.widgets import (
    make_caption_label,
    make_dialog_close_mark,
    make_dialog_footer,
    make_dialog_surface,
    make_dialog_title,
    make_list,
    make_search_field,
)

#: One row height, shared by the group headings and the command rows.
_ROW_HEIGHT = 30

#: Clear air around the surface for the elevation shadow (blur + drop), so the
#: drop-shadow paints on the translucent stage instead of clipping at the edge of
#: the frameless window (dv-wjfr).
_SHADOW_MARGIN = SHADOW_BLUR + SHADOW_DY

#: The overlays' design widths, mirroring the modal shell's own surface sizes:
#: the palette wants a little more lead room than the shortcut map.
_PALETTE_WIDTH = 560
_OVERLAY_WIDTH = 460

#: Floors the overlays never drop below on show, so even a sparse map opens as a
#: legible card: 220 keeps the palette's list comfortably tall on a tiny window.
_PALETTE_MIN_HEIGHT = 220
_OVERLAY_MIN_HEIGHT = 150


def _row_widget(command: Command, parent: QWidget | None = None) -> QWidget:
    """One palette row: the action's words, its chord at the right edge."""
    row = QWidget(parent)
    lay = QHBoxLayout(row)
    lay.setContentsMargins(10, 2, 10, 2)
    lay.setSpacing(8)
    label = QLabel(command.label)
    label.setObjectName("BodySM")
    lay.addWidget(label, 1)
    if command.shortcut:
        chord = QLabel(command.shortcut)
        chord.setObjectName("CaptionSM")
        chord.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(chord, 0)
    if command.tip:
        row.setToolTip(command.tip)
    return row


class CommandPalette(QDialog):
    """Searchable list of real actions; Enter runs the selected one."""

    def __init__(
        self,
        registry: CommandRegistry,
        parent: QWidget | None = None,
        on_activate: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._registry = registry
        #: The host's runner for one command id (the app wires the main
        #: window's ``_run_command`` here so the app and the tests share
        #: one activation path); None keeps the command's own handler.
        self._on_activate = on_activate
        #: One entry per list row: the command, or None for a group heading.
        self._rows: list[Command | None] = []
        self.setWindowTitle(t("command.palette.title"))
        self.setModal(False)
        # The same frameless, translucent stage as the modal shell - but
        # non-modal: no scrim, no focus trap. Esc closes, the search keeps
        # focus on open, and WA_DeleteOnClose lets the host's singleton
        # guard build a clean replacement every time (dv-4w4g).
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        # The surface is the whole dialog: one inset fitting its natural
        # width, with ``_SHADOW_MARGIN`` of transparent stage around it for
        # the elevation shadow. Geometry is applied at show time by
        # :func:`_place_overlay` - never via a minimum width, which would
        # overflow a small host window (dv-wjfr).
        stack = QVBoxLayout(self)
        stack.setContentsMargins(_SHADOW_MARGIN, _SHADOW_MARGIN, _SHADOW_MARGIN, _SHADOW_MARGIN)
        stack.setSpacing(0)
        self.surface, surface_layout = make_dialog_surface(self)
        stack.addWidget(self.surface)

        # ---- header: the dialog title on one row. The close mark floats
        #      on the surface's top-right corner exactly like the modal
        #      shell (dv-p61j): its room is the surface itself, so the
        #      title keeps the plain 24px right margin.
        header = QWidget(self.surface)
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(24, 22, 24, 6)
        header_layout.setSpacing(6)
        header_layout.addWidget(make_dialog_title(t("command.palette.title")))
        surface_layout.addWidget(header)
        # The header is a static strip (title only), so its words may be
        # copied; the palette's own list rows stay non-selectable (dv-wvbd).
        selectable_labels(header)

        self._close_mark = make_dialog_close_mark(
            accessible_name=t("dialogs.close"),
            tip=t("dialogs.close_tip"),
            parent=self.surface,
        )
        self._close_mark.clicked.connect(self.reject)

        # ---- body: the search field over the list, both inside the body's
        #      padding. The list is flush (no framed/rounded border), so the
        #      header/body/footer joins read as straight lines (dv-p61j).
        body = QWidget(self.surface)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(24, 14, 24, 20)
        body_layout.setSpacing(8)
        self._search = make_search_field(t("command.palette.placeholder"), parent=body)
        self._search.setMinimumWidth(0)
        body_layout.addWidget(self._search)
        # Selection band rides this list's own local sheet (dv-zw5x):
        # flush_list_style(selection=True) appends the per-theme
        # ``::item:selected`` rules, so the highlight repaints with the
        # theme and needs no objectName on the list.
        self._list: QListWidget = make_list(flush=True, last=False, selection=True, parent=body)
        self._list.setMinimumHeight(220)
        body_layout.addWidget(self._list, 1)
        surface_layout.addWidget(body, 1)

        # The footer rounds its bottom corners with the surface's own XL
        # radius, so the two curves coincide and the card's bottom edge
        # stays rounded under the band (dv-ia96); its top corners stay
        # square, so the hairline join above reads straight (dv-p61j).
        self._footer, footer_layout = make_dialog_footer(self.surface, radius=RADIUS_XL)
        self._hint = make_caption_label(t("command.palette.hint"), wrap=False)
        selectable_labels(self._footer)
        footer_layout.addWidget(self._hint)
        footer_layout.addStretch(1)
        surface_layout.addWidget(self._footer)

        self._search.installEventFilter(self)
        self._search.textChanged.connect(self._refilter)
        self._list.activated.connect(self._activate_current)
        self._refilter("")
        self._search.setFocus(Qt.FocusReason.OtherFocusReason)

    # -- filtering ---------------------------------------------------------

    def _refilter(self, text: str) -> None:
        """Rebuild the rows for ``text`` and select the first match."""
        commands = self._registry.filtered(text)
        self._list.clear()
        self._rows = []
        last_group: str | None = None
        for command in commands:
            group = str(command.group or "")
            if group and group != last_group:
                last_group = group
                heading = QListWidgetItem("")
                heading.setFlags(Qt.ItemFlag.NoItemFlags)
                heading.setSizeHint(QSize(0, _ROW_HEIGHT))
                self._list.addItem(heading)
                # The heading wears StateMD's theme-role ink (12px semibold
                # tracked), not a baked brush, so it repaints on a live
                # theme switch exactly like the rows (dv-6mzn).
                title = QLabel(group)
                title.setObjectName("StateMD")
                title.setContentsMargins(10, 2, 10, 2)
                self._list.setItemWidget(heading, title)
                self._rows.append(None)
            item = QListWidgetItem("")
            item.setSizeHint(QSize(0, _ROW_HEIGHT))
            self._list.addItem(item)
            self._list.setItemWidget(item, _row_widget(command, self._list))
            self._rows.append(command)
        first = self._first_selectable()
        if first is not None:
            self._list.setCurrentRow(first)
        self._hint.setText(
            t("command.palette.empty") if not commands else t("command.palette.hint")
        )

    def _first_selectable(self) -> int | None:
        for row, command in enumerate(self._rows):
            if command is not None:
                return row
        return None

    def _current_command(self) -> Command | None:
        row = self._list.currentRow()
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    # -- activation --------------------------------------------------------

    def _activate_current(self, _item: QListWidgetItem | None = None) -> None:
        """Run the selected command through the host's single activation path.

        The app supplies ``MainWindow._run_command`` as ``on_activate``, so
        a palette entry runs the same registry lookup the button or the
        chord uses — the suite covers the code the app actually runs. A
        standalone palette (tests) falls back to the command's own handler.

        A command whose handler raises is a real failure, not a no-op: it is
        logged and shown, and the palette stays open so the curator can retry
        or press Esc (dv-8eh9).
        """
        command = self._current_command()
        if command is None:
            return
        try:
            if self._on_activate is not None:
                self._on_activate(command.id)
            else:
                command.handler()
        except Exception as exc:
            self._surface_failure(command, exc)
            return
        self.accept()

    def _surface_failure(self, command: Command, exc: Exception) -> None:
        """Log a handler failure and show it, leaving the palette open.

        The request log (``curation/applog``) is Qt-free, so the failure is
        on the Log page even after the dialog is dismissed; the dialog's
        title is the command's own label — what the curator just asked for.
        """
        from curation.applog import log
        from ui.dialogs import show_critical

        log(f"palette command failed: {command.label} ({command.id}): {exc}")
        show_critical(self, command.label, t("command.palette.command_failed", exc=str(exc)))

    def _move(self, step: int) -> None:
        """Move the selection to the next/previous command row."""
        rows = [row for row, command in enumerate(self._rows) if command is not None]
        if not rows:
            return
        current = self._list.currentRow()
        if current in rows:
            position = rows.index(current) + step
        else:
            position = 0 if step > 0 else len(rows) - 1
        position = max(0, min(len(rows) - 1, position))
        self._list.setCurrentRow(rows[position])

    # -- events ------------------------------------------------------------

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        """Up/Down walk the list, Enter runs the selection.

        Only the key lookup is guarded — a foreign or synthetic event can
        carry no key, and that noise must not take the palette down. Handler
        failures are the activation path's job: they surface and leave the
        palette open, so nothing here swallows them (dv-8eh9).
        """
        if (
            obj is self._search
            and event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
        ):
            try:
                key = event.key()
            except Exception:
                return False
            if key == Qt.Key.Key_Up:
                self._move(-1)
                return True
            if key == Qt.Key.Key_Down:
                self._move(1)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._activate_current()
                return True
        try:
            return super().eventFilter(obj, event)
        except Exception:
            return False

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Escape closes the palette from anywhere inside it."""
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        _place_overlay(self, _PALETTE_WIDTH, _PALETTE_MIN_HEIGHT)
        # The search owns the open keyboard path (dv-wjfr).
        self._search.setFocus(Qt.FocusReason.OtherFocusReason)


class ShortcutOverlay(QDialog):
    """The shortcut map: the same commands, grouped, with their chords."""

    def __init__(self, registry: CommandRegistry, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("command.shortcuts.title"))
        self.setModal(False)
        # Same frameless, translucent, self-deleting stage as the palette,
        # so the host's singleton guard can rebuild it cleanly (dv-4w4g).
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        # Same one-surface stage as the palette (dv-wjfr).
        stack = QVBoxLayout(self)
        stack.setContentsMargins(_SHADOW_MARGIN, _SHADOW_MARGIN, _SHADOW_MARGIN, _SHADOW_MARGIN)
        stack.setSpacing(0)
        self.surface, surface_layout = make_dialog_surface(self)
        stack.addWidget(self.surface)

        # ---- header: the same dialog title row as the palette; the close
        #      mark floats on the surface's top-right corner (dv-p61j).
        header = QWidget(self.surface)
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(24, 22, 24, 6)
        header_layout.setSpacing(6)
        header_layout.addWidget(make_dialog_title(t("command.shortcuts.title")))
        surface_layout.addWidget(header)

        self._close_mark = make_dialog_close_mark(
            accessible_name=t("dialogs.close"),
            tip=t("dialogs.close_tip"),
            parent=self.surface,
        )
        self._close_mark.clicked.connect(self.reject)

        # ---- body: the shortcut grid on the body's padding, so the
        #      grouped rows read straight between the header and footer.
        body = QWidget(self.surface)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(24, 14, 24, 20)
        body_layout.addWidget(build_shortcut_grid(registry, body))
        surface_layout.addWidget(body, 1)
        # The map's grid is built once and never rebuilt, so its labels are
        # safe to make selectable (the palette's live-rebuilt list is not).
        selectable_labels(body)

        # Same bottom-corner contract as the palette: the footer shares
        # the surface's own XL radius so the map's rounded bottom edge is
        # not flattened by a square band (dv-ia96); the top corners stay
        # square, so the hairline join above reads straight (dv-p61j).
        self._footer, footer_layout = make_dialog_footer(self.surface, radius=RADIUS_XL)
        footer_layout.addWidget(make_caption_label(t("command.shortcuts.hint"), wrap=False))
        selectable_labels(self._footer)
        footer_layout.addStretch(1)
        surface_layout.addWidget(self._footer)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        _place_overlay(self, _OVERLAY_WIDTH, _OVERLAY_MIN_HEIGHT)


def _place_overlay(
    dialog: CommandPalette | ShortcutOverlay,
    fixed_width: int,
    min_height: int,
) -> None:
    """Size an overlay to its surface and centre it on its parent window.

    The re-skin wrapped both overlays in the shared DialogSurface but never
    added it to the dialog's stack, so they opened zero-height: the chord
    fired, the main window lost focus, and nothing drew (dv-wjfr). Geometry
    is now applied at show time, mirroring the modal shell's
    ``AppDialog._restyle_geometry``: the frameless translucent window spans
    the surface plus ``_SHADOW_MARGIN`` of clear air for the elevation
    shadow, centred on the top-level window that raised it, never wider or
    taller than it. A parentless dialog (headless / probe) falls back to the
    trigger's screen's available geometry, then to a nominal 640x480.
    """
    from PySide6.QtWidgets import QApplication

    rect: QRect | None = None
    parent = dialog.parentWidget()
    if parent is not None:
        window = parent.window()
        if window is not None and window is not dialog:
            rect = window.geometry()
    if rect is None or rect.width() < 40 or rect.height() < 40:
        screen = dialog.screen() or QApplication.primaryScreen()
        rect = screen.availableGeometry() if screen is not None else QRect(0, 0, 640, 480)
    if rect.width() < 40 or rect.height() < 40:
        rect = QRect(0, 0, 640, 480)

    # Sizing the window from the surface's *sizeHint* (not its minimum)
    # shows the whole overlay — the shortcut grid's row heights and the
    # palette's list never clip. Anything at or above the layout minimum
    # sticks exactly, so the centring below cannot be pushed off by the
    # widget resizing itself afterwards; the minimum is still a floor.
    content = dialog.surface.sizeHint()
    surface_w = int(
        max(200, min(max(fixed_width, content.width()), rect.width() - 2 * _SHADOW_MARGIN))
    )
    surface_h = int(
        max(
            min_height,
            min(
                max(content.height(), dialog.surface.minimumSizeHint().height()),
                rect.height() - 2 * _SHADOW_MARGIN,
            ),
        )
    )

    width = surface_w + 2 * _SHADOW_MARGIN
    height = surface_h + 2 * _SHADOW_MARGIN
    dialog.setGeometry(
        rect.x() + (rect.width() - width) // 2,
        rect.y() + (rect.height() - height) // 2,
        width,
        height,
    )
    # The close mark floats parented to the surface, so it tracks the
    # surface's geometry: 14px inset from the surface's top-right corner,
    # exactly where the modal shell pins its own mark (dv-p61j).
    mark = dialog._close_mark
    if mark is not None:
        mark.move(surface_w - 28 - 14, 14)
        mark.raise_()
    dialog.surface.raise_()
    dialog.raise_()
    dialog.activateWindow()


def build_shortcut_grid(registry: CommandRegistry, parent: QWidget | None = None) -> QWidget:
    """Build the grouped shortcut map, one widget shared by both views.

    The ``?`` overlay and the Help page both embed this grid, and the
    palette and the map already share the one registry, so the two can
    never drift: same groups, same chords, same FIELD_GAP rhythm. Group
    headings and command labels share column 0 (left-aligned), and the
    chords sit right-aligned in column 1, so the user's eye runs down one
    straight left edge and one straight right edge. Groups whose commands
    carry no chord are skipped. Passed a live registry (the main window
    builds one fresh per open), the map reflects the commands that exist
    right now.
    """
    grid_box = QWidget(parent)
    grid = QGridLayout(grid_box)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(16)
    grid.setVerticalSpacing(FIELD_GAP)
    grid.setColumnStretch(0, 1)
    row = 0
    for group, commands in registry.by_group():
        chords = [c for c in commands if c.shortcut]
        if not chords:
            continue
        title = QLabel(group)
        title.setObjectName("StateMD")
        grid.addWidget(title, row, 0, 1, 2)
        row += 1
        for command in chords:
            label = QLabel(command.label)
            label.setObjectName("BodySM")
            grid.addWidget(label, row, 0)
            chord = QLabel(command.shortcut)
            chord.setObjectName("CaptionSM")
            chord.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(chord, row, 1)
            row += 1
    return grid_box


def build_command_palette(
    registry: CommandRegistry,
    parent: QWidget | None = None,
    on_activate: Callable[[str], None] | None = None,
) -> CommandPalette:
    """Build a palette for ``registry`` (the caller keeps it alive).

    ``on_activate`` names the single runner for a chosen command id; the
    main window passes ``MainWindow._run_command`` so app and tests share
    one activation path.
    """
    return CommandPalette(registry, parent, on_activate)


def build_shortcut_overlay(
    registry: CommandRegistry, parent: QWidget | None = None
) -> ShortcutOverlay:
    """Build the shortcut map for ``registry`` (the caller keeps it alive)."""
    return ShortcutOverlay(registry, parent)
