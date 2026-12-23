"""The app-log stamp format (dv-beoe).

Every line the app logs is stamped with the local date and time in
``[YYYY-MM-DD | hh:mm:ss]`` form, so a Log page that spans days shows
which day each call happened.
"""

import re

import pytest

import curation.applog as applog

_STAMP_RE = re.compile(r"^\[\d{4}-\d{2}-\d{2} \| \d{2}:\d{2}:\d{2}\] ")


def test_log_stamp_includes_date_and_time() -> None:
    applog.clear()
    try:
        applog.log("a-stamped-marker-line")
        logged = applog.lines()
        assert logged, "applog.lines() came back empty after log()"
        stamp_line = logged[-1]
        assert _STAMP_RE.match(stamp_line), f"unexpected stamp: {stamp_line!r}"
        assert "a-stamped-marker-line" in stamp_line
    finally:
        applog.clear()


def test_log_stamp_is_exactly_date_and_time(monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import datetime

    class _Clock:
        @staticmethod
        def now() -> datetime:
            return datetime(2026, 12, 18, 9, 58, 0)

    monkeypatch.setattr(applog, "datetime", _Clock)
    applog.clear()
    try:
        applog.log("marker")
        assert applog.lines() == ["[2026-12-18 | 09:58:00] marker"]
    finally:
        applog.clear()
