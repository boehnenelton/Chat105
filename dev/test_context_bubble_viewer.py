"""
Tests for lib/context_bubble_viewer.py and /api/context_bubble/simulate endpoint.
Verifies dry-run assembly, zero mutation of live bubble turn state, raw output
delivery, and Canvas allotment skipping when disabled.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_CHAT_ROOT = Path(__file__).resolve().parent.parent
if str(_CHAT_ROOT) not in sys.path:
    sys.path.insert(0, str(_CHAT_ROOT))

import app as chat_app  # noqa: E402
from context_bubble_viewer import simulate_outgoing_bubble  # noqa: E402
from lib_bejson_AI_Core_canvas_preview import CANVAS_CONTEXT_MARKER  # noqa: E402
from lib_bejson_AI_Core_context_bubble import ai_bubble_get_state  # noqa: E402


class TestContextBubbleViewer(unittest.TestCase):
    def setUp(self) -> None:
        self.client = chat_app.app.test_client()

    def test_library_simulates_bubble_without_mutating_live_turn_counter(self) -> None:
        before_state = ai_bubble_get_state(
            chat_app.CONTEXT_DATA_DIR,
            chat_app.CONFIG_DIR,
            interval_override=chat_app.get_context_injection_frequency(),
        )
        res_off = simulate_outgoing_bubble(
            "Inspect my mock outgoing prompt",
            context_dir=chat_app.CONTEXT_DATA_DIR,
            config_dir=chat_app.CONFIG_DIR,
            canvas_preview_enabled=False,
        )
        self.assertTrue(res_off["ok"])
        self.assertTrue(res_off["dry_run"])
        self.assertGreater(res_off["raw_assembled_chars"], 0)
        self.assertFalse(res_off["canvas_preview_enabled"])
        self.assertFalse(res_off["canvas_context_injected"])
        self.assertIn("canvas_preview", res_off["skipped_allotments"])
        self.assertNotIn(CANVAS_CONTEXT_MARKER, res_off["raw_assembled_bubble"])

        res_on = simulate_outgoing_bubble(
            "Build an interactive dashboard card",
            context_dir=chat_app.CONTEXT_DATA_DIR,
            config_dir=chat_app.CONFIG_DIR,
            canvas_preview_enabled=True,
        )
        self.assertTrue(res_on["ok"])
        self.assertTrue(res_on["canvas_preview_enabled"])
        self.assertTrue(res_on["canvas_context_injected"])
        self.assertEqual(res_on["skipped_allotments"], [])
        self.assertEqual(res_on["raw_assembled_bubble"].count(CANVAS_CONTEXT_MARKER), 1)

        after_state = ai_bubble_get_state(
            chat_app.CONTEXT_DATA_DIR,
            chat_app.CONFIG_DIR,
            interval_override=chat_app.get_context_injection_frequency(),
        )
        self.assertEqual(before_state.get("turn"), after_state.get("turn"))

    def test_simulate_endpoint_never_calls_dispatcher_and_renders_viewer_ui(self) -> None:
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('id="tabBtnViewer"', html)
        self.assertIn('id="paneViewer"', html)
        self.assertIn('id="bubbleSimRawOutput"', html)
        self.assertIn("simulateContextBubble", html)

        with patch.object(chat_app.dispatcher, "dispatch", side_effect=AssertionError("Must not call provider")):
            resp = self.client.post(
                "/api/context_bubble/simulate",
                json={
                    "prompt": "Dry run outgoing check",
                    "profile_filename": "default.105.bejson",
                    "canvas_preview_enabled": False,
                },
            )
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertTrue(data["ok"])
            self.assertTrue(data["dry_run"])
            self.assertFalse(data["canvas_context_injected"])
            self.assertGreater(len(data["raw_assembled_bubble"]), 20)


if __name__ == "__main__":
    unittest.main()
