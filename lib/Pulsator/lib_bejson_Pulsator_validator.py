"""
Library:         lib_bejson_Pulsator_validator.py
Family:          Pulsator
Module Purpose:  Structural and domain-invariant validation for Pulsator 105SF bus and 105a killswitch files.
Format_Scope:    105SF | 105a
Version:         1.0.0
Release_Version: 320
Date:            2026-12-15
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   063602e0-1d53-4cff-8ca1-3cbee27eaa41
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

from lib_bejson_Pulsator_schemas import (
    BUS_ENTITIES,
    CHANNEL_STATUSES,
    HEARTBEAT_OUTCOMES,
    KILLSWITCH_MODES,
    KILLSWITCH_RECORD_TYPE,
    SESSION_STATES,
    SIGNAL_STATUSES,
    TASK_STATUSES,
    resolve_core_dir,
)

VERSION = "2.3.1"


def _import_core_and_validator():
    core_dir = resolve_core_dir()
    if str(core_dir) not in sys.path:
        sys.path.insert(0, str(core_dir))
    import lib_bejson_Core_bejson_core as core  # type: ignore
    import lib_bejson_Core_bejson_validator as validator  # type: ignore

    return core, validator


def _extract_validation_errors(res: Any) -> List[str]:
    """Normalize Core validate_bejson / validate_sf_document return shapes into error strings."""
    if hasattr(res, "valid"):
        if bool(getattr(res, "valid")):
            return []
        errs = getattr(res, "errors", None) or [str(res)]
        return [str(x) for x in errs]
    if res is True or res == 0:
        return []
    if isinstance(res, tuple):
        ok = bool(res[0])
        if ok:
            return []
        rest = res[1] if len(res) > 1 else "validation_failed"
        if isinstance(rest, list):
            return [str(x) for x in rest]
        return [str(rest)]
    if isinstance(res, dict):
        if res.get("valid") is True:
            return []
        errs = res.get("errors") or res.get("findings") or [str(res)]
        return [str(x) for x in errs]
    if isinstance(res, list):
        return [str(x) for x in res]
    return [str(res)] if res else []


def validate_pulsator_bus_doc(doc: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Validate a Pulsator 105SF bus document (Core 105SF + Pulsator domain invariants)."""
    core, validator = _import_core_and_validator()
    errors: List[str] = []

    if not isinstance(doc, dict):
        return False, ["Bus document must be a JSON object"]
    if doc.get("Format_Version") != "105SF":
        errors.append(f"Expected Format_Version '105SF', got {doc.get('Format_Version')!r}")

    core_errs = _extract_validation_errors(validator.validate_sf_document(doc))
    errors.extend(core_errs)

    records_type = doc.get("Records_Type")
    if not isinstance(records_type, list):
        errors.append("Records_Type must be a list")
        return False, errors

    missing = [e for e in BUS_ENTITIES if e not in records_type]
    if missing:
        errors.append(f"Missing required Pulsator entities: {missing}")

    if errors:
        return False, errors

    fmap = core.sf_core_get_field_map(doc)

    def _check_enum(entity: str, field_name: str, allowed: Any) -> None:
        idx = fmap["by_entity"][entity]["by_name_row"].get(field_name)
        if idx is None:
            errors.append(f"Entity {entity} missing field {field_name}")
            return
        for row_i, row in enumerate(doc.get(f"Values_{entity}", [])):
            val = row[idx]
            if val is not None and val not in allowed:
                errors.append(f"{entity}[{row_i}].{field_name}={val!r} not in {sorted(allowed)}")

    _check_enum("PulseChannel", "status", CHANNEL_STATUSES)
    _check_enum("SessionRecord", "state", SESSION_STATES)
    _check_enum("SignalDispatch", "status", SIGNAL_STATUSES)
    _check_enum("TaskQueue", "status", TASK_STATUSES)
    _check_enum("HeartbeatLog", "outcome", HEARTBEAT_OUTCOMES)

    return len(errors) == 0, errors


def validate_pulsator_bus_file(path: str | Path) -> Tuple[bool, List[str]]:
    """Load and validate a Pulsator 105SF bus file from disk."""
    p = Path(path)
    if not p.is_file():
        return False, [f"Bus file not found: {p}"]
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, [f"Failed to parse bus JSON: {exc}"]
    return validate_pulsator_bus_doc(doc)


def validate_killswitch_doc(doc: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Validate a Pulsator 105a killswitch document."""
    core, validator = _import_core_and_validator()
    errors: List[str] = []

    if not isinstance(doc, dict):
        return False, ["Killswitch document must be a JSON object"]
    if doc.get("Format_Version") != "105a":
        errors.append(f"Expected Format_Version '105a', got {doc.get('Format_Version')!r}")
    if doc.get("Records_Type") != [KILLSWITCH_RECORD_TYPE]:
        errors.append(f"Expected Records_Type [{KILLSWITCH_RECORD_TYPE!r}], got {doc.get('Records_Type')!r}")

    core_errs = _extract_validation_errors(validator.validate_bejson(doc))
    errors.extend(core_errs)
    if errors:
        return False, errors

    fmap = core.bejson_core_get_field_map(doc)
    for req in ("scope", "armed", "mode", "reason", "updated_utc", "updated_by"):
        if req not in fmap:
            errors.append(f"Killswitch missing required field: {req}")
    if errors:
        return False, errors

    mode_idx = fmap["mode"]
    scope_idx = fmap["scope"]
    seen_scopes = set()
    for row_i, row in enumerate(doc.get("Values", [])):
        mode = row[mode_idx]
        scope = row[scope_idx]
        if mode not in KILLSWITCH_MODES:
            errors.append(f"Killswitch[{row_i}].mode={mode!r} not in {sorted(KILLSWITCH_MODES)}")
        if not scope or not isinstance(scope, str):
            errors.append(f"Killswitch[{row_i}].scope must be a non-empty string")
        elif scope in seen_scopes:
            errors.append(f"Duplicate killswitch scope: {scope!r}")
        else:
            seen_scopes.add(scope)

    return len(errors) == 0, errors


def validate_killswitch_file(path: str | Path) -> Tuple[bool, List[str]]:
    """Load and validate a Pulsator 105a killswitch file from disk."""
    p = Path(path)
    if not p.is_file():
        return False, [f"Killswitch file not found: {p}"]
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, [f"Failed to parse killswitch JSON: {exc}"]
    return validate_killswitch_doc(doc)
