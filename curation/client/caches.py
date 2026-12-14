"""Identity/labels/metadatablock caches for the client.

In-memory maps are bounded and keyed by base URL plus, where permissions
matter, a token fingerprint — never the token itself. Disk persistence is
best-effort and atomic (metadatablocks_cache.json and curation_labels.json).
Write failures are logged and swallowed.
"""

import copy
import hashlib
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from curation.client.parsers import top_level_collection
from curation.config import base_url_key


def _warn_failure(operation: str, exc: BaseException) -> None:
    """Record a cache failure without breaking the caller (never logs tokens)."""
    try:
        from curation.applog import get_app_log

        get_app_log().warn(f"{operation} failed ({type(exc).__name__})")
    except Exception:
        pass


# Authenticated-identity cache: (base_url, token fingerprint) -> /api/users/:me data.
# Keyed by a SHA-256 fingerprint, never the token itself. Successes only —
# a failure (bad token, network) returns None and retries next time.
# Collection roles share the lock with a (base_url, fingerprint, alias) key.
_ME_CACHE: dict[tuple[str, str], dict[str, Any]] = {}
_ROLE_CACHE: dict[tuple[str, str, str], list[str]] = {}
_ME_LOCK = threading.Lock()


def _me_cache_key(base_url: str, api_token: str) -> tuple[str, str]:
    try:
        base = (base_url or "").rstrip("/").lower()
    except Exception:
        base = ""
    try:
        fp = hashlib.sha256((api_token or "").encode("utf-8")).hexdigest()[:16]
    except Exception:
        fp = ""
    return (base, fp)


# Serializes the disk caches' read-modify-write cycles across threads.
# Worker threads (e.g. the metadata-blocks prefetch and the labels fetch)
# can otherwise both read the file, merge their own slot, and write —
# the second write then drops the first writer's slot. One lock for both
# cache files: writes are rare and both files are tiny.
_DISK_CACHE_LOCK = threading.Lock()


