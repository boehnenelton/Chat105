"""
Library:         test_legacy_104db_and_upgrade_suite.py
Family:          Core
Module Purpose:  Full-spectrum verification suite for isolated legacy DB modules
                 (lib_bejson_Core_legacy_104db_core.py, lib_bejson_Core_legacy_104db_validator.py,
                 lib_bejson_Core_bejson_104db_parser.py), Core delegation boundaries, and
                 104db / 105db / 104SF -> 105SF upgrade paths + failure rollback guarantees.
Version:         1.0.0
Release_Version: 310
Date:            2026-12-06
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   d26e9b03-2c9d-4f46-be78-0b3a9d1c4f67
"""
from __future__ import annotations

import base64
import copy
import json
import sys
import tempfile
import unittest
import uuid
import warnings
from pathlib import Path

_CORE_DIR = Path(__file__).resolve().parent.parent
if str(_CORE_DIR) not in sys.path:
    sys.path.insert(0, str(_CORE_DIR))

from lib_bejson_Core_bejson_104db_parser import (  # noqa: E402
    extract_raw_json,
    parse_bejson_104db_doc,
    unpack_bejson_104db_to_dir,
)
from lib_bejson_Core_bejson_core import bejson_core_create_104db  # noqa: E402
from lib_bejson_Core_bejson_errors import (  # noqa: E402
    E_DUPLICATE_FIELD_NAME,
    E_DUPLICATE_FIELD_UUID,
    E_FIELD_INTEGRITY_MISMATCH,
    E_FORMAT_UNSUPPORTED,
    E_INVALID_FIELDS,
    E_INVALID_RECORD_TYPE_PARENT,
    E_INVALID_RECORDS_TYPE,
    E_INVALID_VALUES,
    E_INVALID_VERSION,
    E_RECORD_LENGTH_MISMATCH,
    E_RECORD_NOT_FOUND,
    E_RESERVED_KEY_COLLISION,
    E_TYPE_MISMATCH,
    E_UPGRADE_VALIDATION_FAILED,
)
from lib_bejson_Core_bejson_upgrade import (  # noqa: E402
    BEJSONUpgradeError,
    bejson_core_upgrade_to_105sf,
    bejson_core_upgrade_to_105sf_dry_run,
)
from lib_bejson_Core_bejson_validator import validate_bejson  # noqa: E402
from lib_bejson_Core_legacy_104db_core import (  # noqa: E402
    DBCoreError,
    db_core_add_record,
    db_core_atomic_write,
    db_core_create_104db,
    db_core_get_field_map,
    db_core_get_records,
    db_core_load_file,
)
from lib_bejson_Core_legacy_104db_validator import (  # noqa: E402
    db_validator_row_col,
    validate_db_document,
    validate_db_file,
)
from lib_bejson_Core_sf_validator import validate_sf_document  # noqa: E402


def _make_104db() -> dict:
    return db_core_create_104db(
        ["ProjectMeta", "FileContent"],
        [
            {"name": "Record_Type_Parent", "type": "string"},
            {"name": "project_name", "type": "string", "Record_Type_Parent": "ProjectMeta"},
            {"name": "version", "type": "string", "Record_Type_Parent": "ProjectMeta"},
            {"name": "file_path", "type": "string", "Record_Type_Parent": "FileContent"},
            {"name": "file_name", "type": "string", "Record_Type_Parent": "FileContent"},
            {"name": "content", "type": "string", "Record_Type_Parent": "FileContent"},
            {"name": "is_binary", "type": "boolean", "Record_Type_Parent": "FileContent"},
        ],
        [
            ["ProjectMeta", "DemoApp", "1.0.0", None, None, None, None],
            ["FileContent", None, None, "README.md", "README.md", "Hello SF", False],
        ],
    )


def _make_105db() -> tuple[dict, dict[str, str]]:
    ids = {
        "fu_rtp": str(uuid.uuid4()),
        "fu_name": str(uuid.uuid4()),
        "fu_path": str(uuid.uuid4()),
        "fu_size": str(uuid.uuid4()),
        "ru_meta": str(uuid.uuid4()),
        "ru_file": str(uuid.uuid4()),
    }
    doc = {
        "Format": "BEJSON",
        "Format_Version": "105db",
        "Format_Creator": "Elton Boehnen",
        "Records_Type": ["ProjectMeta", "FileContent"],
        "Fields": [
            {"name": "Record_Type_Parent", "type": "string", "field_uuid": ids["fu_rtp"]},
            {"name": "project_name", "type": "string", "Record_Type_Parent": "ProjectMeta", "field_uuid": ids["fu_name"]},
            {"name": "file_path", "type": "string", "Record_Type_Parent": "FileContent", "field_uuid": ids["fu_path"]},
            {"name": "byte_size", "type": "integer", "Record_Type_Parent": "FileContent", "field_uuid": ids["fu_size"]},
        ],
        "Values": [
            ["ProjectMeta", ids["ru_meta"], "Demo105", None, None],
            ["FileContent", ids["ru_file"], None, "src/app.py", 1024],
        ],
    }
    return doc, ids


