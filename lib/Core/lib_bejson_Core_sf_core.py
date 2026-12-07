# @bejson:mod id=sf_core deps=bejson_core,bejson_errors,sf_validator
"""
Library:        lib_bejson_Core_sf_core.py
Family:         Core
Description:    Single-File Multi-Entity (BEJSON 104SF / 105SF) relational engine.
                Mirrors lib_bejson_Core_mfdb_core.py for single-file multi-entity stores.
Architecture:   Flat-suffix Fields_<ENTITY> / Values_<ENTITY> topology with zero null-padding:
                - 104SF: 0-offset rows (no UUIDs)
                - 105SF: uniform +1 offset (row[0] = record_uuid), self-maintaining in-memory
                  two-level _bejson_field_map cache (tuple-fingerprinted, born warm on
                  create/load/upgrade, transaction-batched, stripped on serialize), live FK
                  checks, and atomic in-memory FK cascades (restrict / cascade / null) with
                  deterministic cycle breaking.
Format_Scope:   104SF | 105SF
Version:        1.3.0
Date:           2026-12-06
Author:         Elton Boehnen
Contact:        eltonboehnen@gmail.com | boehnenelton2024.pages.dev | github.com/boehnenelton
Format_Creator: Elton Boehnen
RELATIONAL_ID:  974a08b0-7e5b-4d10-91f3-87386af92db8
Release_Version: 310
"""
from __future__ import annotations

import json
import os
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from lib_bejson_Core_bejson_errors import (
    E_CORE_INVALID_OPERATION,
    E_FIELD_INTEGRITY_MISMATCH,
    E_INVALID_FIELDS,
    E_INVALID_JSON,
    E_INVALID_RECORDS_TYPE,
    E_INVALID_VERSION,
    E_MFDB_FK_CASCADE_CYCLE,
    E_MFDB_FK_INVALID_ON_DELETE,
    E_MFDB_FK_RESTRICT_VIOLATION,
    E_MFDB_FK_UNRESOLVED,
    E_RECORD_NOT_FOUND,
    E_RESERVED_KEY_COLLISION,
    E_SF_DUPLICATE_RECORD_UUID,
    E_SF_INVALID_ENTITY_NAME,
    E_TYPE_MISMATCH,
)
from lib_bejson_Core_sf_validator import (
    ALLOWED_FK_ACTIONS,
    ALLOWED_TYPES,
    ENTITY_NAME_RE,
    IN_MEMORY_SF_KEYS,
    SUPPORTED_SF_VERSIONS,
    _is_valid_uuid4,
    _matches_type,
    validate_sf_document,
)

try:
    from lib_bejson_Core_bejson_core import bejson_core_atomic_write as _shared_atomic_write
except ImportError:
    _shared_atomic_write = None

SF_FIELD_MAP_CACHE_KEY = "_bejson_field_map"


class SFCoreError(Exception):
    """Base error for BEJSON SF (104SF / 105SF) operations."""

    def __init__(self, message: str, code: int = E_CORE_INVALID_OPERATION) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code


