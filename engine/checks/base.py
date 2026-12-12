"""Base abstractions for format checks.

Checks are pure functions of local files - no network I/O. Each Check
returns one or more CheckResult objects, aggregated into a DatasetReport by
engine.report. See docs/reference/report-contract.md for the JSON contract.
"""

from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

# Marker substituted for raw sampled values (PII matches, secrets) so a
# report never embeds the values it warns about. Matches the masking
# convention in curation.applog / curation.doctor ("***"); the matched
# value's length is kept in a sibling "length" field so the finding stays
# interpretable. See docs/reference/report-contract.md.
REDACTED = "***"


def _redact_entry(entry: Any, raw_key: str) -> Any:
    """One samples/findings entry with its raw value replaced by REDACTED."""
    if not isinstance(entry, dict) or raw_key not in entry:
        return entry
    out = dict(entry)
    raw = out[raw_key]
    out[raw_key] = REDACTED
    if "length" not in out and isinstance(raw, str) and raw != REDACTED:
        out["length"] = len(raw)
    return out


def redact_sensitive_details(details: dict[str, Any]) -> dict[str, Any]:
    """Return ``details`` with raw PII/secret sampled values redacted.

    Only the two value-bearing shapes are touched: PII ``samples`` entries
    (``{"type", "value"}`` from the PII checks) and secret-scan ``findings``
    entries (``{"rule_id", ..., "secret"}``). Everything else — counts,
    types, locations, lengths — is preserved so verdicts and labels are
    unchanged. Returns the input unchanged when nothing needs redacting.
    """

    def _needs(entries: Any, raw_key: str) -> bool:
        return isinstance(entries, list) and any(
            isinstance(item, dict) and item.get(raw_key) not in (None, REDACTED) for item in entries
        )

    samples = details.get("samples")
    findings = details.get("findings")
    if not _needs(samples, "value") and not _needs(findings, "secret"):
        return details
    out = dict(details)
    if _needs(samples, "value") and isinstance(samples, list):
        out["samples"] = [_redact_entry(item, "value") for item in samples]
    if _needs(findings, "secret") and isinstance(findings, list):
        # An entry already redacted at its construction site (with a
        # length) needs no work; _redact_entry is a no-op for it.
        out["findings"] = [_redact_entry(item, "secret") for item in findings]
    return out


@dataclass
class CheckResult:
    check_id: str
    level: str
    passed: bool
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    # Optional bespoke guidance (dv-lfn): checks may carry their own
    # "why it matters / how to fix" text; otherwise the shared registry
    # in engine.checks.guidance supplies it at render time.
    rationale: str = ""
    remediation: str = ""
    # Assessment fields (dv-6z9t.6): optional, omitted from JSON when None so
    # old reports keep parsing. ``score``/``basis`` are 0-100 integers;
    # ``band`` is one of likely-no | maybe | likely-yes | not-scanned.
    score: int | None = None
    band: str | None = None
    basis: int | None = None

    def __post_init__(self) -> None:
        # Safety net: a CheckResult must never hold raw PII/secret sampled
        # values, however it was built — a check under construction, or a
        # legacy cached report loaded via from_dict (which constructs
        # through here). The producing checks redact at their construction
        # sites; this keeps JSON, Markdown and UI detail renderings (which
        # read ``details`` directly) clean for every other path too.
        if isinstance(self.details, dict):
            self.details = redact_sensitive_details(self.details)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "check_id": self.check_id,
            "level": self.level,
            "passed": self.passed,
            "message": self.message,
            "details": self.details,
        }
        if self.rationale:
            out["rationale"] = self.rationale
        if self.remediation:
            out["remediation"] = self.remediation
        if self.score is not None:
            out["score"] = self.score
        if self.band is not None:
            out["band"] = self.band
        if self.basis is not None:
            out["basis"] = self.basis
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CheckResult":
        """Strict parse: raises ValueError on corrupt/foreign payloads."""
        if not isinstance(data, dict):
            raise ValueError(f"CheckResult must be an object, got {type(data).__name__}")
        try:
            check_id = str(data["check_id"])
            level = str(data["level"])
            passed = bool(data["passed"])
            message = str(data["message"])
        except KeyError as exc:
            raise ValueError(f"CheckResult missing required field {exc}") from exc
        details = data.get("details", {})
        if not isinstance(details, dict):
            raise ValueError("CheckResult.details must be an object")
        score = data.get("score")
        basis = data.get("basis")
        band = data.get("band")
        return cls(
            check_id=check_id,
            level=level,
            passed=passed,
            message=message,
            details=details,
            rationale=str(data.get("rationale", "") or ""),
            remediation=str(data.get("remediation", "") or ""),
            score=int(score) if score is not None else None,
            band=str(band) if band is not None else None,
            basis=int(basis) if basis is not None else None,
        )


class Check:
    check_id: str = "base.check"
    # Checks declare a literal set; the base default is the empty frozenset,
    # so the annotation must admit both (AbstractSet, not `set`). All checks
    # are class-level (ClassVar) — instances carry no extension state.
    #
    # ``extensions`` answers *which files a check reads*. ``scope`` answers
    # *what its findings are about*: "dataset" (the dataset or its inventory
    # as a whole — reported once under ``dataset_checks``) or "file" (one
    # file's contents — reported in that file's ``checks``). The two are
    # independent: a cross-file check can read .csv and still be
    # dataset-scoped. There is deliberately no default here — the registry
    # refuses a check that does not declare one (dv-p1d), so a new check
    # cannot inherit an accidental answer.
    extensions: ClassVar[AbstractSet[str]] = frozenset()
    scope: ClassVar[str]

    def run(self, files: list[Path]) -> list[CheckResult]:
        raise NotImplementedError

    def run_dataset(
        self, files: list[Path], context: dict[str, Any] | None = None
    ) -> list[CheckResult]:
        """Dataset-level entry point.

        ``context`` carries optional dataset metadata the runner knows
        (currently ``inventory`` and ``metadata``). Checks that only need
        the file list inherit this default and ignore it.
        """
        return self.run(files)
