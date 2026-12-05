"""Reopening the dataset where the curator left it (dv-y9ev).

The app persists (instance, pid, page, section) and hands it back on the
next launch; this section turns that record into a page and a scroll
position. ``cached_dataset_title`` is the local-only "does this dataset
still resolve?" check the app shell uses before it restores.
"""

from pathlib import Path

from curation.config import Config
from ui.dataset.state import DetailState


def cached_dataset_title(config: Config, persistent_id: str) -> str | None:
    """Return the title of a dataset whose metadata this workspace holds.

    Reads the disk cache through ``DownloadManager``'s path rules (the one
    owner of the workspace layout) and the pure title parser: no client, no
    network. Returns None when nothing is cached for the pid, which is how
    the launch restore tells "still here" from "no longer resolves".
    """
    try:
        from curation.download_manager import DownloadManager

        manager = DownloadManager(None, Path(config.app.workspace))
        metadata, _inventory, _curation = manager.load_metadata(persistent_id)
        if not isinstance(metadata, dict):
            return None
        from curation.client import extract_title

        return str(extract_title(metadata) or "").strip() or persistent_id
    except Exception:
        return None


class RestoreSection(DetailState):
    """The page/section restore the launch performs.

    ``_show_review_page`` / ``_show_response_page`` (response_section.py)
    and ``_goto_section`` (the facade) are the navigation this reuses.
    """

    def restore_location(self, page: str, section: str = "") -> bool:
        """Reopen the page (review/response) and section the curator left.

        Returns True when a page was restored. An unknown section is
        ignored rather than guessed at: the page is the durable part of the
        record, the section is a convenience.
        """
        try:
            if str(page or "review") == "response":
                self._show_response_page()
                return True
            self._show_review_page()
        except Exception:
            return False
        # A section only means something on the review page: the response
        # page is its own destination (and _goto_section would come back).
        key = str(section or "")
        if key and key != "response":
            try:
                if key == "file_checks":
                    self._goto_section("_file_checks_heading")
                else:  # dataset_checks (and anything unknown)
                    self._goto_section("_dataset_checks_heading")
            except Exception:
                pass
        return True
