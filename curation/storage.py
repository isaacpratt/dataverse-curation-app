"""SQLite-backed local state.

Tables (initial schema):
- datasets(persistent_id PK, title, state, in_review, quote_bytes, status,
  downloaded_at, local_path)
- files(dataset_id, file_id, path, size_bytes, checksum, checksum_type)
- check_results(dataset_id, check_id, level, passed, message, details_json)
- curation_actions(id PK, dataset_id, timestamp, action, actor, notes,
  details_json): append-only log of curator/system actions per dataset
  (downloaded, checks_run, decision, exported, metadata_loaded, ...).
  Displayed on the dataset page as "Curation history" and used for the
  dashboard's Downloaded date column and the Needs-Action metric (only
  curation_actions is read today; datasets/files/check_results are
  reserved for future use).

Two JSON files sit beside the database:
- ``ui_prefs.json`` - small UI preferences (one key per setting);
- ``last_view.json`` - the last open dataset (instance, pid, page, section),
  keyed by instance + token fingerprint so a different account or server
  never reopens a dataset it cannot read (dv-y9ev).

Stored under <workspace>/state.db. The API token never touches the database.
"""

import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _warn_failure(operation: str, exc: BaseException) -> None:
    """Record a best-effort persistence failure without breaking the caller.

    Persistence helpers below keep their "never raises" contract, but a
    failed write must not vanish: the app log says which operation failed
    and the exception's type. Paths are deliberately left out of the line.
    """
    try:
        from curation.applog import get_app_log

        get_app_log().warn(f"{operation} failed ({type(exc).__name__})")
    except Exception:
        pass


_SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets (
    persistent_id TEXT PRIMARY KEY,
    title TEXT,
    state TEXT,
    in_review INTEGER DEFAULT 0,
    status TEXT DEFAULT 'new',
    quote_bytes INTEGER,
    downloaded_at TEXT,
    local_path TEXT
);
CREATE TABLE IF NOT EXISTS files (
    dataset_id TEXT,
    file_id TEXT,
    path TEXT,
    size_bytes INTEGER,
    checksum TEXT,
    checksum_type TEXT,
    PRIMARY KEY (dataset_id, file_id)
);
CREATE TABLE IF NOT EXISTS check_results (
    dataset_id TEXT,
    check_id TEXT,
    level TEXT,
    passed INTEGER,
    message TEXT,
    details_json TEXT,
    PRIMARY KEY (dataset_id, check_id)
);
CREATE TABLE IF NOT EXISTS curation_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    action TEXT NOT NULL,
    actor TEXT DEFAULT 'curator',
    notes TEXT DEFAULT '',
    details_json TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS finding_dispositions (
    dataset_id TEXT NOT NULL,
    finding_key TEXT NOT NULL,
    disposition TEXT NOT NULL DEFAULT '',
    note TEXT DEFAULT '',
    updated_at TEXT,
    PRIMARY KEY (dataset_id, finding_key)
);
CREATE TABLE IF NOT EXISTS sensitivity_reviews (
    dataset_id TEXT PRIMARY KEY,
    answers_json TEXT DEFAULT '{}',
    note TEXT DEFAULT '',
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS follow_ups (
    dataset_id TEXT PRIMARY KEY,
    opened_at TEXT NOT NULL,
    decision_label TEXT DEFAULT '',
    last_update TEXT DEFAULT '',
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS response_order (
    dataset_id TEXT PRIMARY KEY,
    order_json TEXT DEFAULT '[]',
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_curation_actions_dataset
    ON curation_actions(dataset_id, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_curation_actions_action
    ON curation_actions(action, dataset_id);
"""


SortOrder = Callable[[int], Any]


"""How a persisted sort order (an int) becomes the header's own type.

A real Qt header wants ``Qt.SortOrder``; a duck-typed header (the tests)
takes the plain int. The core stays Qt-free and the view layer supplies
the converter - see ``ui/table_layout.py``.
"""


"""Schema version of one entry in ``table_layout.json``.

Bump when the meaning of a key changes. Entries without a version are
legacy (v0) and still readable; entries with a newer version are ignored
rather than half-applied.
"""


DISPOSITION_TOKENS = (
    "",
    "acknowledged",
    "fix-requested",
    "wontfix",
    "blocked",
    # Sensitivity sign-off vocabulary (dv-6z9t.7).
    "checked-no",
    "checked-yes",
    "information-requested",
)


RESOLVED_DISPOSITIONS = frozenset({"acknowledged", "wontfix", "checked-no", "checked-yes"})


def finding_key(check_id: str, path: str = "", message: str = "") -> str:
    """Stable identity for one finding across check re-runs.

    sha1 of (check_id, path, whitespace-normalized message): a re-run that
    reproduces a finding yields the same key, so stored dispositions and
    notes re-attach to it, while genuinely new findings start unresolved.
    Metadata rule findings pass the rule id as ``check_id`` and the
    requirement text as ``message`` (path empty).
    """
    import hashlib

    normalized = " ".join(str(message or "").split())
    raw = "\x1f".join([str(check_id or ""), str(path or ""), normalized])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _atomic_write_json(path: Path, payload: object) -> None:
    """Atomic JSON write via tmp+rename (crash-safe, never truncates)."""
    import os
    import tempfile

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload, indent=2, ensure_ascii=False)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(data)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


class AppState:
    def __init__(self, db_path: Path, timeout: float = 30.0) -> None:
        import threading

        db_path = Path(db_path)
        try:
            db_path.parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        # timeout avoids SQLITE_BUSY on concurrent dashboard/detail access;
        # WAL allows readers during writes; check_same_thread=False with a
        # write lock keeps Qt worker threads safe.
        self._conn = sqlite3.connect(str(db_path), timeout=timeout, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        try:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA busy_timeout=30000;")
        except sqlite3.Error:
            pass
        self._conn.executescript(_SCHEMA)
        self._lock = threading.Lock()
        self._closed = False

    def close(self) -> None:
        try:
            with self._lock:
                self._closed = True
                try:
                    self._conn.commit()
                except Exception:
                    pass
                self._conn.close()
        except Exception:
            try:
                self._conn.close()
            except Exception:
                pass

    # -- locked read helpers (dv-tuz3) ---------------------------------------
    # Readers take the same lock writers and close() take, and a reader
    # that arrives after close() gets the empty default instead of a
    # ProgrammingError from a closed connection. Rows are materialized
    # inside the lock; callers post-process them outside it.

    def _fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        with self._lock:
            if self._closed:
                return None
            return self._conn.execute(sql, params).fetchone()

    def _fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[Any]:
        with self._lock:
            if self._closed:
                return []
            return self._conn.execute(sql, params).fetchall()

    # -- curation action log -------------------------------------------

    def log_action(
        self,
        dataset_id: str,
        action: str,
        notes: str = "",
        actor: str = "curator",
        details: dict[str, Any] | None = None,
        timestamp: str | None = None,
    ) -> int:
        """Append one curation action. Returns the new row id."""
        ts = timestamp or _utcnow_iso()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO curation_actions "
                "(dataset_id, timestamp, action, actor, notes, details_json) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    dataset_id,
                    ts,
                    action,
                    actor,
                    notes or "",
                    json.dumps(details or {}, ensure_ascii=False),
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def list_actions(self, dataset_id: str, limit: int = 100) -> list[dict[str, Any]]:
        """Newest-first action log for one dataset."""
        rows = self._fetchall(
            "SELECT timestamp, action, actor, notes, details_json "
            "FROM curation_actions WHERE dataset_id = ? "
            "ORDER BY timestamp DESC, id DESC LIMIT ?",
            (dataset_id, limit),
        )
        out: list[dict[str, Any]] = []
        for row in rows:
            try:
                details = json.loads(row["details_json"] or "{}")
            except Exception:
                details = {}
            out.append(
                {
                    "timestamp": row["timestamp"],
                    "action": row["action"],
                    "actor": row["actor"],
                    "notes": row["notes"],
                    "details": details,
                }
            )
        return out

    # -- finding dispositions (dv-32x) ------------------------------------

    def set_finding_disposition(
        self,
        dataset_id: str,
        key: str,
        disposition: str,
        note: str = "",
    ) -> None:
        """Record (or clear, with disposition="") one finding's disposition."""
        key = str(key or "")
        if not key:
            return
        token = str(disposition or "")
        if token and token not in DISPOSITION_TOKENS:
            token = ""
        with self._lock:
            if token:
                self._conn.execute(
                    "INSERT INTO finding_dispositions "
                    "(dataset_id, finding_key, disposition, note, updated_at) "
                    "VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(dataset_id, finding_key) DO UPDATE SET "
                    "disposition=excluded.disposition, note=excluded.note, "
                    "updated_at=excluded.updated_at",
                    (dataset_id, key, token, str(note or ""), _utcnow_iso()),
                )
            else:
                self._conn.execute(
                    "DELETE FROM finding_dispositions WHERE dataset_id = ? AND finding_key = ?",
                    (dataset_id, key),
                )
            self._conn.commit()

    def get_finding_disposition(self, dataset_id: str, key: str) -> dict[str, Any] | None:
        """One finding's disposition row, or None when unset."""
        row = self._fetchone(
            "SELECT disposition, note, updated_at FROM finding_dispositions "
            "WHERE dataset_id = ? AND finding_key = ?",
            (dataset_id, key),
        )
        if row is None:
            return None
        return {
            "disposition": str(row["disposition"] or ""),
            "note": str(row["note"] or ""),
            "updated_at": str(row["updated_at"] or ""),
        }

    def list_finding_dispositions(self, dataset_id: str) -> dict[str, dict[str, Any]]:
        """{finding_key: {disposition, note, updated_at}} for one dataset."""
        rows = self._fetchall(
            "SELECT finding_key, disposition, note, updated_at "
            "FROM finding_dispositions WHERE dataset_id = ?",
            (dataset_id,),
        )
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            out[str(row["finding_key"])] = {
                "disposition": str(row["disposition"] or ""),
                "note": str(row["note"] or ""),
                "updated_at": str(row["updated_at"] or ""),
            }
        return out

    def get_sensitivity_review(self, dataset_id: str) -> dict[str, Any] | None:
        """One dataset's sensitivity questionnaire, or None when never saved."""
        row = self._fetchone(
            "SELECT answers_json, note, updated_at FROM sensitivity_reviews WHERE dataset_id = ?",
            (dataset_id,),
        )
        if row is None:
            return None
        try:
            answers = json.loads(row["answers_json"] or "{}")
        except Exception:
            answers = {}
        if not isinstance(answers, dict):
            answers = {}
        # Read aliases only (dv-6z9t.1): consent-irb loads as consent-reb.
        from curation.sensitivity import normalize_answers

        answers = normalize_answers(answers)
        return {
            "answers": answers,
            "note": str(row["note"] or ""),
            "updated_at": str(row["updated_at"] or ""),
        }

    def set_sensitivity_review(
        self, dataset_id: str, answers: dict[str, Any], note: str = ""
    ) -> None:
        """Upsert one dataset's sensitivity questionnaire.

        Raises sqlite3.Error (ProgrammingError after close()) — this is
        NOT a never-raises helper (dv-tuz3); callers that must survive a
        failed write catch it themselves.
        """
        from curation.sensitivity import normalize_answers

        payload = {str(k): str(v or "") for k, v in normalize_answers(answers).items()}
        with self._lock:
            self._conn.execute(
                "INSERT INTO sensitivity_reviews "
                "(dataset_id, answers_json, note, updated_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(dataset_id) DO UPDATE SET "
                "answers_json=excluded.answers_json, note=excluded.note, "
                "updated_at=excluded.updated_at",
                (
                    dataset_id,
                    json.dumps(payload, ensure_ascii=False),
                    str(note or ""),
                    _utcnow_iso(),
                ),
            )
            self._conn.commit()

    # -- response section order (composer) --------------------------------

    def get_response_order(self, dataset_id: str) -> list[str]:
        """Return the persisted section order for one dataset (empty when never saved)."""
        row = self._fetchone(
            "SELECT order_json FROM response_order WHERE dataset_id = ?",
            (dataset_id,),
        )
        if row is None:
            return []
        try:
            order = json.loads(row["order_json"] or "[]")
        except Exception:
            return []
        if not isinstance(order, list):
            return []
        return [str(item) for item in order if str(item)]

    def set_response_order(self, dataset_id: str, order: list[str]) -> None:
        """Upsert one dataset's section order.

        Raises sqlite3.Error (ProgrammingError after close()) — this is
        NOT a never-raises helper (dv-tuz3); callers that must survive a
        failed write catch it themselves.
        """
        payload = [str(item) for item in (order or []) if str(item)]
        with self._lock:
            self._conn.execute(
                "INSERT INTO response_order (dataset_id, order_json, updated_at) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(dataset_id) DO UPDATE SET "
                "order_json=excluded.order_json, updated_at=excluded.updated_at",
                (dataset_id, json.dumps(payload, ensure_ascii=False), _utcnow_iso()),
            )
            self._conn.commit()

    # -- depositor follow-ups (dv-5eg) ------------------------------------

    def open_follow_up(
        self,
        dataset_id: str,
        decision_label: str = "",
        opened_at: str | None = None,
    ) -> None:
        """Open (or refresh) the waiting-on-depositor state for a dataset.

        ``opened_at`` is preserved on a re-open so "since <date>" keeps the
        original request date when the curator re-sends revisions.
        """
        ts = opened_at or _utcnow_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO follow_ups "
                "(dataset_id, opened_at, decision_label, updated_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(dataset_id) DO UPDATE SET "
                "decision_label=excluded.decision_label, "
                "updated_at=excluded.updated_at",
                (dataset_id, ts, str(decision_label or ""), _utcnow_iso()),
            )
            self._conn.commit()

    def close_follow_up(self, dataset_id: str) -> bool:
        """Close a follow-up; True when one was open."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM follow_ups WHERE dataset_id = ?", (dataset_id,))
            self._conn.commit()
            return int(cur.rowcount or 0) > 0

    def set_follow_up_last_update(self, dataset_id: str, last_update: str) -> None:
        """Record the observed draft lastUpdateTime for an open follow-up."""
        with self._lock:
            self._conn.execute(
                "UPDATE follow_ups SET last_update = ?, updated_at = ? WHERE dataset_id = ?",
                (str(last_update or ""), _utcnow_iso(), dataset_id),
            )
            self._conn.commit()

    def get_follow_up(self, dataset_id: str) -> dict[str, Any] | None:
        """One dataset's follow-up (with derived state), or None."""
        _fu: Any = None
        try:
            import curation.follow_ups as _fu
        except Exception:  # pragma: no cover - module is part of the app
            pass
        row = self._fetchone(
            "SELECT dataset_id, opened_at, decision_label, last_update "
            "FROM follow_ups WHERE dataset_id = ?",
            (dataset_id,),
        )
        if row is None:
            return None
        opened_at = str(row["opened_at"] or "")
        last_update = str(row["last_update"] or "")
        state = _fu.state_for(opened_at, last_update) if _fu is not None else ""
        return {
            "dataset_id": str(row["dataset_id"] or ""),
            "opened_at": opened_at,
            "decision_label": str(row["decision_label"] or ""),
            "last_update": last_update,
            "state": state,
        }

    def list_follow_ups(self) -> dict[str, dict[str, Any]]:
        """{persistent_id: follow-up} for every open follow-up."""
        _fu: Any = None
        try:
            import curation.follow_ups as _fu
        except Exception:  # pragma: no cover - module is part of the app
            pass
        rows = self._fetchall(
            "SELECT dataset_id, opened_at, decision_label, last_update FROM follow_ups"
        )
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            opened_at = str(row["opened_at"] or "")
            last_update = str(row["last_update"] or "")
            out[str(row["dataset_id"])] = {
                "dataset_id": str(row["dataset_id"] or ""),
                "opened_at": opened_at,
                "decision_label": str(row["decision_label"] or ""),
                "last_update": last_update,
                "state": (_fu.state_for(opened_at, last_update) if _fu is not None else ""),
            }
        return out

    def last_action(self, dataset_id: str, action: str) -> dict[str, Any] | None:
        """Newest action of a given type, or None."""
        row = self._fetchone(
            "SELECT timestamp, action, actor, notes, details_json "
            "FROM curation_actions WHERE dataset_id = ? AND action = ? "
            "ORDER BY timestamp DESC, id DESC LIMIT 1",
            (dataset_id, action),
        )
        if row is None:
            return None
        try:
            details = json.loads(row["details_json"] or "{}")
        except Exception:
            details = {}
        return {
            "timestamp": row["timestamp"],
            "action": row["action"],
            "actor": row["actor"],
            "notes": row["notes"],
            "details": details,
        }

    def list_action_datasets(self, action: str) -> set[str]:
        """Every dataset that has at least one action of this type.

        One query, so "which datasets still need a decision" costs a single
        round trip no matter how long the queue is (dv-lv0m).
        """
        try:
            rows = self._fetchall(
                "SELECT DISTINCT dataset_id FROM curation_actions WHERE action = ?",
                (str(action or ""),),
            )
            return {str(row["dataset_id"]) for row in rows if row["dataset_id"]}
        except Exception:
            return set()


def open_state(workspace: Path) -> AppState:
    """Open <workspace>/state.db (creating dirs as needed)."""
    return AppState(Path(workspace) / "state.db")


_SIZE_CACHE_NAME = "dataset_sizes.json"


_TABLE_LAYOUT_NAME = "table_layout.json"


_UI_PREFS_NAME = "ui_prefs.json"


def read_ui_pref(workspace: Path, key: str, default: Any = None) -> Any:
    """One UI preference from <workspace>/ui_prefs.json (never raises)."""
    path = Path(workspace) / _UI_PREFS_NAME
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except Exception as exc:
        _warn_failure("ui preference read", exc)
        return default
    if not isinstance(raw, dict):
        return default
    value = raw.get(key, default)
    return value if value is not None else default


def write_ui_pref(workspace: Path, key: str, value: Any) -> None:
    """Persist one UI preference (best-effort, never raises)."""
    try:
        path = Path(workspace) / _UI_PREFS_NAME
        try:
            raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except Exception:
            raw = {}
        if not isinstance(raw, dict):
            raw = {}
        raw[key] = value
        _atomic_write_json(path, raw)
    except Exception as exc:
        _warn_failure("ui preference write", exc)


def read_size_cache(workspace: Path) -> dict[str, dict[str, Any]]:
    """{persistent_id: {"size": bytes, "files": n}} from the last metadata load.

    Never raises; returns {} when the cache is missing or corrupt.
    """
    try:
        raw = json.loads((Path(workspace) / _SIZE_CACHE_NAME).read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for pid, entry in raw.items():
        if not isinstance(entry, dict):
            continue
        try:
            out[str(pid)] = {
                "size": int(entry.get("size", 0) or 0),
                "files": int(entry.get("files", 0) or 0),
            }
        except Exception:
            continue
    return out


def write_size_entry(workspace: Path, persistent_id: str, size_bytes: int, file_count: int) -> None:
    """Record a dataset's summed inventory size (best-effort, never raises)."""
    try:
        path = Path(workspace) / _SIZE_CACHE_NAME
        try:
            raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except Exception:
            raw = {}
        if not isinstance(raw, dict):
            raw = {}
        raw[persistent_id] = {"size": int(size_bytes or 0), "files": int(file_count or 0)}
        _atomic_write_json(path, raw)
    except Exception as exc:
        _warn_failure("size cache write", exc)


def _table_layout_path(workspace: Path) -> Path:
    return Path(workspace) / _TABLE_LAYOUT_NAME


def _enum_int(value: Any) -> int:
    """Best-effort int from an enum member OR a plain int.

    Some Qt builds raise TypeError on int(enum), so .value is the
    fallback; duck-typed headers (tests) may return plain ints.
    """
    try:
        return int(value)
    except Exception:
        pass
    v = getattr(value, "value", None)
    if isinstance(v, int):
        return v
    return 0


TABLE_LAYOUT_VERSION = 1


"""Schema version of one entry in ``table_layout.json``.

Bump when the meaning of a key changes. Entries without a version are
legacy (v0) and still readable; entries with a newer version are ignored
rather than half-applied.
"""


def table_layout_entry_valid(entry: Any, column_count: int) -> bool:
    """Check whether a saved layout entry fits a header with this many columns.

    A layout saved for a different table shape (an older build with more
    or fewer columns) must not be applied: the widths would land on the
    wrong columns and squeeze the table. Legacy entries (no "v" key) are
    accepted when their width list matches the column count.
    """
    if not isinstance(entry, dict) or not entry:
        return False
    version = entry.get("v")
    if version is not None:
        try:
            if int(version) > TABLE_LAYOUT_VERSION:
                return False
        except Exception:
            return False
    widths = entry.get("widths")
    if not isinstance(widths, list):
        return False
    return len(widths) == int(column_count)


def save_table_state(workspace: Path, name: str, header: Any) -> None:
    """Persist a table's full view state (best-effort, never raises).

    Records column widths, the user's sort indicator, hidden columns, and
    the visual column order so the table reopens exactly as it was left.
    Extra keys are additive: older readers keep the "widths" contract.
    The entry carries the schema version (see TABLE_LAYOUT_VERSION), so a
    layout saved by a newer build is ignored instead of misapplied.
    """
    try:
        path = _table_layout_path(workspace)
        try:
            raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except Exception:
            raw = {}
        if not isinstance(raw, dict):
            raw = {}
        count = header.count()
        entry: dict[str, Any] = {
            "v": TABLE_LAYOUT_VERSION,
            "widths": [header.sectionSize(i) for i in range(count)],
        }
        try:
            if header.isSortIndicatorShown():
                entry["sort"] = [
                    int(header.sortIndicatorSection()),
                    _enum_int(header.sortIndicatorOrder()),
                ]
                entry["sort_shown"] = True
        except Exception:
            pass
        try:
            entry["hidden"] = [bool(header.isSectionHidden(i)) for i in range(count)]
        except Exception:
            pass
        try:
            entry["order"] = [int(header.visualIndex(i)) for i in range(count)]
        except Exception:
            pass
        raw[name] = entry
        _atomic_write_json(path, raw)
    except Exception as exc:
        _warn_failure("table layout save", exc)


def snapshot_table_view(header: Any) -> dict[str, Any]:
    """Capture a header's current view state for later reset (never raises).

    Records widths, hidden columns, visual order, and the sort indicator —
    call right after construction (before restore) so reset reproduces the
    fresh-start view exactly.
    """
    snap: dict[str, Any] = {
        "widths": [],
        "hidden": [],
        "order": [],
        "sort": None,
        "sort_shown": False,
    }
    try:
        count = header.count()
        snap["widths"] = [header.sectionSize(i) for i in range(count)]
        try:
            snap["hidden"] = [bool(header.isSectionHidden(i)) for i in range(count)]
        except Exception:
            pass
        try:
            snap["order"] = [int(header.visualIndex(i)) for i in range(count)]
        except Exception:
            pass
        try:
            if header.isSortIndicatorShown():
                snap["sort"] = [
                    int(header.sortIndicatorSection()),
                    _enum_int(header.sortIndicatorOrder()),
                ]
                snap["sort_shown"] = True
        except Exception:
            pass
    except Exception as exc:
        _warn_failure("table view snapshot", exc)
    return snap


def apply_table_view(  # noqa: C901 - grandfathered; complexity burns down as dv-hcg decomposition lands
    header: Any, snap: Any, sort_order: SortOrder | None = None
) -> None:
    """Re-apply a view-state dict (snapshot or persisted entry). Never raises.

    ``sort_order`` converts the persisted sort direction (an int) into
    the type the header expects; the default passes the int straight
    through, which is what duck-typed headers take.
    """
    try:
        if not isinstance(snap, dict):
            return
        count = header.count()
        try:
            header.blockSignals(True)
            # -- widths ---------------------------------------------------
            widths = snap.get("widths")
            if isinstance(widths, list):
                for i, width in enumerate(widths):
                    if i >= count:
                        break
                    try:
                        header.resizeSection(i, max(20, int(width)))
                    except Exception:
                        continue
            # -- hidden columns -------------------------------------------
            hidden = snap.get("hidden")
            if isinstance(hidden, list):
                for i, flag in enumerate(hidden):
                    if i >= count:
                        break
                    try:
                        header.setSectionHidden(i, bool(flag))
                    except Exception:
                        continue
            # -- visual column order --------------------------------------
            order = snap.get("order")
            if isinstance(order, list) and len(order) == count:
                # order[logical] = visual index wanted; move into place one
                # target slot at a time (moveSection works in visual slots).
                for target in range(count):
                    logical = next((i for i in range(count) if order[i] == target), None)
                    if logical is None:
                        continue
                    try:
                        current = header.visualIndex(logical)
                        if current != target:
                            header.moveSection(current, target)
                    except Exception:
                        continue
        finally:
            try:
                header.blockSignals(False)
            except Exception:
                pass
        # -- sort indicator (after widths/order: fires one reorder) -------
        # Legacy entries carry neither key: leave the indicator alone.
        sort = snap.get("sort")
        if not isinstance(sort, list) and ("sort" in snap or "sort_shown" in snap):
            try:
                header.setSortIndicatorShown(False)
            except Exception:
                pass
        elif isinstance(sort, list) and len(sort) == 2:
            try:
                column = int(sort[0])
                if 0 <= column < count:
                    # Real Qt headers want the enum; duck-typed headers
                    # accept the plain int (first call falls back).
                    try:
                        order_value = sort_order(int(sort[1])) if sort_order else int(sort[1])
                        header.setSortIndicator(column, order_value)
                    except Exception:
                        header.setSortIndicator(column, int(sort[1]))
                    if snap.get("sort_shown"):
                        try:
                            header.setSortIndicatorShown(True)
                        except Exception:
                            pass
                    else:
                        try:
                            header.setSortIndicatorShown(False)
                        except Exception:
                            pass
            except Exception:
                pass
    except Exception as exc:
        _warn_failure("table view apply", exc)


def clear_table_state(workspace: Path, name: str) -> None:
    """Drop one table's persisted entry so defaults survive restarts."""
    try:
        path = _table_layout_path(workspace)
        if not path.exists():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            _warn_failure("table layout read", exc)
            return
        if not isinstance(raw, dict) or name not in raw:
            return
        try:
            del raw[name]
        except Exception:
            return
        _atomic_write_json(path, raw)
    except Exception as exc:
        _warn_failure("table layout clear", exc)


def remap_table_layout_entry(
    workspace: Path,
    name: str,
    new_to_old: list[int | None],
    default_width: int = 120,
) -> bool:
    """Re-shape a persisted table layout onto a new column layout.

    ``new_to_old[new_index]`` is the index that column had in the entry
    saved by an older build (``None`` for a brand-new column, which gets
    ``default_width``). Widths and hidden flags are re-mapped; order and
    the sort indicator are dropped (they are column-index specific and a
    renumbered column could inherit the wrong meaning). The rewritten
    entry keeps the current schema version. Returns True when an entry
    was rewritten; False when nothing matched (no file, wrong shape
    already, or an unreadable entry) — in which case the normal
    column-count validation in ``restore_table_state`` still protects
    the table.
    """
    try:
        path = _table_layout_path(workspace)
        if not path.exists():
            return False
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return False
        entry = raw.get(name)
        if not isinstance(entry, dict):
            return False
        widths = entry.get("widths")
        if not isinstance(widths, list) or not widths:
            return False
        if len(widths) == len(new_to_old):
            return False  # already the new shape
        mapping = [idx for idx in new_to_old if idx is not None]
        if not mapping or max(mapping) >= len(widths):
            return False
        new_widths = [
            int(widths[old]) if old is not None else int(default_width) for old in new_to_old
        ]
        new_entry: dict[str, Any] = {
            "v": TABLE_LAYOUT_VERSION,
            "widths": new_widths,
        }
        hidden = entry.get("hidden")
        if isinstance(hidden, list) and len(hidden) == len(widths):
            new_entry["hidden"] = [
                bool(hidden[old]) if old is not None else False for old in new_to_old
            ]
        raw[name] = new_entry
        _atomic_write_json(path, raw)
        return True
    except Exception:
        return False


def restore_table_state(
    workspace: Path, name: str, header: Any, sort_order: SortOrder | None = None
) -> bool:
    """Re-apply a persisted view state (best-effort, never raises).

    Widths always come back; sort indicator, hidden columns, and visual
    order apply only when they were saved (newer saves only).
    An entry saved for a different column count (an older table shape) is
    ignored: it would squeeze the wrong columns.
    Returns True when a saved entry was applied (caller should skip
    content auto-fit so the user's layout wins).

    ``sort_order`` is the header's sort-direction converter - the view
    layer owns it so this module stays Qt-free.
    """
    try:
        path = _table_layout_path(workspace)
        if not path.exists():
            return False
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return False
        entry = raw.get(name)
        if not table_layout_entry_valid(entry, header.count()):
            return False
        apply_table_view(header, entry, sort_order)
        return True
    except Exception:
        return False


# -- last open dataset (dv-y9ev) --------------------------------------
#
# The record is deliberately small and self-describing: the instance it
# belongs to, the account fingerprint, the dataset and where inside it the
# curator was. Restore compares the instance and the fingerprint first, so
# pointing the app at another server (or another account) can never reopen
# a dataset the current token may not read.

_LAST_VIEW_NAME = "last_view.json"

_LAST_VIEW_VERSION = 1

#: Pages the detail view can be on. Anything else restores as "review".
LAST_VIEW_PAGES = ("review", "response")


def instance_key(base_url: str) -> str:
    """Return the normalized instance identity (scheme+host+path, lower-cased)."""
    try:
        return (base_url or "").rstrip("/").lower()
    except Exception:
        return ""


def token_fingerprint(api_token: str) -> str:
    """Short, stable fingerprint of an API token - never the token itself.

    The same construction the client caches use (sha256, truncated), so a
    persisted record and an in-memory cache key describe the same account.
    """
    import hashlib

    try:
        return hashlib.sha256((api_token or "").encode("utf-8")).hexdigest()[:16]
    except Exception:
        return ""


def _last_view_path(workspace: Path) -> Path:
    return Path(workspace) / _LAST_VIEW_NAME


def read_last_view(workspace: Path) -> dict[str, Any] | None:
    """Return the raw persisted record, or None (never raises).

    Callers that need the instance/token guard use :func:`last_view_for`.
    """
    try:
        raw = json.loads(_last_view_path(workspace).read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    pid = str(raw.get("pid") or "").strip()
    if not pid:
        return None
    page = str(raw.get("page") or "review")
    return {
        "v": int(raw.get("v") or _LAST_VIEW_VERSION),
        "base_url": str(raw.get("base_url") or ""),
        "token_fp": str(raw.get("token_fp") or ""),
        "pid": pid,
        "title": str(raw.get("title") or ""),
        "page": page if page in LAST_VIEW_PAGES else "review",
        "section": str(raw.get("section") or ""),
        "updated_at": str(raw.get("updated_at") or ""),
    }


def last_view_for(workspace: Path, base_url: str, api_token: str) -> dict[str, Any] | None:
    """Return the last view when it belongs to this instance AND this account.

    Returns None for a different server, a different token, a corrupt or
    missing file - the caller then starts at the dashboard (dv-y9ev).
    """
    record = read_last_view(workspace)
    if record is None:
        return None
    if record["base_url"] != instance_key(base_url):
        return None
    if record["token_fp"] != token_fingerprint(api_token):
        return None
    return record


def write_last_view(
    workspace: Path,
    base_url: str,
    api_token: str,
    persistent_id: str,
    page: str = "review",
    section: str = "",
    title: str = "",
) -> None:
    """Persist where the curator is (best-effort, never raises)."""
    pid = str(persistent_id or "").strip()
    if not pid:
        return
    try:
        page_name = str(page or "review")
        if page_name not in LAST_VIEW_PAGES:
            page_name = "review"
        payload: dict[str, Any] = {
            "v": _LAST_VIEW_VERSION,
            "base_url": instance_key(base_url),
            "token_fp": token_fingerprint(api_token),
            "pid": pid,
            "title": str(title or ""),
            "page": page_name,
            "section": str(section or ""),
            "updated_at": _utcnow_iso(),
        }
        _atomic_write_json(_last_view_path(workspace), payload)
    except Exception:
        pass


def clear_last_view(workspace: Path) -> None:
    """Forget the last view (best-effort, never raises)."""
    try:
        _last_view_path(workspace).unlink()
    except Exception:
        pass
