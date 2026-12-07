# @bejson:mod id=legacy_104db_validator deps=bejson_errors,bejson_validator
"""
Library:        lib_bejson_Core_legacy_104db_validator.py
Family:         Core
Description:    Isolated validator for BEJSON 104db / 105db (Record_Type_Parent + null-padding)
                prepped for eventual deprecation in favor of BEJSON SF (104SF / 105SF).
                Imports shared primitives from lib_bejson_Core_bejson_validator.py and mirrors
                lib_bejson_Core_mfdb_validator.py / lib_bejson_Core_sf_validator.py.
Format_Scope:   104db | 105db (isolated; deprecation-ready)
Version:        1.0.0
Date:           2026-12-06
Author:         Elton Boehnen
Contact:        eltonboehnen@gmail.com | boehnenelton2024.pages.dev | github.com/boehnenelton
Format_Creator: Elton Boehnen
RELATIONAL_ID:  7a9e2b41-6c3d-4f80-9e12-4b7a3d5c8f01
Release_Version: 310
"""
from __future__ import annotations

import json
import uuid
import warnings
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
    E_INVALID_RECORD_TYPE_PARENT,
    E_INVALID_RECORDS_TYPE,
    E_INVALID_VALUES,
    E_INVALID_VERSION,
    E_MISSING_MANDATORY_KEY,
    E_RECORD_LENGTH_MISMATCH,
    E_RECORD_NOT_FOUND,
    E_RESERVED_KEY_COLLISION,
    E_TYPE_MISMATCH,
)
from lib_bejson_Core_bejson_validator import (
    FIELD_MAP_CACHE_KEY,
    IN_MEMORY_ONLY_KEYS,
    MANDATORY_KEYS,
    VALID_FIELD_TYPES,
    ValidationResult,
    _bejson_validator_type_problem,
    bejson_validator_check_105_strict_integrity,
    bejson_validator_check_105_uuid_format,
    bejson_validator_check_field_map_cache,
    bejson_validator_check_field_names_unique,
)

SUPPORTED_DB_VERSIONS = frozenset({"104db", "105db"})
_MANDATORY_SET = frozenset(MANDATORY_KEYS)


@dataclass(frozen=True)
class DBValidationError:
    code: int
    message: str
    row: int | None = None
    field_name: str | None = None


@dataclass
class DBValidationResult:
    valid: bool
    format_version: str | None = None
    errors: list[DBValidationError] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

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


def db_validator_row_col(version: str, field_idx: int) -> int:
    """Absolute Values-row column for Fields[field_idx] in 104db or 105db."""
    if version == "105db":
        return 0 if field_idx == 0 else field_idx + 1
    return field_idx


