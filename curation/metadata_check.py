"""Metadata completeness checking against configurable requirement profiles.

Profiles:
- McMaster (default): derived from the McMaster Curation Log +
  Depositor Checklist (source PDFs retired 2026-10-07; the rules are
  maintained in code). Mandatory fields are marked ★ Required.
- Minimal: only the Dataverse core mandatory fields.

Each result: {field, requirement, value, status}
"""

import json as _json
import re
from pathlib import Path
from typing import Any

PROFILES: dict[str, dict[str, Any]] = {
    "McMaster": {
        "label": "McMaster — Curation Log + Depositor Checklist",
        "description": "Rules from the McMaster Curation Log and Depositor Checklist (McMaster Dataverse)",
        "ruleset": "mcmaster-default",
    },
    "Minimal": {
        "label": "Minimal — Dataverse core",
        "description": "Only Dataverse core mandatory fields (Title, Author, Contact, Description, Subject)",
        "ruleset": "minimal",
    },
}


DEFAULT_PROFILE = "McMaster"


PROFILE_TO_RULESET = {"McMaster": "mcmaster-default", "Minimal": "minimal"}


_FILE_NAME = "requirements_profiles.json"


def profiles_path() -> Path:
    """Canonical location of the editable requirement profiles.

    One policy for every user-editable file, so the checker, the
    Requirements dialog and the ruleset loader always agree: installed
    builds keep it under the per-user app data folder (an update replaces
    the install folder, an uninstall deletes it), portable builds beside
    the exe, dev runs in the working directory. See
    `config.resolve_user_file`.
    """
    import curation.config as config

    return config.resolve_user_file(_FILE_NAME)


_V2_PROFILE_KEYS: set[str] = set()


def _register_rulesets_in_profiles() -> None:
    try:
        from curation import review_rules as _rr

        pool = _rr.load_rulesets()
        for _key, _rs in pool.items():
            if _key in ("mcmaster-default", "minimal"):
                continue
            PROFILES[_key] = {
                "label": str(_rs.get("label") or _key),
                "description": str(_rs.get("description") or ""),
                "ruleset": _key,
            }
            _V2_PROFILE_KEYS.add(_key)
        # Drop customs that no longer exist (deleted in Review configuration).
        for _stale in [k for k in _V2_PROFILE_KEYS if k not in pool]:
            PROFILES.pop(_stale, None)
            _V2_PROFILE_KEYS.discard(_stale)
    except Exception:
        pass


try:
    _profiles_path = profiles_path()
    if _profiles_path.exists():
        _loaded = _json.loads(_profiles_path.read_text(encoding="utf-8"))
        if (
            isinstance(_loaded, dict)
            and _loaded.get("version") == 2
            and isinstance(_loaded.get("rulesets"), dict)
        ):
            pass  # v2 file: profiles come from review_rules (see below)
        elif isinstance(_loaded, dict):
            for k, v in _loaded.items():
                if k in ("version", "rulesets"):
                    continue
                if not isinstance(k, str) or not isinstance(v, dict):
                    # Skip malformed entries without mutating built-ins.
                    continue
                if k not in PROFILES:
                    PROFILES[k] = dict(v)
                else:
                    PROFILES[k] = {**PROFILES[k], **v}
        elif _loaded is not None:
            raise ValueError("profiles JSON must be an object")
except Exception as exc:
    try:
        from curation.applog import get_app_log

        get_app_log().error(f"requirements profiles unreadable ({exc}) — using built-ins")
    except Exception:
        pass


_register_rulesets_in_profiles()


