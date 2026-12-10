"""``--doctor``: a Qt-free installation check for the desktop app.

One command answers the questions a support conversation starts with: is
the config readable, is the API token accepted, is the workspace writable,
and can this interpreter import the optional format libraries? Each row is
pass/fail and a failure names what to do next; the API token never appears
in the output.
"""

from __future__ import annotations

import importlib.util
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import requests

from curation.client.http import _get_following_redirects
from curation.config import Config, normalise_base_url

#: The Settings "Extensions" list: (display name, import name).
OPTIONAL_MODULES: tuple[tuple[str, str], ...] = (
    ("pyreadstat", "pyreadstat"),
    ("netCDF4", "netCDF4"),
    ("h5py", "h5py"),
    ("tifffile", "tifffile"),
    ("Pillow", "PIL"),
    ("pypdf", "pypdf"),
    ("lxml", "lxml"),
    ("openpyxl", "openpyxl"),
    ("chardet", "chardet"),
    ("piigex", "piigex"),
    ("hush-scan", "hush"),
)

_IDENTITY_TIMEOUT = 10.0

ResponseProbe = Callable[[str, str, float], requests.Response]
ModuleProbe = Callable[[str], bool]


@dataclass(frozen=True)
class DoctorCheck:
    """One pass/fail row of the doctor checklist."""

    name: str
    ok: bool
    detail: str = ""
    next_step: str = ""