def _read_json_object(path: Path) -> dict[str, Any]:
    """Best-effort read of a JSON object cache file; {} on any problem."""
    try:
        if not path.exists():
            return {}
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    """Replace a JSON cache atomically, leaving the old file intact on failure."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _fresh_enough(fetched_at: Any, ttl_seconds: float) -> bool:
    try:
        stamp = float(fetched_at)
    except (TypeError, ValueError):
        return False
    # Missing timestamps belong to the old cache-without-invalidation format.
    # Treat them as unknown so every legacy slot gets one fresh probe.
    return 0 <= time.time() - stamp < ttl_seconds


# In-process allowed-labels cache: (base_url, fingerprint, top_level) ->
# (monotonic timestamp, labels). The endpoint needs PublishDataset permission,
# so entries must never cross accounts. [] is a valid probed negative entry;
# None means "unknown, may fetch". Entries expire so instance-side changes are
# picked up without restarting the app.
_ALLOWED_LABELS_TTL_S = 6 * 60 * 60
_ALLOWED_LABELS_MEMO_LIMIT = 64
_ALLOWED_LABELS_CACHE: dict[tuple[str, str, str], tuple[float, list[str]]] = {}
_ALLOWED_LABELS_LOCK = threading.Lock()

_ALLOWED_LABELS_FILE = "curation_labels.json"


def allowed_labels_cache_key(
    base_url: str, collection: str, api_token: str = ""
) -> tuple[str, str, str]:
    """Memory-cache key: normalized instance, account fingerprint, collection."""
    base, fingerprint = _me_cache_key(base_url, api_token)
    return (base, fingerprint, top_level_collection(collection or "").lower())


def get_cached_allowed_labels(
    base_url: str, collection: str, api_token: str = ""
) -> list[str] | None:
    """Return fresh cached allowed labels, or None when unknown/stale."""
    key = allowed_labels_cache_key(base_url, collection, api_token)
    try:
        with _ALLOWED_LABELS_LOCK:
            hit = _ALLOWED_LABELS_CACHE.get(key)
            if hit is not None and time.monotonic() - hit[0] >= _ALLOWED_LABELS_TTL_S:
                _ALLOWED_LABELS_CACHE.pop(key, None)
                hit = None
        return list(hit[1]) if hit is not None else None
    except Exception:
        return None


def set_cached_allowed_labels(
    base_url: str, collection: str, labels: list[str], api_token: str = ""
) -> None:
    """Store a successful allowed-label probe (including []) with a TTL."""
    try:
        clean = [str(lbl).strip() for lbl in (labels or []) if str(lbl).strip()]
        key = allowed_labels_cache_key(base_url, collection, api_token)
        with _ALLOWED_LABELS_LOCK:
            _ALLOWED_LABELS_CACHE.pop(key, None)
            while len(_ALLOWED_LABELS_CACHE) >= _ALLOWED_LABELS_MEMO_LIMIT:
                _ALLOWED_LABELS_CACHE.pop(next(iter(_ALLOWED_LABELS_CACHE)))
            _ALLOWED_LABELS_CACHE[key] = (time.monotonic(), clean)
    except Exception:
        pass


def _allowed_labels_disk_key(base_url: str, collection: str, api_token: str = "") -> str:
    base, fingerprint = _me_cache_key(base_url, api_token)
    top = top_level_collection(collection or "").lower() or "whole repository"
    return f"{base}|{fingerprint}|{top}"


def read_allowed_labels_cache(
    workspace: Path, base_url: str, collection: str, api_token: str = ""
) -> list[str] | None:
    """Read a fresh, successfully probed label slot (None = unknown/stale).

    Only v2 slots stamped by a real discovery round and carrying a fresh
    ``fetched_at`` timestamp count as hits. Truncated JSON, old token-blind
    authenticated slots and expired entries are ignored without raising.
    Unauthenticated legacy keys remain readable for backwards compatibility;
    authenticated reads never fall back to another account's token-blind slot.
    A hit warms the bounded memory cache.
    """
    try:
        path = Path(workspace) / _ALLOWED_LABELS_FILE
        if not path.exists():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        entry = raw.get(_allowed_labels_disk_key(base_url, collection, api_token))
        if not isinstance(entry, dict) and not api_token:
            # Legacy key: bare instance URL (pre-top-level, anonymous cache).
            entry = raw.get((base_url or "").rstrip("/").lower())
        if not isinstance(entry, dict):
            return None
        if entry.get("probed") is not True or entry.get("v") != 2:
            return None
        if not _fresh_enough(entry.get("fetched_at"), _ALLOWED_LABELS_TTL_S):
            return None
        labels = entry.get("labels", [])
        if not isinstance(labels, list):
            return None
        clean = [str(lbl) for lbl in labels if str(lbl).strip()]
        set_cached_allowed_labels(base_url, collection, clean, api_token)
        return clean
    except Exception as exc:
        _warn_failure("allowed-labels cache read", exc)
        return None


def write_allowed_labels_cache(
    workspace: Path,
    base_url: str,
    collection: str,
    labels: list[str],
    api_token: str = "",
) -> None:
    """Atomically persist one successful allowed-label probe (best-effort).

    Callers must pass pure HTTP-200 probe results, never a filter union or a
    failed/empty fallback. The timestamp gives the slot a bounded lifetime.
    """
    try:
        path = Path(workspace) / _ALLOWED_LABELS_FILE
        clean = [str(lbl) for lbl in (labels or []) if str(lbl).strip()]
        with _DISK_CACHE_LOCK:
            raw = _read_json_object(path)
            raw[_allowed_labels_disk_key(base_url, collection, api_token)] = {
                "labels": clean,
                "collection": (collection or "").strip(),
                "probed": True,
                "v": 2,
                "fetched_at": time.time(),
            }
            _write_json_atomic(path, raw)
        set_cached_allowed_labels(base_url, collection, clean, api_token)
    except Exception as exc:
        _warn_failure("allowed-labels cache write", exc)


# -- metadata blocks (field catalog broadcast by Dataverse) -------------------
# The Review-configuration page lists every metadata field the connected
# Dataverse knows about. A successful empty catalog is cacheable; fetch failures
# raise before reaching these writers and therefore cannot stamp an empty slot.
_METADATABLOCKS_FILE = "metadatablocks_cache.json"
_METADATA_FIELDS_TTL_S = 24 * 60 * 60
_METADATA_FIELDS_MEMO_LIMIT = 16
_METADATABLOCKS_MEMO: dict[tuple[str], tuple[float, list[dict[str, Any]]]] = {}
_METADATABLOCKS_LOCK = threading.Lock()


def _metadatablocks_disk_key(base_url: str) -> str:
    return base_url_key(base_url)


def get_cached_metadata_fields(base_url: str) -> list[dict[str, Any]] | None:
    """Return the fresh cached field catalog for a base URL, if present."""
    key = (_metadatablocks_disk_key(base_url),)
    try:
        with _METADATABLOCKS_LOCK:
            hit = _METADATABLOCKS_MEMO.get(key)
            if hit is not None and time.monotonic() - hit[0] >= _METADATA_FIELDS_TTL_S:
                _METADATABLOCKS_MEMO.pop(key, None)
                hit = None
        return [dict(f) for f in hit[1]] if hit is not None else None
    except Exception:
        return None


def set_cached_metadata_fields(base_url: str, fields: list[dict[str, Any]]) -> None:
    """Store a successful field-catalog fetch in the bounded memory cache."""
    try:
        clean = [dict(f) for f in (fields or []) if isinstance(f, dict) and f.get("field")]
        key = (_metadatablocks_disk_key(base_url),)
        with _METADATABLOCKS_LOCK:
            _METADATABLOCKS_MEMO.pop(key, None)
            while len(_METADATABLOCKS_MEMO) >= _METADATA_FIELDS_MEMO_LIMIT:
                _METADATABLOCKS_MEMO.pop(next(iter(_METADATABLOCKS_MEMO)))
            _METADATABLOCKS_MEMO[key] = (time.monotonic(), clean)
    except Exception:
        pass


def read_metadata_fields_cache(workspace: Path, base_url: str) -> list[dict[str, Any]] | None:
    """Fresh field catalog from disk (None = unknown/stale). Never raises."""
    try:
        path = Path(workspace) / _METADATABLOCKS_FILE
        if not path.exists():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        entry = raw.get(_metadatablocks_disk_key(base_url))
        if not isinstance(entry, dict):
            return None
        if not _fresh_enough(entry.get("fetched_at"), _METADATA_FIELDS_TTL_S):
            return None
        fields = entry.get("fields", [])
        if not isinstance(fields, list):
            return None
        clean = [dict(f) for f in fields if isinstance(f, dict) and f.get("field")]
        set_cached_metadata_fields(base_url, clean)
        return clean
    except Exception as exc:
        _warn_failure("metadata-fields cache read", exc)
        return None


def write_metadata_fields_cache(
    workspace: Path, base_url: str, fields: list[dict[str, Any]]
) -> None:
    """Atomically persist a successful instance field catalog (best-effort)."""
    try:
        path = Path(workspace) / _METADATABLOCKS_FILE
        clean = [dict(f) for f in (fields or []) if isinstance(f, dict) and f.get("field")]
        with _DISK_CACHE_LOCK:
            raw = _read_json_object(path)
            raw[_metadatablocks_disk_key(base_url)] = {
                "fields": clean,
                "fetched_at": time.time(),
            }
            _write_json_atomic(path, raw)
        set_cached_metadata_fields(base_url, clean)
    except Exception as exc:
        _warn_failure("metadata-fields cache write", exc)


# -- file inventory (per dataset/version) ------------------------------------
# The detail view, the version/compare panes and the download preflight all
# need the same file inventory within a session. Cache the parsed payload for
# a short window so a second open (or the download that follows) costs no
# GET. Keyed by instance + token fingerprint + pid + version, so a token or
# instance switch never reuses another account's inventory. Entries expire so
# a new version or upload is picked up without a restart; a write path can
# also invalidate one pid explicitly.
_INVENTORY_TTL_S = 60.0
_INVENTORY_MEMO_LIMIT = 64
_INVENTORY_CACHE: dict[tuple[str, str, str, str], tuple[float, list[dict[str, Any]]]] = {}
_INVENTORY_LOCK = threading.Lock()
# Latest observed version signature per (base, fingerprint, pid): a change
# (a new version or an upload) invalidates that pid's inventory entries.
_INVENTORY_VERSION_MARKERS: dict[tuple[str, str, str], str] = {}
_INVENTORY_MARKER_LIMIT = 64


def _normalize_inventory_version(version: str) -> str:
    return (version or "draft").lstrip(":").lower() or "draft"


def inventory_cache_key(
    base_url: str, api_token: str, persistent_id: str, version: str = "draft"
) -> tuple[str, str, str, str]:
    """Memory-cache key: instance, account fingerprint, pid, version."""
    base, fingerprint = _me_cache_key(base_url, api_token)
    return (base, fingerprint, (persistent_id or "").strip(), _normalize_inventory_version(version))


def get_cached_inventory(
    base_url: str, api_token: str, persistent_id: str, version: str = "draft"
) -> list[dict[str, Any]] | None:
    """Return a fresh cached inventory, or None when unknown/stale."""
    key = inventory_cache_key(base_url, api_token, persistent_id, version)
    try:
        with _INVENTORY_LOCK:
            hit = _INVENTORY_CACHE.get(key)
            if hit is not None and time.monotonic() - hit[0] >= _INVENTORY_TTL_S:
                _INVENTORY_CACHE.pop(key, None)
                hit = None
        return copy.deepcopy(hit[1]) if hit is not None else None
    except Exception:
        return None


def set_cached_inventory(
    base_url: str,
    api_token: str,
    persistent_id: str,
    inventory: list[dict[str, Any]],
    version: str = "draft",
) -> None:
    """Store a successful inventory fetch in the bounded memory cache."""
    try:
        clean = [copy.deepcopy(item) for item in (inventory or []) if isinstance(item, dict)]
        key = inventory_cache_key(base_url, api_token, persistent_id, version)
        with _INVENTORY_LOCK:
            _INVENTORY_CACHE.pop(key, None)
            while len(_INVENTORY_CACHE) >= _INVENTORY_MEMO_LIMIT:
                _INVENTORY_CACHE.pop(next(iter(_INVENTORY_CACHE)))
            _INVENTORY_CACHE[key] = (time.monotonic(), clean)
    except Exception:
        pass


def invalidate_inventory_cache(
    persistent_id: str | None = None,
    base_url: str | None = None,
    api_token: str | None = None,
) -> None:
    """Drop cached inventory entries (all, or one pid on one instance/account)."""
    try:
        with _INVENTORY_LOCK:
            if persistent_id is None and base_url is None:
                _INVENTORY_CACHE.clear()
                _INVENTORY_VERSION_MARKERS.clear()
                return
            base, fingerprint = _me_cache_key(base_url or "", api_token or "")
            pid = (persistent_id or "").strip()
            for inv_key in list(_INVENTORY_CACHE):
                if base_url is not None and inv_key[0] != base:
                    continue
                if api_token is not None and inv_key[1] != fingerprint:
                    continue
                if pid and inv_key[2] != pid:
                    continue
                _INVENTORY_CACHE.pop(inv_key, None)
            for marker_key in list(_INVENTORY_VERSION_MARKERS):
                if base_url is not None and marker_key[0] != base:
                    continue
                if api_token is not None and marker_key[1] != fingerprint:
                    continue
                if pid and marker_key[2] != pid:
                    continue
                _INVENTORY_VERSION_MARKERS.pop(marker_key, None)
    except Exception as exc:
        # A failed invalidation means a stale inventory can keep serving; say
        # so instead of vanishing (dv-8ih1).
        _warn_failure("inventory cache invalidation", exc)


def note_inventory_version(
    base_url: str, api_token: str, persistent_id: str, signature: str
) -> bool:
    """Record a version signature; invalidate the pid's inventory when it changes.

    Returns True when the signature differed (a new version or upload) and the
    cached inventory was dropped. The marker map is bounded like the cache.
    """
    try:
        base, fingerprint = _me_cache_key(base_url, api_token)
        pid = (persistent_id or "").strip()
        marker_key = (base, fingerprint, pid)
        sig = str(signature or "")
        with _INVENTORY_LOCK:
            previous = _INVENTORY_VERSION_MARKERS.get(marker_key)
            if previous == sig:
                return False
            while len(_INVENTORY_VERSION_MARKERS) >= _INVENTORY_MARKER_LIMIT:
                _INVENTORY_VERSION_MARKERS.pop(next(iter(_INVENTORY_VERSION_MARKERS)))
            _INVENTORY_VERSION_MARKERS[marker_key] = sig
            for key in list(_INVENTORY_CACHE):
                if key[0] == base and key[1] == fingerprint and key[2] == pid:
                    _INVENTORY_CACHE.pop(key, None)
        return True
    except Exception:
        return False
