"""
Integration tests for Chat105 Web Preview Canvas tab and API endpoints.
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
from lib_bejson_AI_Core_canvas_preview import CANVAS_CONTEXT_MARKER  # noqa: E402


class TestChat105CanvasPreview(unittest.TestCase):
    def setUp(self) -> None:
        self.client = chat_app.app.test_client()
        self.cfg = chat_app.dispatcher.tooling_registry.config_manager
        self._orig_canvas_enabled = self.cfg.is_canvas_preview_enabled()

    def tearDown(self) -> None:
        self.cfg.set_canvas_preview_enabled(self._orig_canvas_enabled)

    def test_index_renders_canvas_tab_and_sandboxed_iframe(self) -> None:
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn('id="tabBtnCanvas"', html)
        self.assertIn('id="viewCanvas"', html)
        self.assertIn('id="canvasPreviewFrame"', html)
        self.assertIn('sandbox="allow-scripts"', html)
        self.assertIn('id="canvasEnableToggle"', html)
        self.assertIn('id="gateCanvasPreviewEnabled"', html)
        self.assertIn('id="canvasSourceDrawer"', html)

    def test_canvas_status_and_config_sync_with_tooling_status(self) -> None:
        r1 = self.client.post("/api/canvas/config", json={"canvas_preview_enabled": True})
        self.assertEqual(r1.status_code, 200)
        self.assertTrue(r1.get_json()["canvas_preview_enabled"])

        r2 = self.client.get("/api/canvas/status")
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.get_json()["canvas_preview_enabled"])

        r3 = self.client.get("/api/tooling/status")
        self.assertEqual(r3.status_code, 200)
        self.assertTrue(r3.get_json()["canvas_preview_enabled"])

        r4 = self.client.post("/api/tooling/config", json={"canvas_preview_enabled": False})
        self.assertEqual(r4.status_code, 200)
        self.assertFalse(r4.get_json()["canvas_preview_enabled"])

    def test_api_chat_returns_canvas_preview_when_enabled(self) -> None:
        self.cfg.set_canvas_preview_enabled(True)
        captured_payload = {}

        def _fake_dispatch(payload, provider=None, **kwargs):
            # Run real canvas injection check via AI_Core helper
            from lib_bejson_AI_Core_canvas_preview import (
                extract_canvas_preview_payload,
                inject_canvas_preview_context,
            )
            injected = inject_canvas_preview_context(payload, config_manager=self.cfg)
            captured_payload.update(injected)
            reply = 'Done!\n:::tool:render_canvas {"title": "Test Card", "html": "<div>Canvas OK</div>"}:::'
            return {
                "text": reply,
                "rendered_output": "<p>Done!</p>",
                "provider": provider or "geminiinteractions",
                "model": "gemini-3.8-flash",
                "canvas_preview": extract_canvas_preview_payload(reply, enabled=True),
            }

        with patch.object(chat_app.dispatcher, "dispatch", side_effect=_fake_dispatch):
            resp = self.client.post("/api/chat", json={"prompt": "Build a card", "session_id": "sess-canvas-test"})
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertIn(CANVAS_CONTEXT_MARKER, captured_payload.get("system_instruction", ""))
            cp = data.get("canvas_preview") or {}
            self.assertTrue(cp.get("enabled"))
            self.assertEqual(cp.get("action"), "render")
            self.assertEqual(cp.get("title"), "Test Card")
            self.assertEqual(cp.get("html"), "<div>Canvas OK</div>")


if __name__ == "__main__":
    unittest.main()
