# @bejson:mod id=legacy_104db_core deps=bejson_core,bejson_errors,legacy_104db_validator
"""
Library:        lib_bejson_Core_legacy_104db_core.py
Family:         Core
Description:    Isolated Core engine for BEJSON 104db / 105db (Record_Type_Parent + null-padding)
                prepped for eventual deprecation in favor of BEJSON SF (104SF / 105SF).
                Imports shared Core primitives from lib_bejson_Core_bejson_core.py and mirrors
                lib_bejson_Core_mfdb_core.py / lib_bejson_Core_sf_core.py.
Format_Scope:   104db | 105db (isolated; deprecation-ready)
Version:        1.0.0
Date:           2026-12-06
Author:         Elton Boehnen
Contact:        eltonboehnen@gmail.com | boehnenelton2024.pages.dev | github.com/boehnenelton
Format_Creator: Elton Boehnen
RELATIONAL_ID:  8b1f4c52-7d4e-4a91-8f23-5c8b4e6d9a12
Release_Version: 310
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
import warnings
from pathlib import Path
from typing import Any, Callable

from lib_bejson_Core_bejson_core import (
    bejson_core_atomic_write,
    bejson_core_serialize,
)
from lib_bejson_Core_bejson_errors import (
    E_CORE_INVALID_OPERATION,
    E_INVALID_FIELDS,
    E_INVALID_RECORDS_TYPE,
    E_INVALID_VERSION,
)
from lib_bejson_Core_legacy_104db_validator import (
    SUPPORTED_DB_VERSIONS,
    db_validator_row_col,
    validate_db_document,
)


class DBCoreError(Exception):
    """Raised on invalid 104db/105db operations."""

    def __init__(self, message: str, code: int = E_CORE_INVALID_OPERATION) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code


def db_core_create_104db(
    record_types: list[str],
    fields: list[dict[str, Any]],
    values: list[list[Any]] | None = None,
    *,
    warn_deprecated: bool = False,
) -> dict[str, Any]:
    """Create a BEJSON 104db document structure (isolated for deprecation; prefer sf_core_create_document)."""
    if warn_deprecated:
        warnings.warn(
            "BEJSON 104db is isolated in lib_bejson_Core_legacy_104db_core for deprecation; migrate to 105SF (lib_bejson_Core_sf_core).",
            DeprecationWarning,
            stacklevel=2,
        )
    return {
        "Format": "BEJSON",
        "Format_Version": "104db",
        "Format_Creator": "Elton Boehnen",
        "Records_Type": list(record_types),
        "Fields": list(fields),
        "Values": list(values) if values is not None else [],
    }


def db_core_get_field_map(doc: dict[str, Any]) -> dict[str, Any]:
    """
    Build O(1) field_map for 104db (0-based with RTP at col 0) or
    105db (row[0]=RTP, row[1]=record_uuid, row[i+1]=Fields[i] for i>=1).
    """
    version = doc.get("Format_Version")
    if version not in SUPPORTED_DB_VERSIONS:
        raise DBCoreError(f"Unsupported DB version: {version}", code=E_INVALID_VERSION)

    fields = doc["Fields"]
    is_105db = version == "105db"
    has_explicit_rtp = bool(fields) and fields[0].get("name") == "Record_Type_Parent"

    by_entity: dict[str, dict[str, int]] = {e: {} for e in doc["Records_Type"]}
    by_uuid: dict[str, int] = {}
    row_width = len(fields) + (1 if is_105db else 0)

    for idx, f_def in enumerate(fields):
        if idx == 0 and has_explicit_rtp:
            continue
        row_col = db_validator_row_col(version, idx)
        owner = f_def.get("Record_Type_Parent")
        if owner in by_entity:
            by_entity[owner][f_def["name"]] = row_col
        if is_105db and "field_uuid" in f_def:
            by_uuid[f_def["field_uuid"]] = row_col

    fp_payload = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {
        "format_version": version,
        "by_entity_name_row": by_entity,
        "by_uuid": by_uuid,
        "row_width": row_width,
        "fingerprint": hashlib.sha256(fp_payload).hexdigest(),
    }


def db_core_add_record(
    doc: dict[str, Any],
    entity: str,
    record: dict[str, Any],
    *,
    record_uuid: str | None = None,
    field_map: dict[str, Any] | None = None,
) -> int:
    """Append a null-padded row for `entity` into Values. Returns row index."""
    fmap = field_map or db_core_get_field_map(doc)
    entity_cols = fmap["by_entity_name_row"].get(entity)
    if entity_cols is None:
        raise DBCoreError(f"Unknown entity '{entity}' in Records_Type.", code=E_INVALID_RECORDS_TYPE)

    unknown = set(record.keys()) - set(entity_cols.keys())
    if unknown:
        raise DBCoreError(f"Unknown fields for '{entity}': {sorted(unknown)}", code=E_INVALID_FIELDS)

    row: list[Any] = [None] * fmap["row_width"]
    row[0] = entity
    if fmap["format_version"] == "105db":
        row[1] = record_uuid or str(uuid.uuid4())
    for k, v in record.items():
        row[entity_cols[k]] = v

    doc["Values"].append(row)
    return len(doc["Values"]) - 1


def db_core_get_records(
    doc: dict[str, Any],
    entity: str,
    predicate: Callable[[dict[str, Any]], bool] | None = None,
    *,
    field_map: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Filter Values by row[0] == entity and return dense dicts (stripping null padding)."""
    fmap = field_map or db_core_get_field_map(doc)
    entity_cols = fmap["by_entity_name_row"].get(entity)
    if entity_cols is None:
        raise DBCoreError(f"Unknown entity '{entity}'.", code=E_INVALID_RECORDS_TYPE)

    is_105db = fmap["format_version"] == "105db"
    results: list[dict[str, Any]] = []
    for row in doc["Values"]:
        if not row or row[0] != entity:
            continue
        item: dict[str, Any] = {"record_uuid": row[1]} if is_105db else {}
        for col_name, col_idx in entity_cols.items():
            item[col_name] = row[col_idx]
        if predicate is None or predicate(item):
            results.append(item)
    return results


def db_core_load_file(path: str | Path, *, validate: bool = True, warn_deprecated: bool = True) -> dict[str, Any]:
    if warn_deprecated:
        warnings.warn(
            "db_core_load_file loads 104db/105db (isolated for deprecation); migrate to 105SF.",
            DeprecationWarning,
            stacklevel=2,
        )
    with Path(path).open("r", encoding="utf-8") as fh:
        doc = json.load(fh)
    if validate:
        res = validate_db_document(doc, persisted=True)
        if not res.valid:
            summary = "; ".join(f"{e.code}: {e.message}" for e in res.errors)
            raise DBCoreError(f"Validation failed: {summary}", code=res.errors[0].code)
    return doc


def db_core_atomic_write(path: str | Path, doc: dict[str, Any], *, validate: bool = True) -> None:
    if validate:
        res = validate_db_document(doc)
        if not res.valid:
            summary = "; ".join(f"{e.code}: {e.message}" for e in res.errors)
            raise DBCoreError(f"Refusing to write invalid DB document: {summary}", code=res.errors[0].code)
    bejson_core_atomic_write(str(path), bejson_core_serialize(doc))
