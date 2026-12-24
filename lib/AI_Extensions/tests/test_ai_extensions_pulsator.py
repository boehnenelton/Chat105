"""
Tests for Lib_PY/AI_Extensions Pulsator tools and pre_pulsator_inbox plugin.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

_EXT_ROOT = Path(__file__).resolve().parent.parent
_LIB_PY = _EXT_ROOT.parent
for _p in (
    _EXT_ROOT / "tool_pulsator_ops",
    _EXT_ROOT / "pre_pulsator_inbox",
    _LIB_PY / "Pulsator",
    _LIB_PY / "AI_Core",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from lib_bejson_AI_Core_validator import validate_family
from lib_bejson_AI_Extensions_pre_pulsator_inbox import PrePulsatorInboxPlugin
from lib_bejson_AI_Extensions_pulsator_tools import (
    PULSATOR_TOOL_NAMES,
    build_pulsator_tool_declarations,
    handle_pulsator_tool_call,
)
from lib_bejson_Pulsator_core import KillswitchGuard, PulsatorBus


class PulsatorAIExtensionsTests(unittest.TestCase):
    def test_flat_interactions_tool_declarations(self) -> None:
        decls = build_pulsator_tool_declarations()
        names = {d["name"] for d in decls}
        self.assertEqual(names, PULSATOR_TOOL_NAMES)
        for d in decls:
            self.assertEqual(d["type"], "function")
            params = d["parameters"]
            self.assertNotIn("additionalProperties", params)
            self.assertNotIn("$schema", params)

    def test_tool_handlers_and_pre_inbox_plugin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bus_path = Path(tmp) / "pulsator_bus.105sf.bejson"
            ks_path = Path(tmp) / "pulsator_killswitch.105a.bejson"
            bus = PulsatorBus(bus_path)
            ks = KillswitchGuard(ks_path)
            bus.ensure_initialized()
            ks.ensure_initialized(default_mode="RUN")
            bus.register_channel("chat105", "chat")
            bus.register_channel("ai_core", "ai")

            res_sig = handle_pulsator_tool_call(
                "pulsator_dispatch_signal",
                {"target_channel": "ai_core", "signal_type": "SUMMARY", "message": "Check inbox"},
                bus=bus,
                killswitch=ks,
            )
            self.assertTrue(res_sig["ok"])

            res_task = handle_pulsator_tool_call(
                "pulsator_enqueue_task",
                {"channel_key": "ai_core", "action": "digest", "summary": "Run digest", "priority": 2},
                bus=bus,
                killswitch=ks,
            )
            self.assertTrue(res_task["ok"])

            res_status = handle_pulsator_tool_call("pulsator_status", {}, bus=bus, killswitch=ks)
            self.assertTrue(res_status["ok"])
            self.assertEqual(res_status["snapshot"]["killswitch_mode"], "RUN")

            # Dispatch a reply signal back to chat105 and verify PrePulsatorInboxPlugin hydrates it
            bus.dispatch_signal("ai_core", "DIGEST_DONE", {"result": "All green"}, target_channel_key="chat105")
            plugin = PrePulsatorInboxPlugin()
            payload = {
                "pulsator_bus_path": str(bus_path),
                "pulsator_killswitch_path": str(ks_path),
                "pulsator_channel": "chat105",
            }
            out = plugin.process(payload)
            self.assertEqual(out["pulsator_inbox"]["pending_count"], 1)
            self.assertEqual(out["pulsator_inbox"]["killswitch_mode"], "RUN")

    def test_ai_extensions_family_validator_zero_violations(self) -> None:
        report = validate_family(_EXT_ROOT, "AI_Extensions")
        self.assertEqual(report.violations, [], f"Violations: {report.violations}")


if __name__ == "__main__":
    unittest.main()
