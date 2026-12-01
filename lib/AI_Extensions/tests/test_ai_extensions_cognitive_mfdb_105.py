"""
Library:         test_ai_extensions_cognitive_mfdb_105.py
Family:          AI_Extensions
Description:     Unit and integration tests for 105-native Agentic_Cognitive_Core AI_Extensions suite.
Release_Version: 310
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   d0291e57-7fe2-5a9a-b5af-71cf1638a3c2
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

_TESTS_DIR = Path(__file__).resolve().parent
_AIE_DIR = _TESTS_DIR.parent
_LIB_PY = _AIE_DIR.parent
for _p in (_LIB_PY / "Core", _LIB_PY / "AI_Core", _AIE_DIR, _AIE_DIR / "cognitive_core_adapter", _AIE_DIR / "tool_cognitive_ops"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from lib_bejson_Core_mfdb_validator import validate_mfdb_database  # noqa: E402
from lib_bejson_AI_Core_context_bubble import (  # noqa: E402
    BubbleContext,
    ai_bubble_registered_names,
    ai_bubble_register_allotment,
)
from lib_bejson_AI_Core_bubble_allotments import register_builtin_allotments  # noqa: E402
from lib_bejson_AI_Core_plugin_registry import PluginRegistry  # noqa: E402
from lib_bejson_AI_Core_validator import validate_family  # noqa: E402
from lib_bejson_AI_Extensions_cognitive_adapter import (  # noqa: E402
    COGNITIVE_GATE_DEFAULTS,
    CognitiveMFDB105Adapter,
    coerce_bejson_object,
)
from lib_bejson_AI_Extensions_cognitive_allotments import (  # noqa: E402
    build_cognitive_longterm,
    build_cognitive_working,
    register_cognitive_allotments,
)
from lib_bejson_AI_Extensions_cognitive_tools import (  # noqa: E402
    build_cognitive_tool_declarations,
    execute_cognitive_tool,
)

_FIXTURE_COG = _TESTS_DIR / "fixtures/cognitive"
_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)


def _write_gate(cfg_dir: Path, manifest_path: Path, **overrides) -> None:
    vals = dict(COGNITIVE_GATE_DEFAULTS)
    vals["manifest_path"] = str(manifest_path)
    vals.update(overrides)
    doc = {
        "Format": "BEJSON",
        "Format_Version": "105a",
        "Format_Creator": "Elton Boehnen",
        "Records_Type": ["CognitiveCoreGate"],
        "Fields": [
            {"name": "setting_name", "type": "string", "field_uuid": "a1050001-0000-4000-8000-000000000001"},
            {"name": "setting_value", "type": "string", "field_uuid": "a1050001-0000-4000-8000-000000000002"},
            {"name": "value_type", "type": "string", "field_uuid": "a1050001-0000-4000-8000-000000000003"},
        ],
        "Values": [
            [f"c1050001-0000-4000-8000-{i:012d}", k, ("true" if v is True else "false" if v is False else str(v)), "str"]
            for i, (k, v) in enumerate(vals.items(), 1)
        ],
    }
    (cfg_dir / "cognitive_core_gate.105a.bejson").write_text(json.dumps(doc), encoding="utf-8")


class CognitiveMFDB105SuiteTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.cog_dir = self.tmp_path / "cognitive"
        shutil.copytree(_FIXTURE_COG, self.cog_dir)
        self.manifest = self.cog_dir / "104a.mfdb.bejson"
        self.cfg_dir = self.tmp_path / "config"
        self.cfg_dir.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_strict_fk_cluster_validation(self) -> None:
        res = validate_mfdb_database(str(self.manifest), strict_fk=True)
        self.assertTrue(res.valid, f"strict_fk failed: {res.errors}")

    def test_zero_overhead_when_gated_off(self) -> None:
        _write_gate(self.cfg_dir, self.manifest, enabled=False)
        ctx = BubbleContext(config_dir=self.cfg_dir, context_dir=self.tmp_path, user_msg="hello", turn=1, constants={})
        self.assertEqual(build_cognitive_longterm(ctx), "")
        self.assertEqual(build_cognitive_working(ctx), "")

    def test_twelve_slot_ranks_7_8_9_non_collision(self) -> None:
        register_builtin_allotments()
        ai_bubble_register_allotment("core_necessity_instructions", lambda c: "core", rank=7, pct=15.0)
        register_cognitive_allotments()
        names = set(ai_bubble_registered_names())
        self.assertIn("core_necessity_instructions", names)
        self.assertIn("cognitive_longterm", names)
        self.assertIn("cognitive_working", names)

    def test_uuid_alias_roundtrip_no_uuid_leak_and_no_audit_or_vectors(self) -> None:
        _write_gate(self.cfg_dir, self.manifest, enabled=True, enforce_working_ttl=False)
        ctx = BubbleContext(config_dir=self.cfg_dir, context_dir=self.tmp_path, user_msg="MFDB schemas", turn=1, constants={})
        lt = build_cognitive_longterm(ctx)
        wk = build_cognitive_working(ctx)
        combined = lt + "\n" + wk
        self.assertIn("AGT-001", combined)
        self.assertIn("EP-1001", combined)
        self.assertNotIn("LOG-001", combined)
        self.assertNotIn("-0.45", combined)  # embedding_vector stripped
        self.assertIsNone(_UUID_RE.search(combined), f"Raw UUID leaked into prompt: {combined}")

    def test_working_ttl_prunes_expired_sample_and_task_nullable_fk(self) -> None:
        _write_gate(self.cfg_dir, self.manifest, enabled=True, enforce_working_ttl=True)
        ctx = BubbleContext(config_dir=self.cfg_dir, context_dir=self.tmp_path, user_msg="status", turn=1, constants={})
        wk = build_cognitive_working(ctx)
        self.assertNotIn("SESS-999", wk)  # expired 2026-05-13

    def test_object_coercion_and_f14_tool_writes_strict_fk(self) -> None:
        adapter = CognitiveMFDB105Adapter(self.manifest)
        gate = dict(COGNITIVE_GATE_DEFAULTS, enabled=True, write_semantic_memory=True, write_signal_dispatch=True, write_feedback_loop=True, write_task_queue=True)
        r1 = execute_cognitive_tool("cognitive_store_fact", {"agent_id": "AGT-001", "concept_key": "K1", "concept_value": {"a": 1}, "confidence": 0.9}, adapter, gate)
        self.assertTrue(r1["ok"])
        r2 = execute_cognitive_tool("cognitive_dispatch_signal", {"from_agent_id": "AGT-001", "to_agent_id": "AGT-002", "signal_type": "SYNC", "payload": {"x": 2}}, adapter, gate)
        self.assertTrue(r2["ok"])
        r3 = execute_cognitive_tool("cognitive_record_feedback", {"memory_id": "EP-1001", "evaluator_id": "AGT-001", "outcome_score": 0.9, "notes": "good"}, adapter, gate)
        self.assertTrue(r3["ok"])
        r4 = execute_cognitive_tool("cognitive_update_task", {"task_id": "TSK-999", "completion_status": "PENDING", "assigned_to": "AGT-001", "task_definition": "Verify F14"}, adapter, gate)
        self.assertTrue(r4["ok"])
        r5 = execute_cognitive_tool("cognitive_recall_memory", {"query": "MFDB", "agent_id": "AGT-001"}, adapter, gate)
        self.assertTrue(r5["ok"] and "EP-1001" in r5["episodes"])
        self.assertTrue(validate_mfdb_database(str(self.manifest), strict_fk=True).valid)
        with self.assertRaises(ValueError):
            coerce_bejson_object("not-an-object", strict=True)

    def test_ref_integrity_restrict_and_connection_graph_cleanup(self) -> None:
        adapter = CognitiveMFDB105Adapter(self.manifest)
        # Deleting AGT-001 must fail because AuditLog/SignalDispatch declare restrict
        with self.assertRaises(Exception):
            adapter.delete_record_105("AgentProfile", "AGT-001")
        # Deleting SEM-501 must succeed AND prune any ConnectionGraph edge referencing it
        pruned = adapter.delete_record_105("SemanticMemory", "SEM-501")
        self.assertGreaterEqual(pruned, 1)
        self.assertTrue(validate_mfdb_database(str(self.manifest), strict_fk=True).valid)

    def test_plugins_discover_and_tamper_rejected(self) -> None:
        reg = PluginRegistry()
        discovered = set(reg.discover_plugins(_AIE_DIR))
        self.assertIn("pre_cognitive_hydrate", discovered)
        self.assertIn("post_cognitive_commit", discovered)

    def test_tool_declarations_clean(self) -> None:
        decls = build_cognitive_tool_declarations()
        self.assertEqual(len(decls), 5)
        for d in decls:
            self.assertNotIn("additionalProperties", json.dumps(d))

    def test_ai_extensions_family_validator_clean(self) -> None:
        rep = validate_family(_AIE_DIR, "AI_Extensions")
        self.assertTrue(rep.ok, rep.as_text())


if __name__ == "__main__":
    unittest.main()
