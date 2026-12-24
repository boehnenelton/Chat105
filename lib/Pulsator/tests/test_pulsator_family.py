"""
Tests for Lib_PY/Pulsator (BEJSON 105SF control bus + 105a fail-closed killswitch).
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

_PULSATOR_DIR = Path(__file__).resolve().parent.parent
if str(_PULSATOR_DIR) not in sys.path:
    sys.path.insert(0, str(_PULSATOR_DIR))

from lib_bejson_Pulsator_core import KillswitchGuard, PulsatorBus, PulseRunner
from lib_bejson_Pulsator_errors import E_PULSATOR_HANDLER_FAILED, PulsatorError
from lib_bejson_Pulsator_schemas import BUS_ENTITIES, create_killswitch_105a, create_pulsator_bus_105sf
from lib_bejson_Pulsator_validator import (
    validate_killswitch_doc,
    validate_killswitch_file,
    validate_pulsator_bus_doc,
    validate_pulsator_bus_file,
)


class PulsatorSchemaTests(unittest.TestCase):
    def test_105sf_bus_schema_strict_4_plus_2n(self) -> None:
        doc = create_pulsator_bus_105sf()
        self.assertEqual(doc["Format_Version"], "105SF")
        self.assertEqual(tuple(doc["Records_Type"]), BUS_ENTITIES)
        persisted_keys = [k for k in doc.keys() if not k.startswith("_")]
        self.assertEqual(len(persisted_keys), 4 + 2 * len(BUS_ENTITIES))
        ok, errs = validate_pulsator_bus_doc(doc)
        self.assertTrue(ok, f"Unexpected bus validation errors: {errs}")

    def test_105a_killswitch_schema(self) -> None:
        doc = create_killswitch_105a(default_mode="RUN")
        self.assertEqual(doc["Format_Version"], "105a")
        ok, errs = validate_killswitch_doc(doc)
        self.assertTrue(ok, f"Unexpected killswitch validation errors: {errs}")


class KillswitchGuardTests(unittest.TestCase):
    def test_missing_and_corrupt_fail_closed_to_halt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ks_path = Path(tmp) / "pulsator_killswitch.105a.bejson"
            guard = KillswitchGuard(ks_path)
            mode, reason = guard.check("ai_core")
            self.assertEqual(mode, "HALT")
            self.assertIn("FAIL_CLOSED", reason)

            ks_path.write_text("{corrupt json", encoding="utf-8")
            mode2, reason2 = guard.check("ai_core")
            self.assertEqual(mode2, "HALT")
            self.assertIn("FAIL_CLOSED", reason2)

    def test_global_overrides_channel_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ks_path = Path(tmp) / "pulsator_killswitch.105a.bejson"
            guard = KillswitchGuard(ks_path)
            guard.ensure_initialized(default_mode="RUN")
            self.assertEqual(guard.check("ai_core")[0], "RUN")

            guard.set_mode("ai_core", "PAUSE", "Maintenance")
            self.assertEqual(guard.check("ai_core")[0], "PAUSE")
            self.assertEqual(guard.check("automation")[0], "RUN")

            guard.set_mode("GLOBAL", "HALT", "Emergency stop")
            self.assertEqual(guard.check("ai_core")[0], "HALT")
            self.assertEqual(guard.check("automation")[0], "HALT")

            ok, errs = validate_killswitch_file(ks_path)
            self.assertTrue(ok, f"Killswitch file invalid: {errs}")


class PulsatorBusAndRunnerTests(unittest.TestCase):
    def test_signal_task_pause_resume_and_ring_buffer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bus_path = Path(tmp) / "pulsator_bus.105sf.bejson"
            ks_path = Path(tmp) / "pulsator_killswitch.105a.bejson"
            bus = PulsatorBus(bus_path, max_heartbeats_per_channel=3)
            ks = KillswitchGuard(ks_path)
            bus.ensure_initialized()
            ks.ensure_initialized(default_mode="RUN")

            bus.register_channel("chat105", "ui", interval_sec=10)
            bus.register_channel("ai_core", "ai", interval_sec=15)

            sig_uuid = bus.dispatch_signal(
                "chat105",
                "PROMPT_TASK",
                {"prompt": "Summarize status"},
                target_channel_key="ai_core",
            )
            task_uuid = bus.enqueue_task(
                {"action": "summarize", "profile": "default"},
                channel_key="ai_core",
                signal_uuid=sig_uuid,
                priority=1,
            )

            # First tick pauses the task for approval
            def pause_handler(ctx):
                return {"pause_reason": "Awaiting user approval", "checkpoint": {"step": 1}, "summary": "Paused task"}

            runner = PulseRunner(bus, ks, "ai_core", pause_handler, domain="ai", interval_sec=15)
            res1 = runner.run_once()
            self.assertEqual(res1.outcome, "OK")
            self.assertEqual(res1.signals_processed, 1)
            self.assertEqual(len(bus.list_paused_tasks()), 1)

            # Resume task and complete on next tick
            resumed_uuid = bus.resume_task(task_uuid)
            self.assertEqual(resumed_uuid, task_uuid)
            self.assertEqual(len(bus.list_paused_tasks()), 0)

            runner.handler = lambda ctx: {"summary": "Completed task"}
            res2 = runner.run_once()
            self.assertEqual(res2.outcome, "OK")
            self.assertEqual(res2.task_uuid, task_uuid)
            done = [t for t in bus.list_tasks() if t["record_uuid"] == task_uuid][0]
            self.assertEqual(done["status"], "COMPLETED")

            # Ring buffer caps HeartbeatLog at 3 rows per channel
            for _ in range(4):
                runner.run_once()
            self.assertEqual(len(bus.list_heartbeats(channel_key="ai_core")), 3)

            # Killswitch HALT blocks tick
            ks.set_mode("GLOBAL", "HALT", "Operator stop")
            res_halted = runner.run_once()
            self.assertEqual(res_halted.outcome, "SKIPPED_HALTED")

            ok, errs = validate_pulsator_bus_file(bus_path)
            self.assertTrue(ok, f"Bus file invalid: {errs}")

    def test_handler_exception_marks_failed_and_raises_pulsator_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bus = PulsatorBus(Path(tmp) / "bus.105sf.bejson")
            ks = KillswitchGuard(Path(tmp) / "ks.105a.bejson")
            bus.ensure_initialized()
            ks.ensure_initialized(default_mode="RUN")
            bus.register_channel("automation", "automation")
            task_uuid = bus.enqueue_task({"fsm": "demo"}, channel_key="automation")

            def bad_handler(ctx):
                raise ValueError("boom")

            runner = PulseRunner(bus, ks, "automation", bad_handler, domain="automation")
            with self.assertRaises(PulsatorError) as cm:
                runner.run_once()
            self.assertEqual(cm.exception.code, E_PULSATOR_HANDLER_FAILED)
            task = [t for t in bus.list_tasks() if t["record_uuid"] == task_uuid][0]
            self.assertEqual(task["status"], "FAILED")


if __name__ == "__main__":
    unittest.main()
