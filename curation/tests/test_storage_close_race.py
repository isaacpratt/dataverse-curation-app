"""AppState readers racing close() (dv-tuz3).

Readers previously ran without the write lock and close() racing a
reader raised sqlite3.ProgrammingError; readers now take the lock and
return their empty default after close.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from curation.storage import AppState


def test_readers_after_close_return_defaults(tmp_path: Path) -> None:
    st = AppState(tmp_path / "state.db")
    st.set_finding_disposition("doi:1", "k", "acknowledged")
    st.close()
    assert st.list_finding_dispositions("doi:1") == {}
    assert st.get_finding_disposition("doi:1", "k") is None
    assert st.get_sensitivity_review("doi:1") is None
    assert st.get_response_order("doi:1") == []
    assert st.list_actions("doi:1") == []
    assert st.get_follow_up("doi:1") is None
    assert st.list_follow_ups() == {}
    assert st.last_action("doi:1", "downloaded") is None
    assert st.list_action_datasets("downloaded") == set()


def test_readers_racing_close_do_not_raise(tmp_path: Path) -> None:
    st = AppState(tmp_path / "state.db")
    st.set_finding_disposition("doi:1", "k", "acknowledged")
    errors: list[BaseException] = []

    def _hammer() -> None:
        try:
            for _ in range(3000):
                st.list_finding_dispositions("doi:1")
                st.get_response_order("doi:1")
                st.list_actions("doi:1")
        except BaseException as exc:  # collected and asserted empty below
            errors.append(exc)

    thread = threading.Thread(target=_hammer)
    thread.start()
    time.sleep(0.05)
    st.close()
    thread.join(timeout=30)
    assert errors == []


def test_writer_docstrings_do_not_claim_never_raises() -> None:
    assert "never raises" not in (AppState.set_sensitivity_review.__doc__ or "")
    assert "never raises" not in (AppState.set_response_order.__doc__ or "")
