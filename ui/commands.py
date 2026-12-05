"""The command registry behind the palette and the shortcut map.

One list of real actions, built from the handlers the menus, buttons and
shortcuts already call. The palette (``ui/command_palette.py``) and the
``?`` shortcut overlay both render this registry, so a new action appears
in both at once and neither can drift from the other (dv-lv0m, dv-khjy).

Qt-free on purpose: the registry is data plus callables, so the view layer
can be tested without a running QApplication.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Command:
    """One action the curator can run from the palette.

    ``label`` is already-translated interface text (the same words the
    button or menu entry shows); ``group`` is a translated group heading.
    ``shortcut`` is the display form of the chord (``""`` when the action
    has none - it is still reachable through the palette).
    """

    id: str
    label: str
    group: str
    handler: Callable[[], None]
    shortcut: str = ""
    #: Optional second line (what the action does, when the label cannot).
    tip: str = ""

    def searchable(self) -> str:
        """Return the text a query is matched against (never raises)."""
        parts = (self.label, self.group, self.shortcut, self.id, self.tip)
        return " ".join(str(part or "") for part in parts).lower()


@dataclass
class CommandRegistry:
    """An ordered, de-duplicated list of commands."""

    commands: list[Command] = field(default_factory=list)

    def __init__(self, commands: Iterable[Command] = ()) -> None:
        self.commands = list(commands)

    # -- building ----------------------------------------------------------

    def add(self, command: Command) -> None:
        """Append one command, replacing an earlier one with the same id."""
        self.commands = [c for c in self.commands if c.id != command.id]
        self.commands.append(command)

    def extend(self, commands: Iterable[Command]) -> None:
        for command in commands:
            self.add(command)

    # -- reading -----------------------------------------------------------

    def __len__(self) -> int:
        return len(self.commands)

    def find(self, command_id: str) -> Command | None:
        """Return the command with this id, or None."""
        for command in self.commands:
            if command.id == command_id:
                return command
        return None

    def filtered(self, text: str) -> list[Command]:
        """Commands matching every whitespace-separated term of ``text``.

        An empty query returns the whole registry in declaration order, so
        the palette opens on the full map.
        """
        terms = [term for term in str(text or "").lower().split() if term]
        if not terms:
            return list(self.commands)
        out: list[Command] = []
        for command in self.commands:
            haystack = command.searchable()
            if all(term in haystack for term in terms):
                out.append(command)
        return out

    def duplicate_shortcuts(self) -> dict[str, list[str]]:
        """{shortcut: [command ids]} for every chord claimed more than once."""
        seen: dict[str, list[str]] = {}
        for command in self.commands:
            key = str(command.shortcut or "").strip()
            if not key:
                continue
            seen.setdefault(key, []).append(command.id)
        return {key: ids for key, ids in seen.items() if len(ids) > 1}

    def by_group(
        self, commands: Sequence[Command] | None = None
    ) -> list[tuple[str, list[Command]]]:
        """Group commands in declaration order: [(group, commands), ...]."""
        groups: list[tuple[str, list[Command]]] = []
        index: dict[str, int] = {}
        for command in commands if commands is not None else self.commands:
            name = str(command.group or "")
            if name not in index:
                index[name] = len(groups)
                groups.append((name, []))
            groups[index[name]][1].append(command)
        return groups