@dataclass
class DoctorReport:
    """The checklist plus the exit-code verdict."""

    checks: list[DoctorCheck] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True when every row passed."""
        return all(check.ok for check in self.checks)

    @property
    def failures(self) -> list[DoctorCheck]:
        """The failed rows, in checklist order."""
        return [check for check in self.checks if not check.ok]

    @property
    def exit_code(self) -> int:
        """0 for a clean checklist, 1 when a named check failed."""
        return 0 if self.ok else 1


# Header-shaped / query-shaped secrets, the same shapes the applog
# redaction targets. Deliberately not the "token = ..." kv pattern: it
# would mangle ordinary copy that merely mentions the word "token".
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(X-Dataverse-key['\":\s=]+)([^\s'\"&]+)", re.IGNORECASE), r"\1***"),
    (re.compile(r"(Authorization['\":\s=]+[Bb]earer\s+)([^\s'\"&]+)", re.IGNORECASE), r"\1***"),
    (re.compile(r"([?&](?:key|token|api_key)=)[^&\s]*", re.IGNORECASE), r"\1***"),
)


def _redact(text: str, secret: str) -> str:
    """Remove a token from any message we might print."""
    if secret and text:
        text = text.replace(secret, "***")
    # Defence in depth: redact header-shaped / query-shaped secrets too.
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _module_available(name: str) -> bool:
    """Whether an import name resolves, without importing the module."""
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _fetch_identity(base_url: str, token: str, timeout: float) -> requests.Response:
    """One authenticated GET to ``/api/users/:me`` with redirect-safe auth.

    A single request, not the client's retry loop: doctor reports the first
    answer instead of waiting through three timeouts on an unreachable host.
    """
    session = requests.Session()
    try:
        return _get_following_redirects(
            session,
            f"{base_url}/api/users/:me",
            params=None,
            headers={"Accept": "application/json", "X-Dataverse-key": token},
            timeout=timeout,
        )
    finally:
        session.close()


def _check_config(cfg: Config, source: Path | None) -> DoctorCheck:
    where = str(source) if source else "built-in defaults"
    return DoctorCheck(
        "Configuration",
        True,
        f"{where} — {cfg.dataverse.base_url}",
    )


def _check_authentication(
    base_url: str,
    token: str,
    probe: ResponseProbe,
) -> DoctorCheck:
    """Classify the one authenticated request into a named failure."""
    if not token:
        return DoctorCheck(
            "Authentication",
            False,
            "no API token is configured",
            "add a token in Settings (or set DATAVERSE_API_TOKEN), then run --doctor again.",
        )
    try:
        response = probe(base_url, token, _IDENTITY_TIMEOUT)
    except requests.Timeout as exc:
        return DoctorCheck(
            "Authentication",
            False,
            _redact(f"the request timed out after {_IDENTITY_TIMEOUT:g}s ({exc})", token),
            f"check that {base_url} is reachable (VPN/proxy), then try again.",
        )
    except (requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
        return DoctorCheck(
            "Authentication",
            False,
            _redact(f"could not reach {base_url} ({exc})", token),
            "check the dataverse URL, VPN/proxy and that the host is online.",
        )
    except requests.RequestException as exc:
        return DoctorCheck(
            "Authentication",
            False,
            _redact(f"request failed ({type(exc).__name__}: {exc})", token),
            "check the dataverse URL and network, then try again.",
        )
    except Exception as exc:
        return DoctorCheck(
            "Authentication",
            False,
            _redact(f"unexpected failure ({type(exc).__name__}: {exc})", token),
            "re-run with a reachable dataverse; report this if it persists.",
        )

    try:
        return _classify_identity_response(response, base_url, token)
    finally:
        close = getattr(response, "close", None)
        if close is not None:
            try:
                close()
            except Exception:
                pass


def _classify_identity_response(
    response: requests.Response, base_url: str, token: str
) -> DoctorCheck:
    """Map the identity response to a pass row or a named failure."""
    status = int(getattr(response, "status_code", 0) or 0)
    if status in (401, 403):
        return DoctorCheck(
            "Authentication",
            False,
            _redact(f"the server refused the API token (HTTP {status})", token),
            "replace the token in Settings with one for this dataverse, then try again.",
        )
    if status == 404:
        return DoctorCheck(
            "Authentication",
            False,
            f"/api/users/:me answered 404 at {base_url}",
            "check that the base URL points at a Dataverse installation.",
        )
    if status >= 500:
        return DoctorCheck(
            "Authentication",
            False,
            f"the server answered HTTP {status}",
            "the dataverse may be down or behind a failing proxy; try again later.",
        )
    if not 200 <= status < 300:
        return DoctorCheck(
            "Authentication",
            False,
            f"the server answered HTTP {status}",
            "check the base URL and token in Settings, then try again.",
        )
    try:
        payload: Any = response.json()
    except ValueError:
        return DoctorCheck(
            "Authentication",
            False,
            _redact(
                f"HTTP {status} was not a Dataverse JSON response "
                f"({getattr(response, 'text', '')[:120]!r})",
                token,
            ),
            "check that the base URL points at a Dataverse installation.",
        )
    if not isinstance(payload, dict) or "data" not in payload:
        return DoctorCheck(
            "Authentication",
            False,
            "the response was JSON but not Dataverse's /api/users/:me shape",
            "check that the base URL points at a Dataverse installation.",
        )
    return DoctorCheck(
        "Authentication",
        True,
        f"token accepted by {base_url}",
    )


def _check_workspace(workspace: Path | None) -> DoctorCheck:
    """Check the workspace exists, is a folder and accepts a write."""
    if not workspace:
        return DoctorCheck(
            "Workspace",
            False,
            "no workspace is configured",
            "choose a workspace folder in Settings.",
        )
    try:
        if not workspace.exists():
            return DoctorCheck(
                "Workspace",
                False,
                f"workspace not found: {workspace}",
                "create the folder or choose another one in Settings.",
            )
        if not workspace.is_dir():
            return DoctorCheck(
                "Workspace",
                False,
                f"workspace is not a folder: {workspace}",
                "choose a folder in Settings.",
            )
        fd, probe_path = tempfile.mkstemp(
            dir=str(workspace), prefix=".docent-doctor-", suffix=".tmp"
        )
        try:
            os.write(fd, b"doctor\n")
        finally:
            os.close(fd)
            try:
                os.unlink(probe_path)
            except OSError:
                pass
    except OSError as exc:
        return DoctorCheck(
            "Workspace",
            False,
            f"workspace is not writable ({exc.__class__.__name__}: {exc})",
            "fix the folder permissions or choose another workspace in Settings.",
        )
    return DoctorCheck("Workspace", True, f"writable: {workspace}")


def _check_libraries(module_available: ModuleProbe) -> DoctorCheck:
    """Every format library the packaged build bundles should resolve."""
    missing = [display for display, module in OPTIONAL_MODULES if not module_available(module)]
    if missing:
        return DoctorCheck(
            "Optional libraries",
            False,
            "missing: " + ", ".join(missing),
            "install the project dependencies (uv sync) or use the packaged build; "
            "affected formats report 'Missing …' until then.",
        )
    return DoctorCheck(
        "Optional libraries",
        True,
        f"all {len(OPTIONAL_MODULES)} available",
    )


def run_doctor(
    config_path: Path | None = None,
    base_url: str | None = None,
    *,
    probe: ResponseProbe = _fetch_identity,
    module_available: ModuleProbe = _module_available,
) -> DoctorReport:
    """Run the checklist; injectable probes keep tests off the network."""
    try:
        cfg = Config.load(config_path)
        if base_url:
            cfg.dataverse.base_url = normalise_base_url(base_url, "--dataverse")
    except ValueError as exc:
        # The checklist contract (docs/reference/cli.md) is one row for
        # each of Configuration, Authentication, Workspace, Optional
        # libraries. Without a loadable config there is no token and no
        # workspace, so those rows fail with their "not configured"
        # detail instead of being skipped.
        return DoctorReport(
            checks=[
                DoctorCheck(
                    "Configuration",
                    False,
                    str(exc),
                    "fix config.json (or pass a valid --config/--dataverse), "
                    "then run --doctor again.",
                ),
                _check_authentication("", "", probe),
                _check_workspace(None),
                _check_libraries(module_available),
            ]
        )

    token = cfg.dataverse.api_token
    checks = [
        _check_config(cfg, cfg.source_path),
        _check_authentication(cfg.dataverse.base_url, token, probe),
        _check_workspace(Path(cfg.app.workspace)),
        _check_libraries(module_available),
    ]
    # Defence in depth: no row may carry the token even if a future detail
    # starts quoting a request or an exception message.
    return DoctorReport(
        checks=[
            DoctorCheck(
                check.name,
                check.ok,
                _redact(check.detail, token),
                _redact(check.next_step, token),
            )
            for check in checks
        ]
    )


def format_report(report: DoctorReport) -> str:
    """Render the checklist as plain text for a terminal."""
    lines = ["Dataverse Docent doctor", ""]
    for check in report.checks:
        lines.append(f"[{'PASS' if check.ok else 'FAIL'}] {check.name}")
        if check.detail:
            lines.append(f"       {check.detail}")
        if not check.ok and check.next_step:
            lines.append(f"       next: {check.next_step}")
    lines.append("")
    if report.ok:
        lines.append("All checks passed.")
    else:
        count = len(report.failures)
        lines.append(f"{count} check{'s' if count != 1 else ''} failed.")
    return "\n".join(lines)