def validate_db_document(
    doc: Any,
    *,
    persisted: bool = False,
    warn_deprecated: bool = False,
) -> DBValidationResult:
    """Validate a BEJSON 104db or 105db document (isolated from single-entity Core)."""
    if warn_deprecated:
        warnings.warn(
            "BEJSON 104db/105db are isolated in lib_bejson_Core_legacy_104db_validator for deprecation; migrate to 105SF.",
            DeprecationWarning,
            stacklevel=2,
        )

    errors: list[DBValidationError] = []
    warns: list[str] = []

    if not isinstance(doc, dict):
        errors.append(DBValidationError(E_INVALID_JSON, "Root document must be a JSON object."))
        return DBValidationResult(False, None, errors, warns)

    # 1. Exact 6-key top-level structure (Parent_Hierarchy allowed; in-memory keys allowed only when not persisted)
    ignored = {FIELD_MAP_CACHE_KEY} | (set() if persisted else set(IN_MEMORY_ONLY_KEYS))
    actual_keys = {k for k in doc.keys() if k not in ignored and k != "Parent_Hierarchy"}
    missing = _MANDATORY_SET - actual_keys
    extra = actual_keys - _MANDATORY_SET
    if missing:
        errors.append(DBValidationError(E_MISSING_MANDATORY_KEY, f"Missing mandatory keys: {sorted(missing)}"))
    if extra:
        errors.append(DBValidationError(E_RESERVED_KEY_COLLISION, f"Custom key(s) forbidden in db format: {sorted(extra)}"))

    if doc.get("Format") != "BEJSON":
        errors.append(DBValidationError(E_INVALID_FORMAT, "Format must strictly equal 'BEJSON'."))
    if doc.get("Format_Creator") != "Elton Boehnen":
        errors.append(DBValidationError(E_INVALID_FORMAT_CREATOR, "Format_Creator must strictly equal 'Elton Boehnen'."))

    version = doc.get("Format_Version")
    if version not in SUPPORTED_DB_VERSIONS:
        errors.append(
            DBValidationError(E_INVALID_VERSION, f"DB validator only supports 104db/105db, got '{version}'.")
        )
        return DBValidationResult(False, str(version), errors, warns)

    if missing:
        return DBValidationResult(False, version, errors, warns)

    is_105db = version == "105db"

    # 2. Records_Type must declare 2+ unique non-empty entity names
    records_type = doc.get("Records_Type")
    if (
        not isinstance(records_type, list)
        or len(records_type) < 2
        or not all(isinstance(r, str) and r.strip() for r in records_type)
        or len(set(records_type)) != len(records_type)
    ):
        errors.append(
            DBValidationError(E_INVALID_RECORDS_TYPE, f"{version} requires 2+ unique non-empty types in Records_Type.")
        )
        return DBValidationResult(False, version, errors, warns)

    entity_set = set(records_type)

    # 3. Validate Fields (Record_Type_Parent at col 0, per-field owner, valid types, unique names)
    raw_fields = doc.get("Fields")
    if not isinstance(raw_fields, list) or len(raw_fields) == 0:
        errors.append(DBValidationError(E_INVALID_FIELDS, "Fields must be a non-empty list."))
        return DBValidationResult(False, version, errors, warns)

    if not isinstance(raw_fields[0], dict) or raw_fields[0].get("name") != "Record_Type_Parent":
        errors.append(
            DBValidationError(E_INVALID_RECORD_TYPE_PARENT, f"{version} first field must be 'Record_Type_Parent'.")
        )

    seen_names: set[str] = set()
    seen_field_uuids: set[str] = set()
    field_specs: list[tuple[str, str, str | None]] = []

    for idx, f_def in enumerate(raw_fields):
        if not isinstance(f_def, dict):
            errors.append(DBValidationError(E_INVALID_FIELDS, f"Field {idx} must be an object."))
            continue
        f_name = f_def.get("name")
        f_type = f_def.get("type")
        f_parent = f_def.get("Record_Type_Parent")

        if not isinstance(f_name, str) or not f_name or f_name.startswith("_"):
            errors.append(
                DBValidationError(E_RESERVED_KEY_COLLISION, f"Invalid or reserved '_' field name at Fields[{idx}].", field_name=str(f_name))
            )
            continue

        if f_name in seen_names:
            code = E_DUPLICATE_FIELD_NAME if is_105db else E_INVALID_FIELDS
            errors.append(DBValidationError(code, f"Duplicate field name: '{f_name}'.", field_name=f_name))
        else:
            seen_names.add(f_name)

        if f_type not in VALID_FIELD_TYPES:
            errors.append(
                DBValidationError(E_INVALID_FIELDS, f"Field '{f_name}' has invalid type '{f_type}'.", field_name=f_name)
            )
            continue

        if is_105db:
            f_uuid = f_def.get("field_uuid")
            if not isinstance(f_uuid, str) or not f_uuid:
                errors.append(
                    DBValidationError(E_FIELD_INTEGRITY_MISMATCH, f"Field '{f_name}' missing valid field_uuid.", field_name=f_name)
                )
            elif f_uuid in seen_field_uuids:
                errors.append(
                    DBValidationError(E_DUPLICATE_FIELD_UUID, f"Duplicate field_uuid '{f_uuid}' on field '{f_name}'.", field_name=f_name)
                )
            else:
                seen_field_uuids.add(f_uuid)

        is_rtp_col = idx == 0 and f_name == "Record_Type_Parent"
        if is_rtp_col:
            owner = None
        else:
            if isinstance(f_parent, str):
                valid_parent = f_parent in entity_set
            elif isinstance(f_parent, list) and len(f_parent) > 0:
                valid_parent = all(isinstance(x, str) and x in entity_set for x in f_parent)
            else:
                valid_parent = False
            if not valid_parent:
                errors.append(
                    DBValidationError(
                        E_INVALID_RECORD_TYPE_PARENT,
                        f"Field '{f_name}' missing valid Record_Type_Parent in {version}.",
                        field_name=f_name,
                    )
                )
                owner = None
            else:
                owner = f_parent

        field_specs.append((f_name, f_type, owner))

    # 4. Validate in-memory field_map cache if present
    try:
        bejson_validator_check_field_map_cache(doc, persisted=persisted)
    except Exception as exc:
        errors.append(DBValidationError(E_RESERVED_KEY_COLLISION, str(exc)))

    # 5. Validate Values (row width, discriminator, record_uuid for 105db, cell types)
    raw_values = doc.get("Values")
    if not isinstance(raw_values, list):
        errors.append(DBValidationError(E_INVALID_VALUES, "Values must be a 2D list."))
        return DBValidationResult(False, version, errors, warns)

    expected_row_len = len(raw_fields) + (1 if is_105db else 0)
    seen_record_uuids: set[str] = set()

    for row_idx, row in enumerate(raw_values):
        if not isinstance(row, list):
            errors.append(DBValidationError(E_INVALID_VALUES, f"Values[{row_idx}] must be a list.", row=row_idx))
            continue
        if len(row) != expected_row_len:
            errors.append(
                DBValidationError(
                    E_RECORD_LENGTH_MISMATCH,
                    f"Length mismatch at row {row_idx}: expected {expected_row_len}, got {len(row)}.",
                    row=row_idx,
                )
            )
            continue

        row_entity = row[0]
        if row_entity not in entity_set:
            errors.append(
                DBValidationError(
                    E_INVALID_RECORD_TYPE_PARENT,
                    f"Invalid Record_Type_Parent '{row_entity}' at row {row_idx}.",
                    row=row_idx,
                )
            )
            continue

        if is_105db:
            rec_uuid = row[1]
            if not isinstance(rec_uuid, str) or not rec_uuid:
                errors.append(
                    DBValidationError(E_RECORD_NOT_FOUND, f"Row {row_idx} missing valid record_uuid at index 1.", row=row_idx)
                )
            elif rec_uuid in seen_record_uuids:
                errors.append(
                    DBValidationError(E_INVALID_VALUES, f"Duplicate record_uuid '{rec_uuid}' at row {row_idx}.", row=row_idx)
                )
            else:
                seen_record_uuids.add(rec_uuid)

        for f_idx, (f_name, f_type, _owner) in enumerate(field_specs):
            col = db_validator_row_col(version, f_idx)
            problem = _bejson_validator_type_problem(row[col], f_type)
            if problem:
                errors.append(
                    DBValidationError(
                        E_TYPE_MISMATCH,
                        f"Type mismatch at row {row_idx}, col {col} ({f_name}): {problem}",
                        row=row_idx,
                        field_name=f_name,
                    )
                )

    if is_105db:
        warns.extend(bejson_validator_check_105_uuid_format(doc))

    return DBValidationResult(valid=len(errors) == 0, format_version=version, errors=errors, warnings=warns)


