# @bejson:mod id=sf_validator deps=bejson_errors
"""
Library:        lib_bejson_Core_sf_validator.py
Family:         Core
Description:    Single-File Multi-Entity (BEJSON 104SF / 105SF) structural, UUID,
                and cross-entity FK referential integrity validator. Mirrors
                lib_bejson_Core_mfdb_validator.py for single-file relational stores.
Architecture:   Flat-suffix Fields_<ENTITY> / Values_<ENTITY> topology (exact 4 + 2N
                top-level keys, zero null-padding, no Record_Type_Parent column).
                - 104SF (Foundational Era): 0-offset rows (len == len(Fields_<ENTITY>)), no UUIDs.
                - 105SF (Integrity Era): uniform +1 offset (row[0] = record_uuid),
                  document-wide unique field_uuid and record_uuid, plus cross-entity FK checks.
Format_Scope:   104SF | 105SF
Version:        1.2.0
Date:           2026-12-06
Author:         Elton Boehnen
Contact:        eltonboehnen@gmail.com | boehnenelton2024.pages.dev | github.com/boehnenelton
Format_Creator: Elton Boehnen
RELATIONAL_ID:  3fd6bb24-c863-4484-a769-687810bb4344
Release_Version: 310
"""
from __future__ import annotations

import json
import math
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lib_bejson_Core_bejson_errors import (
    E_DUPLICATE_FIELD_NAME,
    E_DUPLICATE_FIELD_UUID,
    E_FIELD_INTEGRITY_MISMATCH,
    E_INVALID_FIELDS,
    E_INVALID_FORMAT,
    E_INVALID_FORMAT_CREATOR,
    E_INVALID_JSON,
    E_INVALID_RECORDS_TYPE,
    E_INVALID_VALUES,
    E_INVALID_VERSION,
    E_MFDB_FK_INVALID_ON_DELETE,
    E_MFDB_FK_TARGET_ENTITY_UNKNOWN,
    E_MFDB_FK_UNRESOLVED,
    E_RECORD_LENGTH_MISMATCH,
    E_RECORD_NOT_FOUND,
    E_RESERVED_KEY_COLLISION,
    E_SF_DUPLICATE_RECORD_UUID,
    E_SF_ENTITY_KEY_MISMATCH,
    E_SF_INVALID_ENTITY_NAME,
    E_TYPE_MISMATCH,
)

HEADER_KEYS = frozenset({"Format", "Format_Version", "Format_Creator", "Records_Type"})
IN_MEMORY_SF_KEYS = frozenset({"_bejson_field_map", "_bejson_field_map_fp", "_bejson_txn_active", "_bejson_txn_dirty"})
ALLOWED_TYPES = frozenset({"string", "integer", "number", "boolean", "array", "object"})
ALLOWED_FK_ACTIONS = frozenset({"restrict", "cascade", "null"})
SUPPORTED_SF_VERSIONS = frozenset({"104SF", "105SF"})
ENTITY_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


@dataclass(frozen=True)
class SFValidationError:
    code: int
    message: str
    entity: str | None = None
    row: int | None = None
    field_name: str | None = None


@dataclass
class SFValidationResult:
    valid: bool
    format_version: str | None = None
    errors: list[SFValidationError] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return self.valid


