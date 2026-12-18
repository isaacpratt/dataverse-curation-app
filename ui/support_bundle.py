"""The support bundle: a one-click, token-free snapshot for a support request.

The bundle is regenerated at click time (never cached): version, platform,
paths (rendered with ``~`` for the home directory), the connection in use,
the last known identity, the bundled libraries and external tools (with the
size on disk), and the tail of the in-memory log. The API token
is never included - the config file's token value is scrubbed from the
rendered text as a last line of defence, and the log buffer is redacted at
write time (``curation.applog``).

The identity rows the Settings page shows are mirrored here through
``set_last_identity`` so the bundle can say who was checked in this
session without a network call on the click path.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ui.i18n import t

_LOG_TAIL = 30

#: The identity currently shown on the Settings page, or None when it was
#: never checked (or the check failed). Session state only - never persisted.
_last_identity: dict[str, str] | None = None


def set_last_identity(identity: dict[str, Any] | None) -> None:
    """Record the identity rows shown in Settings (or clear them)."""
    global _last_identity
    if not identity:
        _last_identity = None
        return
    _last_identity = {str(k): str(v) for k, v in identity.items() if v not in (None, "")}


def last_identity() -> dict[str, str] | None:
    return dict(_last_identity) if _last_identity else None


def tilde_path(path: str | Path) -> str:
    """Render ``path`` with ``~`` for the current user's home directory."""
    try:
        raw = str(path)
        home = str(Path.home())
        if not home:
            return raw
        if os.name == "nt":
            match = raw.lower().startswith(home.lower())
        else:
            match = raw == home or raw.startswith(home + os.sep)
        if match:
            rest = raw[len(home) :].lstrip("/\\")
            return "~" + ((os.sep + rest) if rest else "")
        return raw
    except Exception:
        return str(path)


def _app_version() -> str:
    try:
        from engine import __version__

        return str(__version__)
    except Exception:
        return "unknown"


def _qt_version() -> str:
    try:
        from PySide6 import __version__

        return str(__version__)
    except Exception:
        return "unknown"


def _platform_text() -> str:
    try:
        if sys.platform == "win32":
            v = sys.getwindowsversion()
            return f"Windows {v.major}.{v.minor}.{v.build}"
        import platform

        return f"{platform.system()} {platform.release()}"
    except Exception:
        return "unknown"


def _provenance() -> tuple[str, str]:
    """(git sha, uv.lock hash); 'dev'/'unknown' for source checkouts."""
    import hashlib
    import json
    import subprocess

    repo_root = Path(__file__).resolve().parent.parent
    if getattr(sys, "frozen", False):
        for candidate in (
            Path(sys.executable).parent / "build_info.json",
            Path(sys.executable).parent.parent / "build_info.json",
        ):
            try:
                info = json.loads(candidate.read_text(encoding="utf-8"))
                return str(info.get("git_sha", "unknown")), str(info.get("lock_hash", "unknown"))
            except Exception:
                continue
        return "unknown", "unknown"
    sha = "dev"
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_root),
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        sha = out.decode().strip() or "dev"
    except Exception:
        pass
    lock_hash = "unknown"
    try:
        lock_hash = hashlib.sha256((repo_root / "uv.lock").read_bytes()).hexdigest()[:12]
    except Exception:
        pass
    return sha, lock_hash


