"""Launch the Dataverse Docent entry point.

Default is the desktop GUI; --headless runs the engine on a staged
dataset directory and writes a JSON report (see docs/internal/reference/project-layout.md).
"""

import argparse
import os
import sys
from pathlib import Path
from typing import Any, cast

from curation.startup_probe import mark
from ui.i18n import t

mark("main.py imported")


# Ensure PyInstaller bundles the GUI even though it is imported lazily
# inside main() (so --headless can run without a display).
# These imports are TYPE_CHECKING-only at runtime to keep --headless fast
# (~300ms + ~100MB saved by not loading Qt). PyInstaller still discovers
# them via the hidden-imports in tools/build/build_app.py.
from typing import TYPE_CHECKING as _TYPE_CHECKING  # noqa: E402

if _TYPE_CHECKING:  # pragma: no cover
    import PySide6
    import PySide6.QtCore
    import PySide6.QtGui
    import PySide6.QtWidgets  # noqa: F401

    import curation.response_draft
    import curation.review_rules  # noqa: F401
    import ui.dashboard
    import ui.dataset
    import ui.main_window
    import ui.review_config
    import ui.settings_dialog
    import ui.workers  # noqa: F401


def _popup_trace_paths() -> tuple[str, str]:
    """Return (log path, announcement path) for the popup trace.

    A frozen windowed build has no console and an arbitrary working
    directory, so a relative path can land somewhere the user never sees.
    Anchor the default beside the executable (or the repo root in dev) and
    honour an absolute override. ``DOCENT_DEBUG_POPUPS`` may be ``1`` or a
    path; a fixed announcement file proves the trace installed even when the
    variable never reached the process.
    """
    import os

    base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.getcwd()
    requested = os.environ.get("DOCENT_DEBUG_POPUPS", "popup.log")
    if os.path.isabs(requested):
        path = requested
    elif requested not in ("", "1", "true", "yes"):
        path = os.path.join(base, requested)
    else:
        path = os.path.join(base, "popup.log")
    return path, os.path.join(base, "popup-trace-installed.txt")


def _install_popup_trace(app: Any) -> None:
    """Capture the popup flicker, for the dv-9kbg hunt.

    Off by default; run with ``--trace-popups`` (or set
    ``DOCENT_DEBUG_POPUPS=1``) and open a dataset. No ``Show``, tooltip or
    combo events fire during the flicker, so it is a paint-time artefact:
    this grabs the top-level windows in a short burst after launch, so the
    flicker frame is a file we can look at, and also hooks the two paths
    that show a window without a ``Show`` event of their own.
    """
    from PySide6.QtWidgets import QComboBox, QToolTip

    path, announce = _popup_trace_paths()
    _tip = QToolTip.showText
    _popup = QComboBox.showPopup

    def _write(kind: str, obj: object, extra: str = "") -> None:
        """Append one trace line; a debug path, so it opens per event."""
        try:
            name = obj.objectName() if hasattr(obj, "objectName") else ""
            geo = obj.geometry() if hasattr(obj, "geometry") else None
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(f"{kind}\t{type(obj).__name__}\t{name}\t{geo}\t{extra}\n")
        except Exception:
            pass

    # Announce first: if a hook below fails, the reader still knows the trace
    # was requested and where it writes.
    try:
        with open(announce, "w", encoding="utf-8") as handle:
            handle.write(path + "\n")
    except Exception:
        pass

    _start_burst_grabs(app, path, _write)

    def _show_tip(*a: Any, **k: Any) -> None:
        _write("tooltip", a[2] if len(a) > 2 else a[0])
        _tip(*a, **k)

    def _show_popup(self: QComboBox) -> None:
        _write("popup", self)
        _popup(self)

    try:
        QToolTip.showText = _show_tip  # type: ignore[method-assign]
        QComboBox.showPopup = _show_popup  # type: ignore[method-assign]
    except Exception:
        pass

    # One line at install so a reader can tell the trace is live and where
    # it is writing, even if nothing flickers.
    _write("trace-on", app, path)


