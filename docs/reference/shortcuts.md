---
page_type: reference
tgdp_template: Reference     # Reference | Glossary
audience: all                # curator | developer | contributor | all
---

# Keyboard shortcuts

Every action in the app has a keyboard path. Three surfaces list them, and all
are built from the same live command registry, so they cannot disagree:

- **Command palette** — press <kbd>Ctrl</kbd>+<kbd>K</kbd>, type a few letters,
  press <kbd>Enter</kbd>. Every row shows the chord that action already has.
- **Shortcut map** — press <kbd>?</kbd> (<kbd>Shift</kbd>+<kbd>/</kbd>) for the
  whole list, grouped by area.
- **Help page** — Settings → **Help** shows the same grouped map under
  **Keyboard shortcuts** (dv-62fo), rebuilt from the live registry every time
  the page opens, so it never drifts from the other two.

## Application

| Shortcut | Action |
|---|---|
| <kbd>Ctrl</kbd>+<kbd>K</kbd> | Open the command palette |
| <kbd>?</kbd> | Open the shortcut map |
| <kbd>Ctrl</kbd>+<kbd>,</kbd> | Open Settings |
| <kbd>Ctrl</kbd>+<kbd>L</kbd> | Open the Log page |
| <kbd>Alt</kbd>+<kbd>Left</kbd> | Back to the dashboard |
| <kbd>Tab</kbd> / <kbd>Shift</kbd>+<kbd>Tab</kbd> | Move focus (a visible ring marks the control) |

## Dataset page

These chords apply while the dataset page has focus.

| Shortcut | Action |
|---|---|
| <kbd>Ctrl</kbd>+<kbd>Enter</kbd> | Run the automatic checks (Commit the decision on the Response page) |
| <kbd>Ctrl</kbd>+<kbd>D</kbd> | Download the dataset |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>O</kbd> | Open the staged folder |

## Review loop

These actions are in the palette under **Review loop** and **Recent datasets**;
they have no fixed chord, so they never collide with the ones above.

| Action | What it does |
|---|---|
| Next unreviewed dataset | Opens the next dataset in the current queue view without a committed decision |
| Previous unreviewed dataset | The same, backwards |
| Recent datasets | One entry per open dataset chip, in open order |

## Settings page

Settings save automatically as you edit — there is no Save button and no
Save shortcut. The status line under the settings card reports the last
save; leaving the pane with an invalid Base URL is blocked until it is
fixed.

## Notes

- Shortcuts are scoped: the dataset chords fire only while focus is inside the
  dataset page, so they never fire from the dashboard or a pane.
- The palette runs the same handler as the button or menu entry it names — it is
  a view over the app's commands, not a second implementation of them.