_CODE_NAMES: dict[int, str] = {
    E_INVALID_JSON: "E_INVALID_JSON",
    E_MISSING_MANDATORY_KEY: "E_MISSING_MANDATORY_KEY",
    E_INVALID_FORMAT: "E_INVALID_FORMAT",
    E_INVALID_FORMAT_CREATOR: "E_INVALID_FORMAT_CREATOR",
    E_INVALID_VERSION: "E_INVALID_VERSION",
    E_INVALID_RECORDS_TYPE: "E_INVALID_RECORDS_TYPE",
    E_INVALID_FIELDS: "E_INVALID_FIELDS",
    E_INVALID_VALUES: "E_INVALID_VALUES",
    E_TYPE_MISMATCH: "E_TYPE_MISMATCH",
    E_RECORD_LENGTH_MISMATCH: "E_RECORD_LENGTH_MISMATCH",
    E_RESERVED_KEY_COLLISION: "E_RESERVED_KEY_COLLISION",
    E_INVALID_RECORD_TYPE_PARENT: "E_INVALID_RECORD_TYPE_PARENT",
    E_FIELD_INTEGRITY_MISMATCH: "E_FIELD_INTEGRITY_MISMATCH",
    E_RECORD_NOT_FOUND: "E_RECORD_NOT_FOUND",
    E_DUPLICATE_FIELD_NAME: "E_DUPLICATE_FIELD_NAME",
    E_DUPLICATE_FIELD_UUID: "E_DUPLICATE_FIELD_UUID",
}


def db_validator_validate_into_result(
    doc: dict[str, Any],
    res: ValidationResult,
    *,
    persisted: bool = True,
) -> ValidationResult:
    """Populate a Core ValidationResult by delegating 104db/105db checks to db_validator."""
    db_res = validate_db_document(doc, persisted=persisted)
    for err in db_res.errors:
        label = _CODE_NAMES.get(err.code, str(err.code))
        res.add_error(f"[{label}] {err.message}")
    for w in db_res.warnings:
        res.add_warning(w)
    return res


def validate_db_file(path: str | Path, *, warn_deprecated: bool = False) -> DBValidationResult:
    try:
        with Path(path).open("r", encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        return DBValidationResult(False, None, [DBValidationError(E_INVALID_JSON, f"Read/parse error: {exc}")])
    return validate_db_document(doc, persisted=True, warn_deprecated=warn_deprecated)


# Parity aliases mirroring mfdb_validator / sf_validator
db_validator_validate_document = validate_db_document
db_validator_validate_file = validate_db_file
