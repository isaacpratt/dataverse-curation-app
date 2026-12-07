"""Tests for ``--doctor``: named failures, redaction and exit codes."""

import json
import tempfile
from pathlib import Path

import pytest
import requests

from curation import doctor


def _config(tmp_path: Path, token: str = "doctor-token", workspace: Path | None = None) -> Path:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "dataverse": {
                    "base_url": "https://example.org",
                    "api_token": token,
                },
                "app": {"workspace": str(workspace or tmp_path)},
            }
        ),
        encoding="utf-8",
    )
    return path


def _response(status: int, payload: object) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(payload).encode("utf-8")
    response._content_consumed = True
    response.headers["Content-Type"] = "application/json"
    return response


def _all_modules(_name: str) -> bool:
    return True


def _by_name(report: doctor.DoctorReport, name: str) -> doctor.DoctorCheck:
    return next(check for check in report.checks if check.name == name)


def test_valid_config_passes(tmp_path):
    path = _config(tmp_path)
    report = doctor.run_doctor(
        path,
        probe=lambda *_args: _response(200, {"status": "OK", "data": {"id": 1}}),
        module_available=_all_modules,
    )
    assert report.ok
    assert report.exit_code == 0
    assert "[PASS] Configuration" in doctor.format_report(report)


def test_bad_token_is_a_named_failure(tmp_path):
    path = _config(tmp_path)
    report = doctor.run_doctor(
        path,
        probe=lambda *_args: _response(401, {"status": "ERROR"}),
        module_available=_all_modules,
    )
    auth = _by_name(report, "Authentication")
    assert not report.ok
    assert report.exit_code == 1
    assert not auth.ok
    assert "HTTP 401" in auth.detail
    assert "token" in auth.detail.lower()
    assert "Settings" in auth.next_step


def test_unreachable_host_is_a_named_failure(tmp_path):
    path = _config(tmp_path)

    def _unreachable(*_args):
        raise requests.ConnectionError("connection refused")

    report = doctor.run_doctor(path, probe=_unreachable, module_available=_all_modules)
    auth = _by_name(report, "Authentication")
    assert not auth.ok
    assert "could not reach https://example.org" in auth.detail
    assert "VPN" in auth.next_step


def test_missing_workspace_fails(tmp_path):
    path = _config(tmp_path, workspace=tmp_path / "missing")
    report = doctor.run_doctor(
        path,
        probe=lambda *_args: _response(200, {"status": "OK", "data": {}}),
        module_available=_all_modules,
    )
    workspace = _by_name(report, "Workspace")
    assert not workspace.ok
    assert "not found" in workspace.detail
    assert "Settings" in workspace.next_step


def test_read_only_workspace_fails(monkeypatch, tmp_path):
    path = _config(tmp_path)

    def _no_write(*_args, **_kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(tempfile, "mkstemp", _no_write)
    report = doctor.run_doctor(
        path,
        probe=lambda *_args: _response(200, {"status": "OK", "data": {}}),
        module_available=_all_modules,
    )
    workspace = _by_name(report, "Workspace")
    assert not workspace.ok
    assert "not writable" in workspace.detail


def test_missing_optional_library_reports(tmp_path):
    path = _config(tmp_path)
    report = doctor.run_doctor(
        path,
        probe=lambda *_args: _response(200, {"status": "OK", "data": {}}),
        module_available=lambda name: name != "pyreadstat",
    )
    libraries = _by_name(report, "Optional libraries")
    assert not libraries.ok
    assert "pyreadstat" in libraries.detail
    assert "uv sync" in libraries.next_step


def test_token_never_appears_in_output(tmp_path):
    token = "super-secret-token"
    path = _config(tmp_path, token=token)

    def _leaky(*_args):
        raise requests.ConnectionError(f"failed with {token}")

    report = doctor.run_doctor(path, probe=_leaky, module_available=_all_modules)
    text = doctor.format_report(report)
    assert token not in text
    assert "***" in text


def test_unreadable_config_reports(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    report = doctor.run_doctor(path, module_available=_all_modules)
    config = _by_name(report, "Configuration")
    assert not config.ok
    assert "config unreadable" in config.detail
    # The checklist contract: one row for each of Configuration,
    # Authentication, Workspace and Optional libraries.
    assert [check.name for check in report.checks] == [
        "Configuration",
        "Authentication",
        "Workspace",
        "Optional libraries",
    ]
    auth = _by_name(report, "Authentication")
    assert not auth.ok
    assert "no API token is configured" in auth.detail
    workspace = _by_name(report, "Workspace")
    assert not workspace.ok
    assert "no workspace is configured" in workspace.detail
    assert report.exit_code == 1


def test_header_shaped_secrets_are_redacted(tmp_path):
    token = "super-secret-token"
    path = _config(tmp_path)

    def _leaky(*_args):
        raise requests.ConnectionError(
            f"GET https://example.org/api/users/me?X-Dataverse-key: {token} "
            f"Authorization: Bearer {token}"
        )

    report = doctor.run_doctor(path, probe=_leaky, module_available=_all_modules)
    text = doctor.format_report(report)
    assert token not in text
    assert "***" in text


def test_main_doctor_returns_report_exit_code(monkeypatch, capsys, tmp_path):
    import main

    report = doctor.DoctorReport(checks=[doctor.DoctorCheck("Configuration", True, "ok")])
    calls = []

    def _fake_run(config_path, base_url):
        calls.append((config_path, base_url))
        return report

    monkeypatch.setattr(doctor, "run_doctor", _fake_run)
    assert main.main(["--doctor", "--config", str(tmp_path / "config.json")]) == 0
    assert calls == [(tmp_path / "config.json", None)]
    assert "[PASS] Configuration" in capsys.readouterr().out

    report.checks = [doctor.DoctorCheck("Workspace", False, "missing")]
    assert main.main(["--doctor"]) == 1


@pytest.mark.parametrize(
    ("status", "fragment"),
    [(404, "404"), (500, "500"), (302, "302")],
)
def test_unexpected_http_status_is_named(tmp_path, status, fragment):
    path = _config(tmp_path)
    response = _response(status, {"status": "ERROR"})
    if status == 302:
        response.headers["Location"] = "https://example.org/login"
    report = doctor.run_doctor(path, probe=lambda *_args: response, module_available=_all_modules)
    auth = _by_name(report, "Authentication")
    assert not auth.ok
    assert fragment in auth.detail