class TestLegacy104DBValidatorAndCore(unittest.TestCase):
    def test_104db_and_105db_validation_matrix(self) -> None:
        d104 = _make_104db()
        self.assertTrue(validate_db_document(d104).valid)
        self.assertTrue(validate_bejson(d104).valid)

        d105, _ = _make_105db()
        self.assertTrue(validate_db_document(d105).valid)
        self.assertTrue(validate_bejson(d105).valid)

        # DeprecationWarning emitted when warn_deprecated=True
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            validate_db_document(d104, warn_deprecated=True)
            self.assertTrue(any(issubclass(w.category, DeprecationWarning) for w in caught))

        # Multi-owner Record_Type_Parent list supported
        shared = copy.deepcopy(d104)
        shared["Fields"].append(
            {"name": "special_flag", "type": "string", "Record_Type_Parent": ["ProjectMeta", "FileContent"]}
        )
        for row in shared["Values"]:
            row.append("ok")
        self.assertTrue(validate_db_document(shared).valid)
        self.assertTrue(validate_bejson(shared).valid)

        # Invalid version
        bad = copy.deepcopy(d104)
        bad["Format_Version"] = "105SF"
        self.assertIn(E_INVALID_VERSION, [e.code for e in validate_db_document(bad).errors])

        # Fewer than 2 Records_Type
        bad = copy.deepcopy(d104)
        bad["Records_Type"] = ["ProjectMeta"]
        self.assertIn(E_INVALID_RECORDS_TYPE, [e.code for e in validate_db_document(bad).errors])

        # Custom top-level key forbidden; Parent_Hierarchy allowed
        bad = copy.deepcopy(d104)
        bad["Custom_Key"] = 1
        self.assertIn(E_RESERVED_KEY_COLLISION, [e.code for e in validate_db_document(bad).errors])
        ok_ph = copy.deepcopy(d104)
        ok_ph["Parent_Hierarchy"] = "../manifest.bejson"
        self.assertTrue(validate_db_document(ok_ph).valid)

        # First field must be Record_Type_Parent
        bad = copy.deepcopy(d104)
        bad["Fields"][0]["name"] = "wrong"
        self.assertIn(E_INVALID_RECORD_TYPE_PARENT, [e.code for e in validate_db_document(bad).errors])

        # Invalid row discriminator
        bad = copy.deepcopy(d104)
        bad["Values"][0][0] = "Ghost"
        self.assertIn(E_INVALID_RECORD_TYPE_PARENT, [e.code for e in validate_db_document(bad).errors])

        # Row length mismatch & symbolic error code through validate_bejson delegation
        bad = copy.deepcopy(d105)
        bad["Values"][0] = bad["Values"][0][:-1]
        self.assertIn(E_RECORD_LENGTH_MISMATCH, [e.code for e in validate_db_document(bad).errors])
        v_res = validate_bejson(bad)
        self.assertFalse(v_res.valid)
        self.assertTrue(any("E_RECORD_LENGTH_MISMATCH" in e for e in v_res.errors))

        # 105db UUID integrity checks
        bad = copy.deepcopy(d105)
        bad["Fields"][1]["field_uuid"] = ""
        self.assertIn(E_FIELD_INTEGRITY_MISMATCH, [e.code for e in validate_db_document(bad).errors])

        bad = copy.deepcopy(d105)
        bad["Fields"][2]["field_uuid"] = bad["Fields"][1]["field_uuid"]
        self.assertIn(E_DUPLICATE_FIELD_UUID, [e.code for e in validate_db_document(bad).errors])

        bad = copy.deepcopy(d105)
        bad["Values"][0][1] = None
        self.assertIn(E_RECORD_NOT_FOUND, [e.code for e in validate_db_document(bad).errors])

        bad = copy.deepcopy(d105)
        bad["Values"][1][1] = bad["Values"][0][1]
        self.assertIn(E_INVALID_VALUES, [e.code for e in validate_db_document(bad).errors])

        # Type mismatch (bool is not integer)
        bad = copy.deepcopy(d105)
        bad["Values"][1][4] = True
        self.assertIn(E_TYPE_MISMATCH, [e.code for e in validate_db_document(bad).errors])

        # Duplicate field name in 105db
        bad = copy.deepcopy(d105)
        bad["Fields"][2]["name"] = "project_name"
        self.assertIn(E_DUPLICATE_FIELD_NAME, [e.code for e in validate_db_document(bad).errors])

    def test_legacy_db_core_crud_and_delegation(self) -> None:
        # bejson_core_create_104db delegates to legacy_104db_core
        delegated = bejson_core_create_104db(["A", "B"], [{"name": "Record_Type_Parent", "type": "string"}], [])
        self.assertEqual(delegated["Format_Version"], "104db")

        self.assertEqual(db_validator_row_col("104db", 2), 2)
        self.assertEqual(db_validator_row_col("105db", 0), 0)
        self.assertEqual(db_validator_row_col("105db", 2), 3)

        d105, ids = _make_105db()
        fmap = db_core_get_field_map(d105)
        self.assertEqual(fmap["row_width"], 5)
        self.assertEqual(fmap["by_uuid"][ids["fu_size"]], 4)

        idx = db_core_add_record(d105, "FileContent", {"file_path": "lib.py", "byte_size": 512})
        self.assertEqual(idx, 2)
        # Non-owner column (project_name at col 2) is null-padded
        self.assertIsNone(d105["Values"][2][2])

        files = db_core_get_records(d105, "FileContent", lambda r: r["byte_size"] >= 512)
        self.assertEqual(len(files), 2)
        self.assertNotIn("project_name", files[0])

        with self.assertRaises(DBCoreError):
            db_core_add_record(d105, "UnknownEntity", {})
        with self.assertRaises(DBCoreError):
            db_core_add_record(d105, "FileContent", {"unknown_col": 1})

        # Disk atomic write & load round-trip
        with tempfile.TemporaryDirectory(prefix="leg104_") as tmpdir:
            p = Path(tmpdir) / "legacy.105db.bejson"
            db_core_atomic_write(p, d105)
            self.assertTrue(validate_db_file(p).valid)
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                loaded = db_core_load_file(p)
                self.assertTrue(any(issubclass(w.category, DeprecationWarning) for w in caught))
            self.assertEqual(len(loaded["Values"]), 3)

    def test_104db_parser_shim_extract_and_unpack_security(self) -> None:
        d104 = _make_104db()
        raw_bin = base64.b64encode(b"\x00\x01\x02BIN").decode("ascii")
        db_core_add_record(
            d104,
            "FileContent",
            {"file_path": "bin/data.bin", "file_name": "data.bin", "content": raw_bin, "is_binary": True},
        )
        wrapped = "Here is your file:\n```json\n" + json.dumps(d104) + "\n```\nThanks!"
        self.assertTrue(extract_raw_json(wrapped).startswith("{"))

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            parsed = parse_bejson_104db_doc(wrapped)
            self.assertTrue(any(issubclass(w.category, DeprecationWarning) for w in caught))

        with tempfile.TemporaryDirectory(prefix="unpack_") as tmpdir:
            meta, count = unpack_bejson_104db_to_dir(parsed, tmpdir)
            self.assertEqual(meta["project_name"], "DemoApp")
            self.assertEqual(count, 2)
            self.assertEqual((Path(tmpdir) / "README.md").read_text(encoding="utf-8"), "Hello SF")
            self.assertEqual((Path(tmpdir) / "bin" / "data.bin").read_bytes(), b"\x00\x01\x02BIN")

            # Path traversal attempt must fail loudly
            evil = copy.deepcopy(parsed)
            evil["Values"][1][3] = "../../escape.txt"
            with self.assertRaises(ValueError):
                unpack_bejson_104db_to_dir(evil, tmpdir)