def _redact(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<redacted>")
    return text


def _load_config(config: Any | None) -> Any:
    if config is not None:
        return config
    try:
        from curation.config import Config

        return Config.load(None)
    except Exception:
        return None


def _config_path_of(cfg: Any) -> str:
    try:
        source = getattr(cfg, "source_path", None)
        if source is not None:
            return str(source)
    except Exception:
        pass
    try:
        from curation.config import resolve_config_path

        return str(resolve_config_path(None))
    except Exception:
        return ""


def _config_lines(cfg: Any) -> tuple[list[str], list[str]]:
    """Bundle lines for the config facts; also the secrets to scrub."""
    secrets: list[str] = []
    if cfg is None:
        return [], secrets

    def attr(getter: Callable[[], Any]) -> str:
        try:
            return str(getter() or "")
        except Exception:
            return ""

    workspace = attr(lambda: cfg.app.workspace)
    base_url = attr(lambda: cfg.dataverse.base_url)
    collection = attr(lambda: cfg.dataverse.collection)
    token = attr(lambda: cfg.dataverse.api_token).strip()
    if token:
        secrets.append(token)
    env_token = os.environ.get("DATAVERSE_API_TOKEN", "").strip()
    if env_token:
        secrets.append(env_token)

    lines = []
    config_path = _config_path_of(cfg)
    if config_path:
        lines.append(t("help.bundle_config", value=tilde_path(config_path)))
    if workspace:
        lines.append(t("help.bundle_workspace", value=tilde_path(workspace)))
    if base_url:
        lines.append(t("help.bundle_base_url", value=base_url))
    lines.append(t("help.bundle_collection", value=collection or "-"))
    token_state = "help.bundle_token_set" if token else "help.bundle_token_not_set"
    lines.append(t("help.bundle_token", value=t(token_state)))
    return lines, secrets


def _identity_line(identity: dict[str, Any] | None) -> str:
    who = identity if identity is not None else last_identity()
    if not who:
        return t("help.bundle_identity_missing")
    parts = [f"{key}={value}" for key, value in who.items() if value]
    return t("help.bundle_identity", value="; ".join(parts))


#: The bundled optional libraries, by distribution name. Kept local (not imported
#: from ui.settings_dialog) so the bundle builder stays import-light.
_BUNDLE_LIBRARIES = (
    "pyreadstat",
    "netCDF4",
    "h5py",
    "tifffile",
    "Pillow",
    "pypdf",
    "lxml",
    "openpyxl",
    "chardet",
    "piigex",
    "hush-scan",
)


def _installed_size(dist_name: str) -> int | None:
    """Sum the RECORD sizes of one distribution (None when it can't be told)."""
    try:
        import importlib.metadata

        files = importlib.metadata.files(dist_name)
    except Exception:
        return None
    total = 0
    for entry in files or []:
        try:
            path = Path(entry.locate())
        except Exception:
            continue
        try:
            if path.is_file():
                total += path.stat().st_size
        except Exception:
            continue
    return total or None


def _human_size(size: int) -> str:
    from ui.widgets import human_size

    return human_size(size)


def _libraries_line() -> str:
    """One line naming every bundled library, its version and its size."""
    import importlib.metadata

    parts: list[str] = []
    for name in _BUNDLE_LIBRARIES:
        try:
            version: str | None = str(importlib.metadata.version(name))
        except Exception:
            version = None
        if version is None:
            parts.append(f"{name} missing")
            continue
        size = _installed_size(name)
        size_text = f" ({_human_size(size)})" if size else ""
        parts.append(f"{name} {version}{size_text}")
    return t("help.bundle_libraries", value=", ".join(parts))


def _tools_line(cfg: Any) -> str:
    """One line naming the external binaries and where they resolved to (or not)."""
    import shutil

    app = getattr(cfg, "app", None)
    parts: list[str] = []
    for key in ("tesseract", "exiftool"):
        configured = str(getattr(app, key, "") or "").strip()
        found = ""
        if configured and Path(configured).is_file():
            found = configured
        else:
            for candidate in (key, f"{key}.exe") if os.name == "nt" else (key,):
                found = shutil.which(candidate) or ""
                if found:
                    break
        parts.append(f"{key}: {found if found else 'not found'}")
    return t("help.bundle_tools", value=", ".join(parts))


def _log_tail_lines(log_tail: int) -> list[str]:
    try:
        import curation.applog as applog

        tail = applog.lines()[-log_tail:]
    except Exception:
        tail = []
    return [t("help.bundle_recent_log", count=len(tail)), *tail]


def build_support_bundle(
    config: Any = None,
    *,
    identity: dict[str, Any] | None = None,
    log_tail: int = _LOG_TAIL,
) -> str:
    """Render the bundle as plain text. Never raises; never contains the token."""
    cfg = _load_config(config)

    lines = [t("help.bundle_header")]
    lines.append(t("help.bundle_version", value=_app_version()))
    lines.append(t("help.bundle_python", value=sys.version.split()[0]))
    lines.append(t("help.bundle_qt", value=_qt_version()))
    lines.append(t("help.bundle_platform", value=_platform_text()))
    frozen = bool(getattr(sys, "frozen", False))
    lines.append(
        t("help.bundle_install", value=t("help.bundle_frozen" if frozen else "help.bundle_source"))
    )
    sha, lock_hash = _provenance()
    lines.append(t("help.bundle_commit", value=sha))
    lines.append(t("help.bundle_lock_hash", value=lock_hash))

    config_lines, secrets = _config_lines(cfg)
    lines.extend(config_lines)
    lines.append(_identity_line(identity))
    lines.append(_libraries_line())
    if cfg is not None:
        lines.append(_tools_line(cfg))
    lines.extend(_log_tail_lines(log_tail))

    return _redact("\n".join(lines), secrets)
