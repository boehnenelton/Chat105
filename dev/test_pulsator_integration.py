#!/usr/bin/env python3
"""
End-to-end integration tests for Chat105 Pure 105 + Lib_PY/Pulsator + Pulse Tab UI.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CHAT105_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = CHAT105_ROOT / "lib"

for p in (
    str(CHAT105_ROOT),
    str(LIB_DIR / "Core"),
    str(LIB_DIR / "Pulsator"),
    str(LIB_DIR / "AI_Core"),
    str(LIB_DIR / "AI_Extensions"),
):
    if p not in sys.path:
        sys.path.insert(0, p)

import app as chat105_app  # noqa: E402
from lib_bejson_Core_bejson_validator import validate_bejson  # noqa: E402
from lib_bejson_Pulsator_core import KillswitchGuard, PulsatorBus  # noqa: E402
from lib_bejson_Pulsator_validator import (  # noqa: E402
    validate_killswitch_file,
    validate_pulsator_bus_file,
)


class TestChat105PulsatorIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.bus_path = self.tmp_dir / "pulsator_bus.105sf.bejson"
        self.ks_path = self.tmp_dir / "pulsator_killswitch.105a.bejson"

        self._orig_bus = chat105_app.pulsator_bus
        self._orig_ks = chat105_app.pulsator_killswitch

        self.test_bus = PulsatorBus(self.bus_path)
        self.test_ks = KillswitchGuard(self.ks_path)
        self.test_bus.ensure_initialized()
        self.test_ks.ensure_initialized(default_mode="RUN", updated_by="test_suite")
        self.test_bus.register_channel("chat105", "chat", interval_sec=10, status="ACTIVE")
        self.test_bus.register_channel("ai_core", "ai", interval_sec=15, status="IDLE")
        self.test_bus.register_channel("automation", "automation", interval_sec=15, status="IDLE")

        chat105_app.pulsator_bus = self.test_bus
        chat105_app.pulsator_killswitch = self.test_ks
        self.client = chat105_app.app.test_client()

    def tearDown(self) -> None:
        chat105_app.pulsator_bus = self._orig_bus
        chat105_app.pulsator_killswitch = self._orig_ks
        self._tmp.cleanup()

    def test_index_renders_pulse_tab_and_view(self) -> None:
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn('data-view="pulse"', html)
        self.assertIn('id="viewPulse"', html)
        self.assertIn("loadPulsatorStatus", html)

    def test_status_signal_task_tick_and_killswitch_flow(self) -> None:
        # 1. Status check
        r = self.client.get("/api/pulsator/status")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["killswitch_mode"], "RUN")
        channel_keys = {c["channel_key"] for c in data["channels"]}
        self.assertTrue({"chat105", "ai_core", "automation"}.issubset(channel_keys))

        # 2. Dispatch signal
        r = self.client.post(
            "/api/pulsator/signal",
            json={
                "source_channel_key": "chat105",
                "target_channel_key": "ai_core",
                "signal_type": "PING",
                "payload": {"note": "integration-check"},
            },
        )
        self.assertEqual(r.status_code, 200)
        sig_data = r.get_json()
        self.assertTrue(sig_data["ok"])
        self.assertTrue(sig_data["signal_uuid"])

        # 3. Enqueue task
        r = self.client.post(
            "/api/pulsator/task",
            json={
                "channel_key": "ai_core",
                "action": "summarize_inbox",
                "summary": "Check inbox signals",
                "priority": 3,
            },
        )
        self.assertEqual(r.status_code, 200)
        task_data = r.get_json()
        self.assertTrue(task_data["ok"])
        task_uuid = task_data["task_uuid"]
        self.assertTrue(task_uuid)

        # 4. Run single tick on ai_core
        r = self.client.post("/api/pulsator/tick", json={"channel_key": "ai_core"})
        self.assertEqual(r.status_code, 200)
        tick_data = r.get_json()
        self.assertTrue(tick_data["ok"])
        self.assertEqual(tick_data["outcome"], "OK")
        self.assertEqual(tick_data["task_uuid"], task_uuid)
        self.assertIn("pulse:ai_core", tick_data["summary"])

        # 5. Pause task & resume via endpoint
        t2 = self.test_bus.enqueue_task({"action": "deferred_job"}, channel_key="automation", priority=5)
        self.test_bus.pause_task(t2, reason="manual pause check", checkpoint={"step": 1})
        r = self.client.post("/api/pulsator/task/resume", json={"task_uuid": t2})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["ok"])

        # 6. Killswitch PAUSE -> HALT -> RUN
        for mode in ("PAUSE", "HALT", "RUN"):
            r = self.client.post(
                "/api/pulsator/killswitch",
                json={"mode": mode, "reason": f"testing {mode}", "updated_by": "test_suite"},
            )
            self.assertEqual(r.status_code, 200)
            ks_resp = r.get_json()
            self.assertTrue(ks_resp["ok"])
            self.assertEqual(ks_resp["killswitch_mode"], mode)

        # 7. Validate persisted pure-105 files
        bus_ok, bus_errs = validate_pulsator_bus_file(self.bus_path)
        self.assertTrue(bus_ok, f"Bus validation failed: {bus_errs}")
        ks_ok, ks_errs = validate_killswitch_file(self.ks_path)
        self.assertTrue(ks_ok, f"Killswitch validation failed: {ks_errs}")

    def test_project_manifest_is_valid_pure_105(self) -> None:
        manifest_path = CHAT105_ROOT / "bejson_project.json"
        doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(doc.get("Format_Version"), "105a")
        self.assertEqual(doc.get("Project_Version"), "2.2.2")
        self.assertEqual(doc.get("Package_Version"), 129)
        res = validate_bejson(doc)
        self.assertTrue(res.valid, f"bejson_project.json invalid: {res.errors}")

    def test_daemons_run_once_against_isolated_store(self) -> None:
        daemons_dir = CHAT105_ROOT / "pulsator_daemons"
        for script_name in ("AI_Core_Pulse.py", "Automation_Pulse.py"):
            proc = subprocess.run(
                [
                    sys.executable,
                    str(daemons_dir / script_name),
                    "--once",
                    "--bus",
                    str(self.bus_path),
                    "--killswitch",
                    str(self.ks_path),
                ],
                cwd=str(daemons_dir),
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"{script_name} failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )


if __name__ == "__main__":
    unittest.main()