class TestUpgradeTo105SF(unittest.TestCase):
    def test_upgrade_104db_to_105sf_dry_run_and_atomic_swap(self) -> None:
        d104 = _make_104db()
        dry = bejson_core_upgrade_to_105sf_dry_run(d104, "virtual.104db.bejson")
        self.assertTrue(dry["validation_pass"])
        self.assertEqual(dry["entity_count"], 2)
        self.assertEqual(dry["field_counts"], {"ProjectMeta": 2, "FileContent": 4})
        self.assertEqual(dry["record_counts"], {"ProjectMeta": 1, "FileContent": 1})

        with tempfile.TemporaryDirectory(prefix="upg104db_") as tmpdir:
            src = Path(tmpdir) / "proj.104db.bejson"
            orig_text = json.dumps(d104, indent=2)
            src.write_text(orig_text, encoding="utf-8")

            upgraded = bejson_core_upgrade_to_105sf(d104, str(src))
            self.assertEqual(upgraded["Format_Version"], "105SF")
            self.assertTrue(validate_sf_document(upgraded).valid)
            # Backup is byte-identical to original
            bak = Path(tmpdir) / "Backups" / "proj.104db.bejson.legacy.bak"
            self.assertTrue(bak.exists())
            self.assertEqual(bak.read_text(encoding="utf-8"), orig_text)
            # Active file is now valid 105SF
            on_disk = json.loads(src.read_text(encoding="utf-8"))
            self.assertEqual(on_disk["Format_Version"], "105SF")
            self.assertEqual(len(on_disk["Values_ProjectMeta"][0]), 3)  # [uuid, project_name, version]
            self.assertEqual(len(on_disk["Values_FileContent"][0]), 5)  # [uuid, file_path, file_name, content, is_binary]

    def test_upgrade_105db_to_105sf_preserves_uuids_and_strips_nulls(self) -> None:
        d105, ids = _make_105db()
        upgraded = bejson_core_upgrade_to_105sf(d105)
        self.assertTrue(validate_sf_document(upgraded).valid)
        self.assertEqual(upgraded["Fields_ProjectMeta"][0]["field_uuid"], ids["fu_name"])
        self.assertEqual(upgraded["Fields_FileContent"][0]["field_uuid"], ids["fu_path"])
        self.assertEqual(upgraded["Fields_FileContent"][1]["field_uuid"], ids["fu_size"])
        self.assertEqual(upgraded["Values_ProjectMeta"][0], [ids["ru_meta"], "Demo105"])
        self.assertEqual(upgraded["Values_FileContent"][0], [ids["ru_file"], "src/app.py", 1024])

    def test_upgrade_104sf_to_105sf(self) -> None:
        d104sf = {
            "Format": "BEJSON",
            "Format_Version": "104SF",
            "Format_Creator": "Elton Boehnen",
            "Records_Type": ["ENTITY1", "ENTITY_TEST2"],
            "Fields_ENTITY1": [{"name": "col1", "type": "string"}],
            "Values_ENTITY1": [["v1"], ["v2"]],
            "Fields_ENTITY_TEST2": [{"name": "col2", "type": "integer"}],
            "Values_ENTITY_TEST2": [[10], [20]],
        }
        upgraded = bejson_core_upgrade_to_105sf(d104sf)
        self.assertTrue(validate_sf_document(upgraded).valid)
        self.assertEqual(len(upgraded["Values_ENTITY1"]), 2)
        self.assertEqual(upgraded["Values_ENTITY1"][0][1], "v1")
        self.assertEqual(upgraded["Values_ENTITY_TEST2"][1][1], 20)

    def test_upgrade_rejects_unsupported_and_invalid_sources_without_touching_disk(self) -> None:
        # Single-entity 104 rejected with E_FORMAT_UNSUPPORTED
        single_104 = {
            "Format": "BEJSON",
            "Format_Version": "104",
            "Format_Creator": "Elton Boehnen",
            "Records_Type": ["OnlyOne"],
            "Fields": [{"name": "x", "type": "string"}],
            "Values": [["a"]],
        }
        with self.assertRaises(BEJSONUpgradeError) as ctx:
            bejson_core_upgrade_to_105sf(single_104)
        self.assertEqual(ctx.exception.code, E_FORMAT_UNSUPPORTED)

        # Invalid 104db leaves disk completely untouched
        bad_104db = _make_104db()
        bad_104db["Values"][0][0] = "InvalidEntity"
        with tempfile.TemporaryDirectory(prefix="upg_fail_") as tmpdir:
            src = Path(tmpdir) / "broken.104db.bejson"
            orig = json.dumps(bad_104db)
            src.write_text(orig, encoding="utf-8")
            with self.assertRaises(BEJSONUpgradeError) as ctx:
                bejson_core_upgrade_to_105sf(bad_104db, str(src))
            self.assertEqual(ctx.exception.code, E_UPGRADE_VALIDATION_FAILED)
            self.assertEqual(src.read_text(encoding="utf-8"), orig)
            self.assertFalse((Path(tmpdir) / "Backups").exists())


if __name__ == "__main__":
    unittest.main()