ORCID_RE = re.compile(r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$")


def _fields_for_block(metadata_blocks: dict[str, Any], block_name: str) -> list[dict[str, Any]]:
    block = metadata_blocks.get(block_name, {})
    fields: list[dict[str, Any]] = block.get("fields", []) if isinstance(block, dict) else []
    return fields


def _field(metadata_blocks: dict[str, Any], block_name: str, type_name: str) -> Any:
    for field in _fields_for_block(metadata_blocks, block_name):
        if field.get("typeName") == type_name:
            return field.get("value")
    return None


def _nonempty(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                if any(
                    _nonempty(v.get("value") if isinstance(v, dict) else v) for v in item.values()
                ):
                    return True
            elif _nonempty(item):
                return True
        return False
    if isinstance(value, dict):
        return any(_nonempty(v.get("value") if isinstance(v, dict) else v) for v in value.values())
    return True


def _display_value(value: Any, max_len: int = 120) -> str:  # noqa: C901 - grandfathered; complexity burns down as dv-hcg decomposition lands
    if value is None:
        return "—"
    if isinstance(value, str):
        s = value.strip()
        return (s[:max_len] + "…") if len(s) > max_len else s or "—"
    if isinstance(value, list):
        # Special handling for known compound types
        # dsDescription: list of {dsDescriptionValue: {value: "req"}}
        if value and isinstance(value[0], dict) and "dsDescriptionValue" in value[0]:
            vals = []
            for item in value[:3]:
                v = (
                    item.get("dsDescriptionValue", {}).get("value", "")
                    if isinstance(item.get("dsDescriptionValue"), dict)
                    else ""
                )
                if v:
                    vals.append(str(v))
            s = "; ".join(vals)
            if len(value) > 3:
                s += f" (+{len(value) - 3} more)"
            return s[:max_len] or "—"
        parts = []
        for item in value[:3]:
            if isinstance(item, dict):
                # Try known subfields in priority order
                for k in (
                    "value",
                    "datasetContactName",
                    "authorName",
                    "publicationCitation",
                    "title",
                    "subject",
                ):
                    v = item.get(k)
                    if isinstance(v, dict) and "value" in v:
                        parts.append(str(v["value"]))
                        break
                    elif isinstance(v, str) and v.strip():
                        parts.append(v.strip())
                        break
                else:
                    # Fallback: join primitive sub-values
                    sub_vals = []
                    for _kk, vv in item.items():
                        if isinstance(vv, dict) and vv.get("value"):
                            sub_vals.append(str(vv["value"]))
                        elif isinstance(vv, str) and vv.strip():
                            sub_vals.append(vv.strip())
                    if sub_vals:
                        parts.append("; ".join(sub_vals))
            elif isinstance(item, str):
                parts.append(item)
        s = "; ".join(parts)
        if len(value) > 3:
            s += f" (+{len(value) - 3} more)"
        return s[:max_len] or "—"
    if isinstance(value, dict):
        if "value" in value:
            return _display_value(value["value"], max_len)
        # license object: {name, uri}
        if "name" in value:
            return str(value["name"])[:max_len]
        return str(value)[:max_len]
    return str(value)[:max_len]


def check_metadata_completeness(
    metadata: dict[str, Any],
    profile: str = DEFAULT_PROFILE,
    inventory: list[dict[str, Any]] | None = None,
    staged_dir: Any = None,
    title: str | None = None,
) -> list[dict[str, Any]]:
    """Deterministic completeness check for the chosen profile/ruleset.

    Profiles `McMaster`/`Minimal` and any custom v2 ruleset key all evaluate
    through the programmatic rule engine, so the Review-configuration page
    controls the rows; unknown keys fall back to the default ruleset. The
    legacy hard-coded evaluators are gone, so the checklist has one
    implementation.

    Returns the legacy `{field, requirement, value, status}` contract.
    Callers that need rule ids or unchecked rows use `check_with_ruleset`.
    """
    from curation import review_rules as _rr

    pool = _rr.load_rulesets()
    key = PROFILE_TO_RULESET.get(profile, profile)
    ruleset = _rr.get_ruleset(key, pool)
    evaluated = _rr.evaluate_ruleset(metadata or {}, ruleset, inventory, staged_dir, title=title)
    return [
        {
            "field": r["field"],
            "requirement": r["requirement"],
            "value": r.get("value", "—"),
            "status": r["status"],
        }
        for r in evaluated
    ]


def check_with_ruleset(
    metadata: dict[str, Any],
    ruleset_key: str = "mcmaster-default",
    inventory: list[dict[str, Any]] | None = None,
    staged_dir: Any = None,
    rulesets: dict[str, Any] | None = None,
    include_unchecked: bool = False,
    title: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Full rule evaluation (keeps rule_id/level/pending for the Response pane)."""
    import curation.review_rules as _rr

    pool = rulesets if isinstance(rulesets, dict) else _rr.load_rulesets()
    # get_ruleset resolves legacy profile names ("McMaster"/"Minimal") and
    # falls back to the default for unknown keys.
    ruleset = _rr.get_ruleset(ruleset_key, pool)
    return _rr.evaluate_ruleset(
        metadata or {},
        ruleset,
        inventory,
        staged_dir,
        include_unchecked=include_unchecked,
        title=title,
    ), ruleset


def refresh_profiles_from_rulesets() -> None:
    """Re-list custom rulesets in PROFILES (call after saving rules)."""
    try:
        _register_rulesets_in_profiles()
    except Exception:
        pass
