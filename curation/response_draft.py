"""Assemble the depositor response draft from rule findings + file checks.

Pure functions (no Qt / I/O): the Response pane calls `build_response` after
every metadata load / check run, and `render_response` whenever the curator
toggles findings in/out. Placeholders supported in every template:

  {field} {rule_label} {value} {message} {path} {check_id}
  {remediation} {readme_sections}
  {dataset_title} {persistent_id}
"""

from __future__ import annotations

from typing import Any

try:
    from curation.storage import finding_key as _finding_key
except Exception:  # pragma: no cover - storage is stdlib-only
    import hashlib

    def _finding_key(check_id: str, path: str = "", message: str = "") -> str:
        normalized = " ".join(str(message or "").split())
        raw = "\x1f".join([str(check_id or ""), str(path or ""), normalized])
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _fmt(template: str, ctx: dict[str, Any]) -> str:
    try:
        return str(template or "").format_map(_SafeDict(ctx))
    except Exception:
        return str(template or "")


class _SafeDict(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _is_skipped(result: Any) -> bool:
    try:
        return bool((getattr(result, "details", None) or {}).get("skipped"))
    except Exception:
        try:
            return bool((result.get("details") or {}).get("skipped"))
        except Exception:
            return False


def collect_metadata_sections(
    ruleset: dict[str, Any],
    completeness: list[dict[str, Any]],
    dataset_title: str = "",
    persistent_id: str = "",
    dispositions: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """One section per incomplete, non-pending rule finding.

    ``dispositions`` maps storage.finding_key -> {disposition, note};
    sections carry their ``finding_key`` plus the recorded ``disposition``,
    and a "wontfix" finding ships with ``included=False`` so it stays out
    of the generated letter until the curator re-includes it by hand.
    """
    sections: list[dict[str, Any]] = []
    for r in completeness or []:
        try:
            if not isinstance(r, dict):
                continue
            # Synthesized "skipped" rows (unchecked rules) carry no verdict.
            if r.get("status") == "skipped":
                continue
            if r.get("status") == "complete" or r.get("pending"):
                continue
            label = str(r.get("field") or r.get("rule_id") or "Item")
            template = str(r.get("response_template") or "")
            if not template:
                template = "Please address {field}: current value is '{value}'."
            ctx = {
                "field": label,
                "rule_label": label,
                "value": str(r.get("value") or "—"),
                "message": str(r.get("value") or "—"),
                "dataset_title": dataset_title,
                "persistent_id": persistent_id,
            }
            rule_id = str(r.get("rule_id") or label)
            requirement = str(r.get("requirement") or "")
            default_message = _fmt(template, ctx)
            fkey = _finding_key(rule_id, "", requirement or label)
            token = ""
            try:
                token = str((dispositions or {}).get(fkey, {}).get("disposition") or "")
            except Exception:
                token = ""
            sections.append(
                {
                    "id": rule_id,
                    "kind": "metadata",
                    "label": label,
                    "field": label,
                    "level": str(r.get("level") or "required"),
                    "requirement": requirement,
                    "message": default_message,
                    "template": template,
                    "default_message": default_message,
                    "finding_key": fkey,
                    "disposition": token,
                    "included": token != "wontfix",
                }
            )
        except Exception:
            continue
    return sections


def collect_filecheck_sections(  # noqa: C901 - grandfathered; complexity burns down as dv-hcg decomposition lands
    ruleset: dict[str, Any], report: Any, dispositions: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """One section per failed warning/error file or dataset check.

    ``dispositions`` works as in collect_metadata_sections: sections carry
    ``finding_key`` + ``disposition`` and "wontfix" ships unincluded.
    """
    sections: list[dict[str, Any]] = []
    if report is None:
        return sections
    templates = {}
    try:
        templates = dict((ruleset or {}).get("filecheck_templates") or {})
    except Exception:
        templates = {}
    fallback = str(templates.get("*") or "{check_id}: {message}")

    def _one(
        check_id: str, level: str, message: str, path: str, details: dict[str, Any] | None = None
    ) -> None:
        template = str(templates.get(check_id) or fallback)
        try:
            from engine.checks.guidance import for_check

            remediation = for_check(check_id)[1]
        except Exception:
            remediation = ""
        # {readme_sections} (dv-81q): the README depth check lists exactly
        # which standard sections are missing; empty for every other check.
        readme_missing = ""
        try:
            missing = (details or {}).get("missing")
            if isinstance(missing, list):
                readme_missing = ", ".join(str(m) for m in missing if str(m).strip())
        except Exception:
            readme_missing = ""
        ctx = {
            "check_id": check_id,
            "message": message,
            "path": path or "dataset",
            "remediation": remediation,
            "readme_sections": readme_missing,
        }
        rendered = _fmt(template, ctx)
        if "{path}" not in template and path:
            rendered = (
                f"{rendered} (file: {path})" if not rendered.endswith(f"({path})") else rendered
            )
        fkey = _finding_key(check_id, path, message)
        token = ""
        try:
            token = str((dispositions or {}).get(fkey, {}).get("disposition") or "")
        except Exception:
            token = ""
        sections.append(
            {
                "id": f"filecheck:{check_id}:{path}",
                "kind": "filecheck",
                "label": f"{check_id} — {path or 'dataset'}",
                "field": path or "dataset",
                "level": "error" if level == "error" else "warning",
                "requirement": f"Automated check {check_id} ({level})",
                "message": rendered,
                "template": template,
                "default_message": rendered,
                "finding_key": fkey,
                "disposition": token,
                "included": token != "wontfix",
            }
        )

    try:
        for c in list(getattr(report, "dataset_checks", None) or []):
            try:
                if getattr(c, "passed", True) or _is_skipped(c):
                    continue
                if str(getattr(c, "level", "")) not in ("warning", "error"):
                    continue
                _one(str(c.check_id), str(c.level), str(c.message), "", getattr(c, "details", None))
            except Exception:
                continue
        for f in list(getattr(report, "files", None) or []):
            try:
                path = str(getattr(f, "path", "") or "")
                for c in list(getattr(f, "checks", None) or []):
                    try:
                        if getattr(c, "passed", True) or _is_skipped(c):
                            continue
                        if str(getattr(c, "level", "")) not in ("warning", "error"):
                            continue
                        _one(str(c.check_id), str(c.level), str(c.message), path)
                    except Exception:
                        continue
            except Exception:
                continue
    except Exception:
        pass
    return sections


def _severity_tag(level: str) -> str:
    """Human severity label for a section level ('' when not a warning)."""
    lowered = str(level or "").lower()
    if lowered == "error":
        return "Error"
    if lowered == "warning":
        return "Warning"
    if lowered == "required":
        return "Required"
    if lowered in ("optional", "recommended"):
        return "Recommended"
    return ""


def order_sections(sections: list[dict[str, Any]], order: list[str]) -> list[dict[str, Any]]:
    """Reorder sections by a list of ids; unknown ids keep their original order.

    A missing/empty ``order`` is a no-op, so a dataset saved before the
    composer existed keeps the order the rules produced.
    """
    if not order:
        return list(sections)
    index: dict[str, int] = {}
    for i, section in enumerate(sections):
        index.setdefault(str(section.get("id")), i)
    ordered: list[dict[str, Any]] = []
    used: set[str] = set()
    for sid in order:
        key = str(sid)
        if key in index and key not in used:
            ordered.append(sections[index[key]])
            used.add(key)
    for section in sections:
        key = str(section.get("id"))
        if key not in used:
            ordered.append(section)
            used.add(key)
    return ordered


def render_parts(
    ruleset: dict[str, Any], dataset_title: str = "", persistent_id: str = ""
) -> tuple[str, str]:
    """Return the letter's opening and closing text, placeholders resolved.

    The composer edits the header and footer as their own fields, so the
    caller needs the two parts separately from the rendered markdown.
    """
    try:
        ctx = {"dataset_title": dataset_title, "persistent_id": persistent_id}
        header = _fmt(str((ruleset or {}).get("response_header") or ""), ctx)
        footer = _fmt(str((ruleset or {}).get("response_footer") or ""), ctx)
        return header, footer
    except Exception:
        return "", ""


def _kind_label(kind: str) -> str:
    """Human kind word for a section header (the chip's text in the letter)."""
    return "file check" if str(kind) == "filecheck" else "metadata"


def render_response(
    ruleset: dict[str, Any],
    sections: list[dict[str, Any]],
    dataset_title: str = "",
    persistent_id: str = "",
    *,
    header: str | None = None,
    footer: str | None = None,
) -> str:
    """Markdown draft from header + included sections + footer.

    Every included item opens with its severity, its kind and its field
    (e.g. ``**Warning:** File check · a.csv``) so the chips the letter shows
    travel with the copied text - they are part of the response, not
    decoration (dv-u24z). File-check severities come from the run, metadata
    severities from the active ruleset.

    ``header`` / ``footer`` override the ruleset templates: the composer
    keeps the curator's edited opening and closing text, and the export
    must follow it. ``None`` means "use the template".
    """
    default_header, default_footer = render_parts(ruleset, dataset_title, persistent_id)
    if header is None:
        header = default_header
    if footer is None:
        footer = default_footer
    lines: list[str] = []
    if header.strip():
        lines += [header.strip(), ""]
    included = [s for s in (sections or []) if isinstance(s, dict) and s.get("included")]
    if not included:
        lines += ["No outstanding items — the dataset looks ready for the next step.", ""]
    else:
        for i, s in enumerate(included, 1):
            try:
                msg = str(s.get("message") or "").strip()
                tag = _severity_tag(str(s.get("level") or ""))
                kind = _kind_label(str(s.get("kind") or ""))
                field = str(s.get("field") or s.get("label") or "").strip()
                chip_line = " · ".join(part for part in (kind, field) if part)
                if tag and chip_line:
                    lines.append(f"{i}. **{tag}:** {chip_line} — {msg}")
                elif tag:
                    lines.append(f"{i}. **{tag}:** {msg}")
                elif chip_line:
                    lines.append(f"{i}. {chip_line} — {msg}")
                else:
                    lines.append(f"{i}. {msg}")
            except Exception:
                continue
        lines.append("")
    if footer.strip():
        lines += [footer.strip(), ""]
    return "\n".join(lines).strip() + "\n"


def build_response(
    ruleset: dict[str, Any],
    completeness: list[dict[str, Any]] | None,
    report: Any = None,
    dataset_title: str = "",
    persistent_id: str = "",
    dispositions: dict[str, Any] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Assemble sections + rendered markdown. Never raises."""
    try:
        sections = collect_metadata_sections(
            ruleset or {},
            completeness or [],
            dataset_title,
            persistent_id,
            dispositions=dispositions,
        )
        sections += collect_filecheck_sections(ruleset or {}, report, dispositions=dispositions)
        return render_response(ruleset or {}, sections, dataset_title, persistent_id), sections
    except Exception:
        return "", []