def _start_burst_grabs(app: Any, path: str, write: Any) -> None:
    """Log every top-level widget the instant it is shown.

    A timer keeps missing the one-frame popup, and grabbing a widget can
    crash a frozen windowed build (no console to show it). So the trace is
    synchronous inside the Show event and log-only: the class name and
    geometry are what identify the flickering widget.
    """
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QWidget

    seen: set[int] = set()

    class _Windows(QObject):
        """Log each top-level window the first time it is shown."""

        def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt override
            if event.type() not in (
                QEvent.Type.Show,
                QEvent.Type.WindowActivate,
                QEvent.Type.ToolTip,
            ) or not isinstance(obj, QWidget):
                return False
            win = obj.window()
            key = id(win)
            if key in seen:
                return False
            seen.add(key)
            write("window", win, f"event={event.type()}")
            return False

    _filter = _Windows()
    app.installEventFilter(_filter)
    # Qt does not keep the filter alive on the Python side: without a
    # reference the QObject is garbage-collected at once and never fires.
    app._popup_trace_filter = _filter


def _kick_update_check() -> None:
    """Start the once-a-day feed check, silently and off the GUI thread.

    Runs only after the window has been revealed (same rule as the
    dashboard's background load) and only in the GUI, never headless or
    in the gallery. Every failure is a silent no-op (the Log carries one
    line when the check fails); an update is surfaced in the About pane,
    never a modal.
    """
    import os

    # The env var wins over everything: managed installs can force the
    # daily check off regardless of the in-app toggle.
    if os.environ.get("DOCENT_NO_UPDATE_CHECK"):
        return
    try:
        from ui import updater

        if not updater.auto_check_enabled():
            return
        if not updater.is_check_due():
            return
        worker = updater.UpdateCheckWorker(force=False)
        worker.finished.connect(lambda _outcome: updater.notify_state_changed())
        worker.start()
    except Exception:
        pass


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser; the docs generator renders this same definition."""
    parser = argparse.ArgumentParser(description=t("app.cli.description"))
    parser.add_argument(
        "--headless",
        action="store_true",
        help=t("app.cli.headless_help"),
    )
    parser.add_argument(
        "--gallery",
        action="store_true",
        help=t("app.cli.gallery_help"),
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help=t("app.cli.doctor_help"),
    )
    parser.add_argument("dataset_dir", nargs="?", help=t("app.cli.dataset_dir_help"))
    parser.add_argument("--out", default="curation_report.json", help=t("app.cli.out_help"))
    parser.add_argument(
        "--format",
        default="json",
        choices=("json", "md", "both"),
        help=t("app.cli.format_help"),
    )
    parser.add_argument("--persistent-id", default="", help=t("app.cli.persistent_id_help"))
    parser.add_argument(
        "--export-record",
        action="store_true",
        help=t("app.cli.export_record_help"),
    )
    parser.add_argument(
        "--config",
        default="config.json",
        help=t("app.cli.config_help"),
    )
    parser.add_argument(
        "--dataverse",
        default=None,
        help=t("app.cli.dataverse_help"),
    )
    parser.add_argument(
        "--trace-popups",
        action="store_true",
        help=t("app.cli.trace_popups_help"),
    )
    return parser


# ---- crash guard ---------------------------------------------------------

_CRASH_WINDOW: Any | None = None
_SHUTTING_DOWN: bool = False


def register_crash_window(window: Any) -> None:
    """Record the live main window for the crash dialog's anchor.

    The global excepthook is installed before the window exists (the window
    is built after the hook, so a crash during construction still has no
    window to anchor to), so the hook reads this module-level holder at
    crash time instead of closing over a not-yet-built window.
    """
    global _CRASH_WINDOW
    _CRASH_WINDOW = window or None


def _mark_shutdown() -> None:
    """Remember that the app is quitting (``aboutToQuit``).

    A crash raised during shutdown must not open a modal dialog that blocks
    the process which is trying to exit.
    """
    global _SHUTTING_DOWN
    _SHUTTING_DOWN = True


def _live_crash_parent() -> Any | None:
    """Return the window a crash dialog should anchor to, or None on teardown.

    ``None`` means "print to stderr rather than show a dialog": the app is
    already quitting, the ``QApplication`` is gone, or the window's native
    object was destroyed. Any Qt surprise while resolving the parent also
    folds into ``None`` — showing a dialog is never worth another crash.
    """
    try:
        from PySide6.QtWidgets import QApplication, QWidget
    except Exception:
        return None
    try:
        if _SHUTTING_DOWN:
            return None
        app = cast(QApplication, QApplication.instance())
        if app is None:
            return None
        window = _CRASH_WINDOW
        if window is None or not isinstance(window, QWidget):
            try:
                window = app.activeWindow()
            except RuntimeError:
                return None
        if window is None or not isinstance(window, QWidget):
            return None
        # The Python wrapper can outlive its native object; touching it is
        # what raises when the C++ side is already gone.
        _ = window.windowTitle()
        return window
    except Exception:
        return None


def _excepthook(exc_type: Any, exc: BaseException, tb: Any) -> None:
    """Global crash guard: a copyable dialog, or a stderr line on teardown.

    The dialog is anchored to the live main window so it is centred on it;
    once the app is shutting down there is no safe parent, so the traceback
    goes to stderr instead of a modal dialog that would hang the exit.
    """
    import traceback

    msg = "".join(traceback.format_exception(exc_type, exc, tb))
    try:
        parent = _live_crash_parent()
        if parent is None:
            print(msg, file=sys.stderr)
            return
        from ui.dialogs import show_critical

        show_critical(parent, t("app.unexpected_error"), msg)
    except Exception:
        print(msg, file=sys.stderr)


def main(argv: list[str] | None = None) -> int:  # noqa: C901 - grandfathered; complexity burns down as dv-hcg decomposition lands
    parser = build_parser()
    args = parser.parse_args(argv)
    mark("args parsed")

    if args.doctor:
        # Qt-free on purpose: a broken install can be diagnosed without a
        # display or a working GUI stack.
        from curation.doctor import format_report, run_doctor

        doctor_report = run_doctor(Path(args.config), args.dataverse)
        print(format_report(doctor_report))
        return doctor_report.exit_code

    if args.headless:
        if not args.dataset_dir:
            parser.error(t("app.cli.headless_requires_dir"))
        if args.dataverse or args.config != "config.json":
            # Both flags are GUI-only (config/token/network); accepting them
            # here would silently ignore what the user asked for.
            parser.error(t("app.cli.headless_gui_only"))
        dataset_path = Path(args.dataset_dir)
        if not dataset_path.exists():
            parser.error(t("app.cli.dir_not_found", path=args.dataset_dir))
        if not dataset_path.is_dir():
            parser.error(t("app.cli.dir_not_a_directory", path=args.dataset_dir))
        out_path = Path(args.out)
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            parser.error(t("app.cli.cannot_create_output", exc=exc))
        from engine.runner import run_report_to_file

        try:
            report = run_report_to_file(
                dataset_path,
                out_path,
                persistent_id=args.persistent_id,
                fmt=args.format,
            )
        except Exception as exc:
            print(t("app.cli.run_failed", exc=exc), file=sys.stderr)
            return 2
        # Count through the shared taxonomy (engine.status): Skipped rows
        # (details.skipped, e.g. sensitivity not-scanned) are never
        # findings, matching the verdict line below and the GUI counts.
        from engine.status import finding_counts

        all_results = list(report.dataset_checks) + [c for f in report.files for c in f.checks]
        errors, warnings = finding_counts(all_results)
        written = str(out_path)
        if args.format == "both":
            sibling = out_path.with_suffix(".md" if out_path.suffix.lower() != ".md" else ".json")
            written = f"{out_path} + {sibling}"
        print(
            t(
                "app.cli.report_written",
                written=written,
                files=len(report.files),
                warnings=warnings,
            )
        )
        # One synthesized verdict line (dv-6nv); tokens, not copy. A failure
        # here is a defect in the app, not a clean run: say so on stderr,
        # without changing the findings-based exit code.
        try:
            from engine.verdict import assess, format_line

            print(t("app.cli.verdict_line", verdict=format_line(assess(report))))
        except Exception as exc:
            print(t("app.cli.verdict_unavailable", exc=exc), file=sys.stderr)
        # Optional curation-record bundle (dv-vwt).
        if getattr(args, "export_record", False):
            try:
                from curation.curation_record import export_record

                record_dir = export_record(
                    out_path.parent,
                    report=report,
                    staged_dir=dataset_path,
                )
                print(t("app.cli.record_written", path=str(record_dir)))
            except Exception as exc:
                print(t("app.cli.run_failed", exc=exc), file=sys.stderr)
                return 2
        # CI-usable exit code: 1 when error-level findings exist, 0 otherwise.
        # Warnings alone do not fail the run.
        return 1 if errors else 0

    from PySide6.QtCore import Qt as _Qt
    from PySide6.QtGui import QGuiApplication as _QGuiApplication
    from PySide6.QtWidgets import QApplication

    # Fractional display scaling must NOT be rounded to a whole factor:
    # 125%/150% would render at 100%/200% and then be resampled, which is
    # what makes the 1px card borders and 12px text look pixelated. Qt
    # requires this before the QApplication exists; tests and embedders may
    # already have one, in which case the app keeps its current policy.
    if _QGuiApplication.instance() is None:
        _QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            _Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )

    from curation.config import Config, normalise_base_url
    from ui.main_window import MainWindow

    mark("PySide6 + ui.main_window imported")

    try:
        cfg = Config.load(Path(args.config))
    except ValueError as exc:
        # Corrupt config: fall back to defaults but tell the user loudly
        # instead of silently discarding their workspace/token.
        print(t("app.cli.config_warning", exc=exc), file=sys.stderr)
        from curation.config import Config as _Config

        cfg = _Config()
    if args.dataverse:
        try:
            cfg.dataverse.base_url = normalise_base_url(args.dataverse, "--dataverse")
        except ValueError as exc:
            parser.error(str(exc))
    mark("config loaded")

    app = QApplication(sys.argv)
    if args.trace_popups or os.environ.get("DOCENT_DEBUG_POPUPS"):
        _install_popup_trace(app)
    mark("QApplication created")
    try:
        from PySide6.QtGui import QIcon

        from ui.theme import mark_icon_path

        # Taskbar/dock icon: the 16x16 mark (the About page keeps docent.png).
        _icon_path = mark_icon_path()
        if _icon_path:
            app.setWindowIcon(QIcon(_icon_path))
    except Exception:
        pass
    try:
        from ui.theme import apply_theme, resolve_theme_mode, set_active_theme

        # "auto" asks the OS (Windows registry, macOS defaults, GNOME
        # gsettings); "light"/"dark" pass straight through.
        theme = resolve_theme_mode(cfg.app.theme_mode)

        set_active_theme(theme)
        apply_theme(app, theme)
    except Exception:
        pass
    mark("theme applied")

    if args.gallery:
        # The component gallery needs no server, token or workspace: it
        # shows the kit, not the data.
        from ui.gallery import build_gallery

        gallery = build_gallery(config=cfg)
        gallery.show()
        mark("gallery shown")
        return app.exec()

    # Global crash guard — show a copyable dialog instead of silently exiting
    app.aboutToQuit.connect(_mark_shutdown)
    sys.excepthook = _excepthook

    window = MainWindow(cfg)
    register_crash_window(window)
    mark("MainWindow constructed")
    window.show()
    mark("window shown")
    # The window is created cloaked: paint the shell, then reveal it in one
    # step so no empty client or native caption can flash. Cached rows, local
    # state and the first crawl follow (background load), after this point.
    app.processEvents()
    window.reveal()
    mark("first paint")
    window.start_background_load()
    _kick_update_check()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