class SFCascadeCycleError(SFCoreError):
    """Raised when an FK cascade encounters a cycle (E_MFDB_FK_CASCADE_CYCLE = 45)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code=E_MFDB_FK_CASCADE_CYCLE)


def sf_core_serialize(doc: dict[str, Any]) -> dict[str, Any]:
    """Strip-on-Serialize: drop every runtime key ('_' / '*' prefix) before persisting."""
    return {k: v for k, v in doc.items() if not (k.startswith("_") or k.startswith("*"))}


def _fallback_atomic_write(path: str | Path, doc: dict[str, Any], indent: int = 2) -> None:
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".bejson_sf_", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(sf_core_serialize(doc), fh, indent=indent, ensure_ascii=False, allow_nan=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _sf_fields_fingerprint(doc: dict[str, Any]) -> tuple[Any, ...]:
    """
    Fast structural tuple fingerprint for the hot path (no json.dumps / SHA-256).
    Captures Format_Version, Records_Type order, and every entity's field names,
    field_uuids, and FK declarations so any schema mutation invalidates the cache.
    """
    entities = doc.get("Records_Type")
    if not isinstance(entities, list):
        return (doc.get("Format_Version"), ())
    ent_sigs = tuple(
        (
            ent,
            tuple(
                (
                    f.get("name"),
                    f.get("field_uuid"),
                    f.get("fk_target_entity"),
                    f.get("fk_on_delete"),
                )
                for f in doc.get(f"Fields_{ent}", ())
                if isinstance(f, dict)
            ),
        )
        for ent in entities
    )
    return (doc.get("Format_Version"), ent_sigs)


def _sf_is_valid_cache(cached: Any) -> bool:
    return (
        isinstance(cached, dict)
        and isinstance(cached.get("by_entity"), dict)
        and isinstance(cached.get("by_uuid"), dict)
        and isinstance(cached.get("reverse_fks"), dict)
        and "fingerprint" in cached
    )


def _sf_build_field_map(doc: dict[str, Any]) -> dict[str, Any]:
    """Build two-level O(1) field_map for 104SF (0-offset) or 105SF (uniform +1 offset)."""
    version = doc.get("Format_Version")
    if version not in SUPPORTED_SF_VERSIONS:
        raise SFCoreError(
            f"Expected Format_Version in {sorted(SUPPORTED_SF_VERSIONS)}, got '{version}'.",
            code=E_INVALID_VERSION,
        )

    is_105sf = version == "105SF"
    row_offset = 1 if is_105sf else 0
    entities = doc["Records_Type"]

    by_entity: dict[str, dict[str, Any]] = {}
    global_by_uuid: dict[str, tuple[str, int]] = {}
    reverse_fks: dict[str, list[tuple[str, int, str, str]]] = {ent: [] for ent in entities}

    for ent in entities:
        fields = doc[f"Fields_{ent}"]
        by_name_row: dict[str, int] = {}
        by_col_type: dict[int, str] = {}
        ent_by_uuid: dict[str, int] = {}
        fk_fields: dict[int, tuple[str, str]] = {}

        for idx, f_def in enumerate(fields):
            row_col = idx + row_offset
            f_name = f_def["name"]
            by_name_row[f_name] = row_col
            by_col_type[row_col] = f_def["type"]

            if is_105sf:
                f_uuid = f_def["field_uuid"]
                ent_by_uuid[f_uuid] = row_col
                global_by_uuid[f_uuid] = (ent, row_col)

                target_ent = f_def.get("fk_target_entity")
                if target_ent is not None:
                    action = f_def["fk_on_delete"]
                    fk_fields[row_col] = (target_ent, action)
                    reverse_fks.setdefault(target_ent, []).append((ent, row_col, action, f_name))

        by_entity[ent] = {
            "by_name_row": by_name_row,
            "by_col_type": by_col_type,
            "by_uuid": ent_by_uuid,
            "row_width": len(fields) + row_offset,
            "fk_fields": fk_fields,
        }

    return {
        "format_version": version,
        "by_entity": by_entity,
        "by_uuid": global_by_uuid,
        "reverse_fks": reverse_fks,
        "fingerprint": _sf_fields_fingerprint(doc),
    }


def _sf_invalidate_cache(doc: dict[str, Any]) -> None:
    """Rebuild the SF field map cache immediately, or defer if inside sf_core_transaction()."""
    if doc.get("_bejson_txn_active"):
        doc["_bejson_txn_dirty"] = True
        return
    doc[SF_FIELD_MAP_CACHE_KEY] = _sf_build_field_map(doc)


def sf_core_get_field_map(doc: dict[str, Any]) -> dict[str, Any]:
    """
    Self-maintaining two-level O(1) field_map cache attached to doc['_bejson_field_map'].
    Checks the fast tuple fingerprint on every call and transparently rebuilds if missing
    or stale — callers never need to build or pass field_map manually.
    """
    cached = doc.get(SF_FIELD_MAP_CACHE_KEY)
    if _sf_is_valid_cache(cached) and cached["fingerprint"] == _sf_fields_fingerprint(doc):
        return cached
    rebuilt = _sf_build_field_map(doc)
    doc[SF_FIELD_MAP_CACHE_KEY] = rebuilt
    return rebuilt


def sf_core_field_map_is_fresh(doc: dict[str, Any], field_map: dict[str, Any] | None = None) -> bool:
    """
    Return True iff the field_map (or doc's attached _bejson_field_map cache when omitted)
    matches the current document schema.
    """
    target = field_map if field_map is not None else doc.get(SF_FIELD_MAP_CACHE_KEY)
    if not _sf_is_valid_cache(target):
        return False
    return target["fingerprint"] == _sf_fields_fingerprint(doc)


def _ensure_field_map(doc: dict[str, Any], field_map: dict[str, Any] | None) -> dict[str, Any]:
    if field_map is not None:
        if _sf_is_valid_cache(field_map) and field_map["fingerprint"] == _sf_fields_fingerprint(doc):
            return field_map
    return sf_core_get_field_map(doc)


@contextmanager
def sf_core_transaction(doc: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Batch multiple SF mutations into a single field-map rebuild on exit."""
    doc["_bejson_txn_active"] = True
    doc["_bejson_txn_dirty"] = False
    try:
        yield doc
    finally:
        doc["_bejson_txn_active"] = False
        if doc.get("_bejson_txn_dirty"):
            doc[SF_FIELD_MAP_CACHE_KEY] = _sf_build_field_map(doc)
        doc.pop("_bejson_txn_dirty", None)
        doc.pop("_bejson_txn_active", None)


def sf_core_define_field(
    name: str,
    field_type: str,
    *,
    format_version: str = "105SF",
    field_uuid: str | None = None,
    fk_target_entity: str | None = None,
    fk_on_delete: str | None = None,
) -> dict[str, Any]:
    """Construct a compliant 104SF or 105SF field descriptor (with optional FK metadata for 105SF)."""
    if format_version not in SUPPORTED_SF_VERSIONS:
        raise SFCoreError(f"Unsupported SF format_version '{format_version}'.", code=E_INVALID_VERSION)
    if not name or name.startswith("_") or (format_version == "105SF" and name == "record_uuid"):
        raise SFCoreError(f"Invalid or reserved field name '{name}'.", code=E_RESERVED_KEY_COLLISION)
    if field_type not in ALLOWED_TYPES:
        raise SFCoreError(f"Unsupported field type '{field_type}'.", code=E_INVALID_FIELDS)

    spec: dict[str, Any] = {"name": name, "type": field_type}
    if format_version == "104SF":
        if field_uuid is not None:
            raise SFCoreError("104SF fields forbid 'field_uuid'.", code=E_INVALID_FIELDS)
        if fk_target_entity is not None or fk_on_delete is not None:
            raise SFCoreError("104SF fields forbid FK metadata.", code=E_MFDB_FK_INVALID_ON_DELETE)
        return spec
    if field_uuid is not None and not _is_valid_uuid4(field_uuid):
        raise SFCoreError(f"Invalid UUIDv4 field_uuid '{field_uuid}'.", code=E_FIELD_INTEGRITY_MISMATCH)
    spec["field_uuid"] = field_uuid or str(uuid.uuid4())
    if fk_target_entity is not None:
        if field_type != "string":
            raise SFCoreError(f"FK field '{name}' must have type 'string'.", code=E_MFDB_FK_INVALID_ON_DELETE)
        action = fk_on_delete or "restrict"
        if action not in ALLOWED_FK_ACTIONS:
            raise SFCoreError(f"Invalid fk_on_delete '{action}'.", code=E_MFDB_FK_INVALID_ON_DELETE)
        spec["fk_target_entity"] = fk_target_entity
        spec["fk_on_delete"] = action
    elif fk_on_delete is not None:
        raise SFCoreError(f"Field '{name}' declares fk_on_delete without fk_target_entity.", code=E_MFDB_FK_INVALID_ON_DELETE)
    return spec


def sf_core_create_document(
    entities: dict[str, list[dict[str, Any]]],
    *,
    format_version: str = "105SF",
    validate: bool = True,
) -> dict[str, Any]:
    """Create a new empty 104SF or 105SF document (born warm with cached _bejson_field_map)."""
    if format_version not in SUPPORTED_SF_VERSIONS:
        raise SFCoreError(f"Unsupported SF format_version '{format_version}'.", code=E_INVALID_VERSION)
    if len(entities) < 2:
        raise SFCoreError(f"{format_version} requires at least 2 entities in Records_Type.", code=E_INVALID_RECORDS_TYPE)

    entity_names = list(entities.keys())
    for ent in entity_names:
        if not ENTITY_NAME_RE.match(ent):
            raise SFCoreError(f"Invalid entity identifier '{ent}'.", code=E_SF_INVALID_ENTITY_NAME)

    doc: dict[str, Any] = {
        "Format": "BEJSON",
        "Format_Version": format_version,
        "Format_Creator": "Elton Boehnen",
        "Records_Type": entity_names,
    }
    for ent, fields in entities.items():
        doc[f"Fields_{ent}"] = [dict(f) if isinstance(f, dict) else f for f in fields]
        doc[f"Values_{ent}"] = []

    if validate:
        res = validate_sf_document(doc)
        if not res.valid:
            summary = "; ".join(f"{e.code}: {e.message}" for e in res.errors)
            raise SFCoreError(f"Invalid {format_version} document: {summary}", code=res.errors[0].code)

    sf_core_get_field_map(doc)  # born warm
    return doc


def _sf_get_uuid_index(doc: dict[str, Any], fmap: dict[str, Any]) -> dict[str, Any]:
    """Row-count-stamped O(1) UUID index cached on fmap (auto-rebuilds on external row mutation)."""
    entities = doc["Records_Type"]
    counts = tuple(len(doc[f"Values_{ent}"]) for ent in entities)
    idx = fmap.get("_uuid_index")
    if idx is not None and idx["counts"] == counts:
        return idx
    by_entity: dict[str, set[str]] = {}
    all_uuids: set[str] = set()
    for ent in entities:
        s = {row[0] for row in doc[f"Values_{ent}"] if row}
        by_entity[ent] = s
        all_uuids.update(s)
    idx = {"counts": counts, "by_entity": by_entity, "all_uuids": all_uuids}
    fmap["_uuid_index"] = idx
    return idx


def _entity_uuid_set(doc: dict[str, Any], entity: str, fmap: dict[str, Any] | None = None) -> set[str]:
    if fmap is not None and fmap.get("format_version") == "105SF":
        return _sf_get_uuid_index(doc, fmap)["by_entity"].get(entity, set())
    return {row[0] for row in doc[f"Values_{entity}"] if row}


def _all_record_uuids(doc: dict[str, Any], fmap: dict[str, Any] | None = None) -> set[str]:
    if fmap is not None and fmap.get("format_version") == "105SF":
        return _sf_get_uuid_index(doc, fmap)["all_uuids"]
    out: set[str] = set()
    for ent in doc["Records_Type"]:
        for row in doc[f"Values_{ent}"]:
            if row:
                out.add(row[0])
    return out


def sf_core_add_record(
    doc: dict[str, Any],
    entity: str,
    record: dict[str, Any],
    *,
    record_uuid: str | None = None,
    field_map: dict[str, Any] | None = None,
    enforce_fk: bool = True,
) -> str | int:
    """
    Append a dense row to Values_<entity>.
    Returns assigned record_uuid (str) for 105SF, or appended row index (int) for 104SF.
    """
    fmap = _ensure_field_map(doc, field_map)
    ent_meta = fmap["by_entity"].get(entity)
    if ent_meta is None:
        raise SFCoreError(f"Unknown entity '{entity}'.", code=E_INVALID_RECORDS_TYPE)

    unknown = set(record.keys()) - set(ent_meta["by_name_row"].keys())
    if unknown:
        raise SFCoreError(f"Unknown fields for '{entity}': {sorted(unknown)}", code=E_INVALID_FIELDS)

    is_105sf = fmap["format_version"] == "105SF"
    row: list[Any] = [None] * ent_meta["row_width"]
    col_types = ent_meta["by_col_type"]

    rec_id: str | None = None
    uuid_idx: dict[str, Any] | None = None
    if is_105sf:
        if record_uuid is not None and not _is_valid_uuid4(record_uuid):
            raise SFCoreError(f"Invalid UUIDv4 record_uuid '{record_uuid}'.", code=E_RECORD_NOT_FOUND)
        rec_id = record_uuid or str(uuid.uuid4())
        uuid_idx = _sf_get_uuid_index(doc, fmap)
        if rec_id in uuid_idx["all_uuids"]:
            raise SFCoreError(f"Duplicate document-wide record_uuid '{rec_id}'.", code=E_SF_DUPLICATE_RECORD_UUID)
        row[0] = rec_id

    for k, v in record.items():
        col_idx = ent_meta["by_name_row"][k]
        expected_type = col_types[col_idx]
        if not _matches_type(v, expected_type):
            raise SFCoreError(
                f"Type mismatch on '{entity}.{k}': expected {expected_type}, got {type(v).__name__}.",
                code=E_TYPE_MISMATCH,
            )
        if is_105sf and enforce_fk and col_idx in ent_meta["fk_fields"] and v is not None:
            target_ent, _ = ent_meta["fk_fields"][col_idx]
            if v not in uuid_idx["by_entity"].get(target_ent, set()):
                raise SFCoreError(
                    f"Dangling FK on '{entity}.{k}': '{v}' not found in '{target_ent}'.",
                    code=E_MFDB_FK_UNRESOLVED,
                )
        row[col_idx] = v

    doc[f"Values_{entity}"].append(row)
    if is_105sf and uuid_idx is not None and rec_id is not None:
        uuid_idx["all_uuids"].add(rec_id)
        uuid_idx["by_entity"][entity].add(rec_id)
        uuid_idx["counts"] = tuple(len(doc[f"Values_{e}"]) for e in doc["Records_Type"])
    return rec_id if is_105sf else (len(doc[f"Values_{entity}"]) - 1)


def sf_core_get_records(
    doc: dict[str, Any],
    entity: str,
    predicate: Callable[[dict[str, Any]], bool] | None = None,
    *,
    field_map: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Read records for `entity` as dicts (includes 'record_uuid' for 105SF)."""
    fmap = _ensure_field_map(doc, field_map)
    ent_meta = fmap["by_entity"].get(entity)
    if ent_meta is None:
        raise SFCoreError(f"Unknown entity '{entity}'.", code=E_INVALID_RECORDS_TYPE)

    is_105sf = fmap["format_version"] == "105SF"
    cols = ent_meta["by_name_row"]
    results: list[dict[str, Any]] = []
    for row in doc[f"Values_{entity}"]:
        item: dict[str, Any] = {"record_uuid": row[0]} if is_105sf else {}
        for col_name, col_idx in cols.items():
            item[col_name] = row[col_idx]
        if predicate is None or predicate(item):
            results.append(item)
    return results


def sf_core_get_by_uuid(
    doc: dict[str, Any],
    entity: str,
    record_uuid: str,
    *,
    field_map: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Return a single 105SF record dict by (entity, record_uuid), or None."""
    fmap = _ensure_field_map(doc, field_map)
    if fmap["format_version"] != "105SF":
        raise SFCoreError("sf_core_get_by_uuid requires Format_Version '105SF'.", code=E_INVALID_VERSION)
    ent_meta = fmap["by_entity"].get(entity)
    if ent_meta is None:
        raise SFCoreError(f"Unknown entity '{entity}'.", code=E_INVALID_RECORDS_TYPE)

    cols = ent_meta["by_name_row"]
    for row in doc[f"Values_{entity}"]:
        if row[0] == record_uuid:
            item: dict[str, Any] = {"record_uuid": row[0]}
            for col_name, col_idx in cols.items():
                item[col_name] = row[col_idx]
            return item
    return None


def sf_core_update_record(
    doc: dict[str, Any],
    entity: str,
    record_uuid: str,
    updates: dict[str, Any],
    *,
    field_map: dict[str, Any] | None = None,
    enforce_fk: bool = True,
) -> bool:
    """Update fields on an existing 105SF record in-place (atomic per record). Returns True if found."""
    fmap = _ensure_field_map(doc, field_map)
    if fmap["format_version"] != "105SF":
        raise SFCoreError("sf_core_update_record requires Format_Version '105SF'.", code=E_INVALID_VERSION)
    ent_meta = fmap["by_entity"].get(entity)
    if ent_meta is None:
        raise SFCoreError(f"Unknown entity '{entity}'.", code=E_INVALID_RECORDS_TYPE)

    unknown = set(updates.keys()) - set(ent_meta["by_name_row"].keys())
    if unknown:
        raise SFCoreError(f"Unknown fields for '{entity}': {sorted(unknown)}", code=E_INVALID_FIELDS)

    col_types = ent_meta["by_col_type"]
    uuid_idx = _sf_get_uuid_index(doc, fmap) if enforce_fk else None
    for k, v in updates.items():
        col_idx = ent_meta["by_name_row"][k]
        expected_type = col_types[col_idx]
        if not _matches_type(v, expected_type):
            raise SFCoreError(
                f"Type mismatch on '{entity}.{k}': expected {expected_type}, got {type(v).__name__}.",
                code=E_TYPE_MISMATCH,
            )
        if enforce_fk and col_idx in ent_meta["fk_fields"] and v is not None:
            target_ent, _ = ent_meta["fk_fields"][col_idx]
            if v not in uuid_idx["by_entity"].get(target_ent, set()):
                raise SFCoreError(
                    f"Dangling FK on '{entity}.{k}': '{v}' not found in '{target_ent}'.",
                    code=E_MFDB_FK_UNRESOLVED,
                )

    for row in doc[f"Values_{entity}"]:
        if row[0] == record_uuid:
            for k, v in updates.items():
                row[ent_meta["by_name_row"][k]] = v
            return True
    return False


def sf_core_delete_record(
    doc: dict[str, Any],
    entity: str,
    record_uuid: str,
    *,
    field_map: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Atomically delete (entity, record_uuid) in memory on a 105SF document with FK
    cascade/restrict/null enforcement and deterministic cycle breaking.
    If any restrict or cycle error occurs, `doc` is completely untouched.
    """
    fmap = _ensure_field_map(doc, field_map)
    if fmap["format_version"] != "105SF":
        raise SFCoreError("sf_core_delete_record requires Format_Version '105SF'.", code=E_INVALID_VERSION)
    if entity not in fmap["by_entity"]:
        raise SFCoreError(f"Unknown entity '{entity}'.", code=E_INVALID_RECORDS_TYPE)
    if record_uuid not in _entity_uuid_set(doc, entity, fmap):
        raise SFCoreError(f"Record '{record_uuid}' not found in '{entity}'.", code=E_RECORD_NOT_FOUND)

    # Phase 1: Iterative two-pass plan (stack-safe, deterministic cycle breaking, diamond-safe restrict)
    to_delete: set[tuple[str, str]] = set()
    to_nullify: list[tuple[str, str, int, str]] = []
    pending_restricts: list[tuple[str, str, str, str, str]] = []
    visiting: set[tuple[str, str]] = set()
    reverse_fks = fmap["reverse_fks"]

    # Build reverse FK lookup index for O(1) child lookup per parent UUID during cascade
    rev_rows_by_edge: dict[tuple[str, int], dict[str, list[str]]] = {}
    for target_ent, edges in reverse_fks.items():
        for child_ent, col_idx, _action, _f_name in edges:
            edge_key = (child_ent, col_idx)
            if edge_key not in rev_rows_by_edge:
                idx_map: dict[str, list[str]] = {}
                for crow in doc[f"Values_{child_ent}"]:
                    fk_val = crow[col_idx]
                    if fk_val is not None:
                        idx_map.setdefault(fk_val, []).append(crow[0])
                rev_rows_by_edge[edge_key] = idx_map

    # Iterative DFS with explicit ENTER(0) / EXIT(1) frames
    stack: list[tuple[int, str, str]] = [(0, entity, record_uuid)]
    while stack:
        phase, cur_ent, cur_uuid = stack.pop()
        node = (cur_ent, cur_uuid)
        if phase == 1:
            visiting.discard(node)
            continue
        if node in visiting:
            raise SFCascadeCycleError(f"FK cascade cycle detected involving ({cur_ent}, {cur_uuid}).")
        if node in to_delete:
            continue

        visiting.add(node)
        to_delete.add(node)
        stack.append((1, cur_ent, cur_uuid))

        cascade_children: list[tuple[str, str]] = []
        for child_ent, col_idx, action, f_name in reverse_fks.get(cur_ent, ()):
            child_uuids = rev_rows_by_edge.get((child_ent, col_idx), {}).get(cur_uuid, ())
            for child_uuid in child_uuids:
                if action == "restrict":
                    pending_restricts.append((child_ent, child_uuid, f_name, cur_ent, cur_uuid))
                elif action == "cascade":
                    cascade_children.append((child_ent, child_uuid))
                elif action == "null":
                    to_nullify.append((child_ent, child_uuid, col_idx, f_name))

        for c_ent, c_uuid in reversed(cascade_children):
            stack.append((0, c_ent, c_uuid))

    # Pass 2: Enforce restrict constraints only after full cascade closure is computed
    for child_ent, child_uuid, f_name, cur_ent, cur_uuid in pending_restricts:
        if (child_ent, child_uuid) not in to_delete:
            raise SFCoreError(
                f"FK restrict violation: '{child_ent}.{f_name}' on record '{child_uuid}' "
                f"references '{cur_ent}' record '{cur_uuid}'.",
                code=E_MFDB_FK_RESTRICT_VIOLATION,
            )

    # Phase 2: Commit atomically in memory
    deleted_by_entity: dict[str, set[str]] = {}
    for del_ent, del_uuid in to_delete:
        deleted_by_entity.setdefault(del_ent, set()).add(del_uuid)

    applied_nulls: list[tuple[str, str, str]] = []
    null_index: dict[tuple[str, str], list[tuple[int, str]]] = {}
    for child_ent, child_uuid, col_idx, f_name in to_nullify:
        if (child_ent, child_uuid) not in to_delete:
            null_index.setdefault((child_ent, child_uuid), []).append((col_idx, f_name))

    for ent in doc["Records_Type"]:
        del_set = deleted_by_entity.get(ent)
        new_rows: list[list[Any]] = []
        for row in doc[f"Values_{ent}"]:
            if del_set and row[0] in del_set:
                continue
            null_cols = null_index.get((ent, row[0]))
            if null_cols:
                for col_idx, f_name in null_cols:
                    row[col_idx] = None
                    applied_nulls.append((ent, row[0], f_name))
            new_rows.append(row)
        doc[f"Values_{ent}"] = new_rows

    fmap.pop("_uuid_index", None)
    return {
        "deleted": {ent: sorted(uuids) for ent, uuids in deleted_by_entity.items()},
        "nullified": applied_nulls,
    }


def sf_core_load_file(path: str | Path, *, validate: bool = True) -> dict[str, Any]:
    from lib_bejson_Core_sf_validator import _reject_non_finite_json_constant
    try:
        with Path(path).open("r", encoding="utf-8") as fh:
            doc = json.load(fh, parse_constant=_reject_non_finite_json_constant)
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
        raise SFCoreError(f"Failed to read/parse SF file: {exc}", code=E_INVALID_JSON) from exc
    if validate:
        res = validate_sf_document(doc, persisted=True)
        if not res.valid:
            summary = "; ".join(f"{e.code}: {e.message}" for e in res.errors)
            raise SFCoreError(f"Validation failed: {summary}", code=res.errors[0].code)
    sf_core_get_field_map(doc)  # born warm
    return doc


def sf_core_atomic_write(path: str | Path, doc: dict[str, Any], *, validate: bool = True) -> None:
    if validate:
        res = validate_sf_document(doc)
        if not res.valid:
            summary = "; ".join(f"{e.code}: {e.message}" for e in res.errors)
            raise SFCoreError(f"Refusing to write invalid SF document: {summary}", code=res.errors[0].code)
    clean_doc = sf_core_serialize(doc)
    if _shared_atomic_write is not None:
        _shared_atomic_write(str(path), clean_doc)
    else:
        _fallback_atomic_write(path, clean_doc)
