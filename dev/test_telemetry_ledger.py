"""
Tests for lib/telemetry_ledger.py and Chat105 /api/telemetry/* routes.
Verifies BEJSON 105a compliance, secret redaction, AI perception snapshot capture,
token usage aggregation, error tracking, and path-traversal protection.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_CHAT_ROOT = Path(__file__).resolve().parent.parent
if str(_CHAT_ROOT) not in sys.path:
    sys.path.insert(0, str(_CHAT_ROOT))

import app as chat_app  # noqa: E402
from lib_bejson_Core_bejson_validator import validate_bejson  # noqa: E402
from telemetry_ledger import TelemetryLedger  # noqa: E402


class TestChat105TelemetryLedger(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self._orig_ledger = chat_app.telemetry_ledger
        self._orig_debug = chat_app.app_config.get("debug_logging", False)
        self.test_ledger = TelemetryLedger(self.tmp_dir, max_snapshots=40, redactor=chat_app.redact_secrets)
        chat_app.telemetry_ledger = self.test_ledger
        self.client = chat_app.app.test_client()

    def tearDown(self) -> None:
        chat_app.telemetry_ledger = self._orig_ledger
        chat_app.app_config["debug_logging"] = self._orig_debug
        self._tmp.cleanup()

    def test_chat_turn_records_valid_105a_telemetry_and_perception_snapshot(self) -> None:
        def _fake_dispatch(payload, provider=None, **kwargs):
            chat_app.profile_pre_parser.parse_pre(dict(payload))
            return {
                "text": "Telemetry verified.",
                "rendered_output": "<p>Telemetry verified.</p>",
                "provider": provider or "geminiinteractions",
                "model": "gemini-helium",
                "usage": {
                    "input_tokens": 120,
                    "output_tokens": 45,
                    "thought_tokens": 15,
                    "total_tokens": 180,
                },
            }

        # When debug_logging is OFF, no bubble snapshot file is written
        chat_app.app_config["debug_logging"] = False
        with patch.object(chat_app.dispatcher, "dispatch", side_effect=_fake_dispatch):
            r_off = self.client.post("/api/chat", json={"prompt": "Debug off turn", "session_id": "tel-off"})
            self.assertEqual(r_off.status_code, 200)
            self.assertEqual(r_off.get_json().get("telemetry_snapshot"), "")
            self.assertEqual(list(self.test_ledger.snapshots_dir.glob("*.json")), [])

        # When debug_logging is ON, bubble snapshot IS written, redacted, and keyed to the message
        chat_app.app_config["debug_logging"] = True
        with patch.object(chat_app.dispatcher, "dispatch", side_effect=_fake_dispatch):
            r = self.client.post(
                "/api/chat",
                json={"prompt": "Check my AIzaSyAbCdEfGhIjKlMnOpQrStUvWxYz12345 key", "session_id": "tel-sess-1"},
            )
            self.assertEqual(r.status_code, 200)
            snap_name = r.get_json().get("telemetry_snapshot")
            self.assertTrue(snap_name and snap_name.endswith(".json"))

        # Validate 105a turn telemetry file
        t_doc = json.loads(self.test_ledger.turns_path.read_text(encoding="utf-8"))
        self.assertEqual(t_doc.get("Format_Version"), "105a")
        self.assertTrue(validate_bejson(t_doc).valid)

        # Verify summary aggregation (2 turns total)
        s_res = self.client.get("/api/telemetry/summary")
        self.assertEqual(s_res.status_code, 200)
        s_data = s_res.get_json()
        self.assertEqual(s_data["totals"]["turns"], 2)
        self.assertEqual(s_data["totals"]["input_tokens"], 240)
        self.assertEqual(s_data["totals"]["output_tokens"], 90)
        self.assertEqual(s_data["totals"]["thought_tokens"], 30)
        self.assertEqual(s_data["totals"]["total_tokens"], 360)

        # Verify snapshot redaction, perceived system instruction, and parsed per-allotment sections
        snaps_res = self.client.get("/api/telemetry/snapshots")
        self.assertEqual(snaps_res.status_code, 200)
        self.assertEqual(snaps_res.get_json()["count"], 1)

        snap_res = self.client.get(f"/api/telemetry/snapshot/{snap_name}")
        self.assertEqual(snap_res.status_code, 200)
        snap_payload = snap_res.get_json()
        snap = snap_payload["snapshot"]
        sections = snap_payload.get("parsed_sections") or []
        self.assertNotIn("AIzaSyAbCdEfGhIjKlMnOpQrStUvWxYz12345", snap["perceived_prompt"])
        self.assertGreater(len(snap["perceived_system_instruction"]), 20)
        self.assertGreaterEqual(len(sections), 1)
        self.assertTrue(any(sec["label"] == "Profile" for sec in sections))

        # Verify tabbed console & combo box markup in index.html
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('id="telemetrySnapshotSelect"', html)
        self.assertIn('id="telemetryConsoleTabs"', html)
        self.assertIn('id="telemetryConsolePre"', html)
        self.assertIn("selectConsoleAllotmentTab", html)

        # Verify rolling cap maintains at most 40 newest snapshots (pruning oldest)
        small_ledger = TelemetryLedger(self.tmp_dir / "ring", max_snapshots=40)
        for i in range(45):
            small_ledger.record_turn(
                session_id="ring-sess",
                profile_name="Assistant",
                provider="geminiinteractions",
                model="gemini-helium",
                status="OK",
                latency_ms=10,
                prompt=f"msg {i}",
                system_instruction=f"sys {i}",
                save_bubble_snapshot=True,
                message_key=f"msg{i}",
            )
        kept = sorted(p.name for p in small_ledger.snapshots_dir.glob("*.json"))
        self.assertEqual(len(kept), 40)
        self.assertFalse(any("_msg0.json" in name for name in kept))
        self.assertTrue(any("_msg44.json" in name for name in kept))

        # Verify path traversal blocked
        bad_res = self.client.get("/api/telemetry/snapshot/..%2Fturn_telemetry.105a.bejson")
        self.assertIn(bad_res.status_code, (400, 404))

    def test_dispatch_error_records_valid_105a_error_ledger(self) -> None:
        with patch.object(chat_app.dispatcher, "dispatch", side_effect=RuntimeError("Upstream HTTP 503 overloaded")):
            r = self.client.post("/api/chat", json={"prompt": "Trigger error", "provider": "geminirest"})
            self.assertEqual(r.status_code, 502)

        e_doc = json.loads(self.test_ledger.errors_path.read_text(encoding="utf-8"))
        self.assertEqual(e_doc.get("Format_Version"), "105a")
        self.assertTrue(validate_bejson(e_doc).valid)

        s_data = self.client.get("/api/telemetry/summary").get_json()
        self.assertEqual(s_data["totals"]["error_events"], 1)
        self.assertEqual(s_data["totals"]["error_turns"], 1)
        self.assertIn("503 overloaded", s_data["recent_errors"][0]["message_redacted"])

        # Clear resets cleanly
        c_res = self.client.post("/api/telemetry/clear")
        self.assertEqual(c_res.status_code, 200)
        s_after = self.client.get("/api/telemetry/summary").get_json()
        self.assertEqual(s_after["totals"]["turns"], 0)
        self.assertEqual(s_after["totals"]["error_events"], 0)


if __name__ == "__main__":
    unittest.main()