def _is_valid_uuid4(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = uuid.UUID(value, version=4)
        return str(parsed) == value.lower()
    except ValueError:
        return False


def _matches_type(value: Any, expected_type: str) -> bool:
    if value is None:
        return True
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "object":
        return isinstance(value, dict)
    return False


def validate_sf_document(doc: Any, *, persisted: bool = False, strict_fk: bool = True) -> SFValidationResult:
    """Validate a BEJSON 104SF or 105SF single-file multi-entity document."""
    errors: list[SFValidationError] = []

    if not isinstance(doc, dict):
        errors.append(SFValidationError(E_INVALID_JSON, "Root document must be a JSON object."))
        return SFValidationResult(False, None, errors)

    # 1. Header checks
    if doc.get("Format") != "BEJSON":
        errors.append(SFValidationError(E_INVALID_FORMAT, "Format must strictly equal 'BEJSON'."))
    if doc.get("Format_Creator") != "Elton Boehnen":
        errors.append(SFValidationError(E_INVALID_FORMAT_CREATOR, "Format_Creator must strictly equal 'Elton Boehnen'."))

    version = doc.get("Format_Version")
    if version not in SUPPORTED_SF_VERSIONS:
        errors.append(
            SFValidationError(
                E_INVALID_VERSION,
                f"SF validator requires Format_Version in {sorted(SUPPORTED_SF_VERSIONS)}, got '{version}'.",
            )
        )
        return SFValidationResult(False, str(version), errors)

    is_105sf = version == "105SF"

    # 2. Records_Type checks (2+ unique valid entity identifiers)
    records_type = doc.get("Records_Type")
    if not isinstance(records_type, list) or len(records_type) < 2:
        errors.append(
            SFValidationError(E_INVALID_RECORDS_TYPE, f"{version} Records_Type must list at least 2 entities.")
        )
        return SFValidationResult(False, version, errors)

    seen_entities: set[str] = set()
    for ent in records_type:
        if not isinstance(ent, str) or not ENTITY_NAME_RE.match(ent):
            errors.append(
                SFValidationError(
                    E_SF_INVALID_ENTITY_NAME,
                    f"Invalid entity identifier '{ent}' in Records_Type (must match ^[A-Za-z][A-Za-z0-9_]*$).",
                )
            )
        elif ent in seen_entities:
            errors.append(
                SFValidationError(E_SF_INVALID_ENTITY_NAME, f"Duplicate entity '{ent}' in Records_Type.")
            )
        else:
            seen_entities.add(ent)

    if errors:
        return SFValidationResult(False, version, errors)

    # 3. Exact 4 + 2N top-level key contract
    expected_keys = set(HEADER_KEYS)
    for ent in records_type:
        expected_keys.add(f"Fields_{ent}")
        expected_keys.add(f"Values_{ent}")

    actual_keys = set(doc.keys())
    if not persisted:
        actual_keys -= IN_MEMORY_SF_KEYS

    missing = expected_keys - actual_keys
    extra = actual_keys - expected_keys
    if missing:
        errors.append(SFValidationError(E_SF_ENTITY_KEY_MISMATCH, f"Missing required keys: {sorted(missing)}"))
    if extra:
        errors.append(
            SFValidationError(E_SF_ENTITY_KEY_MISMATCH, f"Unexpected top-level keys forbidden in {version}: {sorted(extra)}")
        )
    if missing:
        return SFValidationResult(False, version, errors)

    # 4. Validate Fields_<ENTITY> across all entities
    seen_field_uuids: set[str] = set()
    entity_specs: dict[str, list[tuple[str, str, str | None]]] = {}

    for ent in records_type:
        raw_fields = doc[f"Fields_{ent}"]
        if not isinstance(raw_fields, list) or len(raw_fields) == 0:
            errors.append(SFValidationError(E_INVALID_FIELDS, f"Fields_{ent} must be a non-empty list.", entity=ent))
            continue

        seen_names: set[str] = set()
        specs: list[tuple[str, str, str | None]] = []

        for idx, f_def in enumerate(raw_fields):
            if not isinstance(f_def, dict):
                errors.append(
                    SFValidationError(E_INVALID_FIELDS, f"Fields_{ent}[{idx}] must be an object.", entity=ent)
                )
                continue

            f_name = f_def.get("name")
            f_type = f_def.get("type")

            if not isinstance(f_name, str) or not f_name or f_name.startswith("_"):
                errors.append(
                    SFValidationError(
                        E_RESERVED_KEY_COLLISION,
                        f"Invalid or reserved '_' field name at Fields_{ent}[{idx}].",
                        entity=ent,
                        field_name=str(f_name),
                    )
                )
                continue

            if is_105sf and f_name == "record_uuid":
                errors.append(
                    SFValidationError(
                        E_RESERVED_KEY_COLLISION,
                        f"Field 'record_uuid' is implicit at row[0] and forbidden in Fields_{ent}.",
                        entity=ent,
                        field_name=f_name,
                    )
                )
                continue

            if f_name in seen_names:
                code = E_DUPLICATE_FIELD_NAME if is_105sf else E_INVALID_FIELDS
                errors.append(
                    SFValidationError(code, f"Duplicate field '{f_name}' in Fields_{ent}.", entity=ent, field_name=f_name)
                )
            else:
                seen_names.add(f_name)

            if f_type not in ALLOWED_TYPES:
                errors.append(
                    SFValidationError(
                        E_INVALID_FIELDS,
                        f"Unsupported type '{f_type}' on '{ent}.{f_name}'.",
                        entity=ent,
                        field_name=f_name,
                    )
                )

            fk_target: str | None = None
            if not is_105sf:
                if "field_uuid" in f_def and f_def.get("field_uuid") is not None:
                    errors.append(
                        SFValidationError(
                            E_INVALID_FIELDS,
                            f"104SF field '{ent}.{f_name}' forbids 105SF-only 'field_uuid'.",
                            entity=ent,
                            field_name=f_name,
                        )
                    )
                if f_def.get("fk_target_entity") is not None or f_def.get("fk_on_delete") is not None:
                    errors.append(
                        SFValidationError(
                            E_MFDB_FK_INVALID_ON_DELETE,
                            f"104SF field '{ent}.{f_name}' forbids 105SF-only FK metadata.",
                            entity=ent,
                            field_name=f_name,
                        )
                    )
            if is_105sf:
                f_uuid = f_def.get("field_uuid")
                if not _is_valid_uuid4(f_uuid):
                    errors.append(
                        SFValidationError(
                            E_FIELD_INTEGRITY_MISMATCH,
                            f"Field '{ent}.{f_name}' missing valid UUIDv4 field_uuid.",
                            entity=ent,
                            field_name=f_name,
                        )
                    )
                elif f_uuid in seen_field_uuids:
                    errors.append(
                        SFValidationError(
                            E_DUPLICATE_FIELD_UUID,
                            f"Duplicate document-wide field_uuid '{f_uuid}' on '{ent}.{f_name}'.",
                            entity=ent,
                            field_name=f_name,
                        )
                    )
                else:
                    seen_field_uuids.add(f_uuid)

                fk_target = f_def.get("fk_target_entity")
                fk_action = f_def.get("fk_on_delete")
                if fk_target is not None:
                    if fk_target not in seen_entities:
                        errors.append(
                            SFValidationError(
                                E_MFDB_FK_TARGET_ENTITY_UNKNOWN,
                                f"FK target '{fk_target}' on '{ent}.{f_name}' not in Records_Type.",
                                entity=ent,
                                field_name=f_name,
                            )
                        )
                    if f_type != "string":
                        errors.append(
                            SFValidationError(
                                E_MFDB_FK_INVALID_ON_DELETE,
                                f"FK field '{ent}.{f_name}' must have type 'string'.",
                                entity=ent,
                                field_name=f_name,
                            )
                        )
                    if fk_action not in ALLOWED_FK_ACTIONS:
                        errors.append(
                            SFValidationError(
                                E_MFDB_FK_INVALID_ON_DELETE,
                                f"FK field '{ent}.{f_name}' must declare fk_on_delete in {sorted(ALLOWED_FK_ACTIONS)}.",
                                entity=ent,
                                field_name=f_name,
                            )
                        )
                elif fk_action is not None:
                    errors.append(
                        SFValidationError(
                            E_MFDB_FK_INVALID_ON_DELETE,
                            f"Field '{ent}.{f_name}' declares fk_on_delete without fk_target_entity.",
                            entity=ent,
                            field_name=f_name,
                        )
                    )

            specs.append((f_name, str(f_type), fk_target))

        entity_specs[ent] = specs

    # 5. Validate Values_<ENTITY> (row width, document-wide record_uuid uniqueness for 105SF, cell types)
    seen_record_uuids: set[str] = set()
    record_uuids_by_entity: dict[str, set[str]] = {ent: set() for ent in records_type}
    fk_checks: list[tuple[str, int, str, str, str]] = []
    row_offset = 1 if is_105sf else 0

    for ent in records_type:
        raw_values = doc[f"Values_{ent}"]
        if not isinstance(raw_values, list):
            errors.append(SFValidationError(E_INVALID_VALUES, f"Values_{ent} must be a 2D list.", entity=ent))
            continue

        specs = entity_specs.get(ent, [])
        expected_width = len(specs) + row_offset

        for row_idx, row in enumerate(raw_values):
            if not isinstance(row, list):
                errors.append(
                    SFValidationError(E_INVALID_VALUES, f"Values_{ent}[{row_idx}] must be a list.", entity=ent, row=row_idx)
                )
                continue

            if len(row) != expected_width:
                errors.append(
                    SFValidationError(
                        E_RECORD_LENGTH_MISMATCH,
                        f"Values_{ent}[{row_idx}] length {len(row)} != expected {expected_width}.",
                        entity=ent,
                        row=row_idx,
                    )
                )
                continue

            if is_105sf:
                rec_uuid = row[0]
                if not _is_valid_uuid4(rec_uuid):
                    errors.append(
                        SFValidationError(
                            E_RECORD_NOT_FOUND,
                            f"Values_{ent}[{row_idx}][0] invalid UUIDv4 record_uuid.",
                            entity=ent,
                            row=row_idx,
                        )
                    )
                elif rec_uuid in seen_record_uuids:
                    errors.append(
                        SFValidationError(
                            E_SF_DUPLICATE_RECORD_UUID,
                            f"Duplicate document-wide record_uuid '{rec_uuid}' at Values_{ent}[{row_idx}].",
                            entity=ent,
                            row=row_idx,
                        )
                    )
                else:
                    seen_record_uuids.add(rec_uuid)
                    record_uuids_by_entity[ent].add(rec_uuid)

            for col_offset, (f_name, f_type, fk_target) in enumerate(specs):
                cell = row[col_offset + row_offset]
                if not _matches_type(cell, f_type):
                    errors.append(
                        SFValidationError(
                            E_TYPE_MISMATCH,
                            f"Values_{ent}[{row_idx}] field '{f_name}' expected {f_type}, got {type(cell).__name__}.",
                            entity=ent,
                            row=row_idx,
                            field_name=f_name,
                        )
                    )
                elif is_105sf and strict_fk and fk_target is not None and cell is not None:
                    fk_checks.append((ent, row_idx, f_name, fk_target, cell))

    # 6. Second pass (105SF only): cross-entity FK referential integrity
    if is_105sf and strict_fk:
        for ent, row_idx, f_name, target_ent, target_uuid in fk_checks:
            if target_ent in record_uuids_by_entity and target_uuid not in record_uuids_by_entity[target_ent]:
                errors.append(
                    SFValidationError(
                        E_MFDB_FK_UNRESOLVED,
                        f"Dangling FK at Values_{ent}[{row_idx}].{f_name}: '{target_uuid}' not found in '{target_ent}'.",
                        entity=ent,
                        row=row_idx,
                        field_name=f_name,
                    )
                )

    return SFValidationResult(valid=len(errors) == 0, format_version=version, errors=errors)


def _reject_non_finite_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant forbidden: {token}")


def validate_sf_file(path: str | Path, *, strict_fk: bool = True) -> SFValidationResult:
    try:
        with Path(path).open("r", encoding="utf-8") as fh:
            doc = json.load(fh, parse_constant=_reject_non_finite_json_constant)
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
        return SFValidationResult(False, None, [SFValidationError(E_INVALID_JSON, f"Read/parse error: {exc}")])
    return validate_sf_document(doc, persisted=True, strict_fk=strict_fk)


def sf_validator_check_referential_integrity(doc: dict[str, Any]) -> list[SFValidationError]:
    """Return only FK referential integrity errors for a 105SF document (no-op for 104SF)."""
    if not isinstance(doc, dict) or doc.get("Format_Version") != "105SF":
        return []
    res = validate_sf_document(doc, strict_fk=True)
    fk_codes = {E_MFDB_FK_TARGET_ENTITY_UNKNOWN, E_MFDB_FK_INVALID_ON_DELETE, E_MFDB_FK_UNRESOLVED}
    return [e for e in res.errors if e.code in fk_codes]


# Parity aliases mirroring mfdb_validator naming
sf_validator_validate_document = validate_sf_document
sf_validator_validate_file = validate_sf_file
