"""The dataset page's command-palette entries (dv-lv0m).

Each entry names the handler the header button or the chord already calls,
so the palette cannot drift from the page. Kept in its own section module
so ``page.py`` stays the layout facade.
"""

from ui.commands import Command
from ui.dataset.state import DetailState
from ui.i18n import t


class CommandsSection(DetailState):
    """The commands this dataset page adds to the palette."""

    def commands(self) -> list[Command]:
        """Return the actions this dataset page adds to the command palette."""
        detail = t("command.group.dataset")
        return [
            Command(
                "cmd.detail.run_checks",
                t("detail.header.run_automatic_checks"),
                detail,
                self._on_run_checks,
                "Ctrl+Enter",
                t("detail.header.run_checks_tip"),
            ),
            Command(
                "cmd.detail.download",
                t("detail.header.download_all"),
                detail,
                self._on_download,
                "Ctrl+D",
                t("detail.header.download_dataset_tip"),
            ),
            Command(
                "cmd.detail.open_folder",
                t("detail.files.open_folder"),
                detail,
                self._on_open_folder,
                "Ctrl+Shift+O",
            ),
            Command(
                "cmd.detail.commit",
                t("detail.assessment.commit"),
                detail,
                self._on_commit,
                tip=t("detail.assessment.tip"),
            ),
            Command(
                "cmd.detail.export_record",
                t("detail.header.export_record"),
                detail,
                self._on_export_record,
                tip=t("detail.header.export_record_tip"),
            ),
            Command(
                "cmd.detail.load_metadata",
                t("detail.header.load_metadata"),
                detail,
                self._on_load_metadata,
                tip=t("detail.header.load_metadata_tip"),
            ),
        ]
