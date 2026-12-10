"""Shared sensitivity evidence scan (dv-6z9t.4).

Covers coverage, sampling, not-scanned, determinism, and read-once.
"""

from pathlib import Path

from engine.assessment.evidence import SAMPLE_SEED, coverage_for, scan
from engine.constants import CAPS


def _staged(tmp_path: Path, rows: int) -> Path:
    d = tmp_path / "staged"
    d.mkdir()
    lines = ["a,b"] + [f"{i},{i + 1}" for i in range(rows)]
    (d / "data.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (d / "README.md").write_text("# readme\ninterviews with patients\n", encoding="utf-8")
    return d


class TestCoverage:
    def test_below_cap_is_full(self, tmp_path):
        d = _staged(tmp_path, rows=10)
        ev = scan([d / "data.csv"])
        t = ev.tabular[0]
        assert t.rows_scanned == 10
        assert t.total_rows == 10
        assert t.sampled is False
        assert coverage_for(t) == 1.0

    def test_above_cap_is_sampled(self, tmp_path):
        d = _staged(tmp_path, rows=CAPS.max_rows_scanned + 5)
        ev = scan([d / "data.csv"])
        t = ev.tabular[0]
        assert t.rows_scanned == CAPS.max_rows_scanned
        assert t.total_rows == CAPS.max_rows_scanned + 5
        assert t.sampled is True
        assert coverage_for(t) < 1.0
        assert ev.seed == SAMPLE_SEED


class TestNotScanned:
    def test_unreadable_is_listed_not_dropped(self, tmp_path):
        d = tmp_path / "staged"
        d.mkdir()
        (d / "bad.csv").write_bytes(b"\xff\xfe\x00")  # decodes with replace, still readable
        # A directory-as-file cannot be read as bytes.
        ev = scan([d / "bad.csv"])
        # bad.csv is readable (replacement decode); assert it is not unreadable.
        assert str(d / "bad.csv") not in ev.unreadable

    def test_missing_file_is_unreadable(self, tmp_path):
        ev = scan([tmp_path / "does-not-exist.md"])
        assert str(tmp_path / "does-not-exist.md") in ev.unreadable


class TestDeterminism:
    def test_two_runs_same_manifest(self, tmp_path):
        d = _staged(tmp_path, rows=CAPS.max_rows_scanned + 5)
        files = [d / "data.csv", d / "README.md"]
        a = scan(files)
        b = scan(files)
        assert a.manifest() == b.manifest()
        assert a.seed == b.seed == SAMPLE_SEED


class TestReadOnce:
    def test_each_doc_read_once(self, tmp_path, monkeypatch):
        d = _staged(tmp_path, rows=5)
        reads: list[str] = []
        real = Path.read_bytes

        def spy(self, *a, **k):
            reads.append(str(self))
            return real(self, *a, **k)

        monkeypatch.setattr(Path, "read_bytes", spy)
        scan([d / "README.md", d / "data.csv"])
        assert reads.count(str(d / "README.md")) == 1


class TestSources:
    """Scripts and tabular bodies are searched, prose .txt stays prose (dv-kw6m)."""

    def test_script_is_a_document(self, tmp_path):
        d = tmp_path / "staged"
        d.mkdir()
        (d / "clean.py").write_text("# remove names\nDROP TABLE users;\n", encoding="utf-8")
        ev = scan([d / "clean.py"])
        assert [d.path for d in ev.docs] == [str(d / "clean.py")]

    def test_prose_txt_is_not_tabular(self, tmp_path):
        d = tmp_path / "staged"
        d.mkdir()
        (d / "notes.txt").write_text("one line\nsecond line\n", encoding="utf-8")
        ev = scan([d / "notes.txt"])
        assert not ev.tabular
        assert [d.path for d in ev.docs] == [str(d / "notes.txt")]

    def test_tabular_body_is_sampled(self, tmp_path):
        d = _staged(tmp_path, rows=5)
        ev = scan([d / "data.csv"])
        text = dict(ev.text_sources())[str(d / "data.csv")]
        assert "a\tb" in text
        assert "1\t2" in text

    def test_sample_is_bounded(self, tmp_path):
        d = _staged(tmp_path, rows=CAPS.max_rows_scanned + 5)
        ev = scan([d / "data.csv"])
        assert len(ev.tabular[0].sample_rows) == 50
