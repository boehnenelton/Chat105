"""
Test Suite:      test_context_bubble_chat.py
Project:         Chat105
Module Purpose:  Integration tests for Flash 3.6/3.7 models, Tri-Tab Attachments & Context Bubble endpoints, auto-uncheck on send, and <file_modification> rendering.
Version:         1.0.0
Date Created:    2026-11-20
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
License:         PolyForm-Noncommercial-1.0.0
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import app as chat_app  # noqa: E402
from lib_bejson_AI_Core_bubble_allotments import register_builtin_allotments  # noqa: E402
from lib_bejson_AI_Core_context_bubble import ai_bubble_clear_allotments, ai_bubble_init  # noqa: E402
from lib_bejson_AI_Core_context_files import (  # noqa: E402
    ai_attachment_files_init,
    ai_context_files_init,
)


class TestContextBubbleChatApp(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="testchat105_bubble_"))
        self.orig_context_dir = chat_app.CONTEXT_DATA_DIR
        chat_app.CONTEXT_DATA_DIR = self.tmp_dir / "context_bubble"
        ai_bubble_clear_allotments()
        register_builtin_allotments()
        ai_bubble_init(chat_app.CONTEXT_DATA_DIR, chat_app.CONFIG_DIR, default_interval=7)
        ai_context_files_init(chat_app.CONTEXT_DATA_DIR)
        ai_attachment_files_init(chat_app.CONTEXT_DATA_DIR)
        self.client = chat_app.app.test_client()

    def tearDown(self) -> None:
        chat_app.CONTEXT_DATA_DIR = self.orig_context_dir
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_models_endpoint_includes_flash_3_6_and_3_7(self) -> None:
        res = self.client.get("/api/models")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn("gemini-3.6-flash", data["models"])
        self.assertIn("gemini-3.7-flash", data["models"])
        self.assertIn("gemini-3.8-flash", data["models"])

    def test_tri_tab_ui_and_endpoints_and_auto_uncheck_on_chat(self) -> None:
        # 1. Index HTML has Tri-Tab switcher
        index_res = self.client.get("/")
        self.assertEqual(index_res.status_code, 200)
        html_text = index_res.get_data(as_text=True)
        self.assertIn("Attachment Imports", html_text)
        self.assertIn("Context Imports", html_text)
        self.assertIn("URL Imports", html_text)

        # 2. Import persistent context file (checked by default)
        ctx_res = self.client.post(
            "/api/context_files/import",
            json={"filename": "style_guide.md", "content": "Use strict Tri-Color tokens."},
        )
        self.assertEqual(ctx_res.status_code, 200)
        ctx_files = ctx_res.get_json()["files"]
        self.assertEqual(len(ctx_files), 1)
        self.assertTrue(ctx_files[0]["enabled"])

        # 3. Import working attachment file (checked by default)
        att_res = self.client.post(
            "/api/attachments/import",
            json={"filename": "hello.py", "content": "def greet():\n    return 'hi'\n"},
        )
        self.assertEqual(att_res.status_code, 200)
        att_files = att_res.get_json()["files"]
        self.assertEqual(len(att_files), 1)
        self.assertTrue(att_files[0]["checked"])
        att_id = att_files[0]["file_id"]

        # 4. Mock provider call so /api/chat runs the full Pre-Parser + Context Bubble + Post-Renderer pipeline
        captured_wire_payload = {}

        def _fake_execute_call(provider_payload, api_key, model):
            captured_wire_payload["payload"] = provider_payload
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        "<thought>Updating hello.py as requested.</thought>\n"
                                        "Here is the updated file:\n"
                                        '<file_modification filename="hello.py">\n'
                                        "def greet():\n    return 'hello world'\n"
                                        "</file_modification>"
                                    )
                                }
                            ]
                        }
                    }
                ]
            }

        with mock.patch.object(chat_app.key_handler, "acquire_key", return_value="FAKE_KEY_123456"):
            provider_client = chat_app.dispatcher._registered_providers_map["geminirest"]
            with mock.patch.object(provider_client, "execute_call", side_effect=_fake_execute_call):
                chat_res = self.client.post(
                    "/api/chat",
                    json={
                        "prompt": "Update greet() in hello.py to return 'hello world'",
                        "model": "gemini-3.7-flash",
                    },
                )

        self.assertEqual(chat_res.status_code, 200)
        chat_data = chat_res.get_json()
        self.assertEqual(chat_data["model"], "gemini-3.7-flash")

        # Verify Context Bubble injected both the silent Context Import and the Attachment Import into systemInstruction
        sys_inst = str(captured_wire_payload["payload"].get("systemInstruction", ""))
        self.assertIn("[CONTEXT BUBBLE]", sys_inst)
        self.assertIn("Use strict Tri-Color tokens.", sys_inst)
        self.assertIn("NEVER reference, mention, acknowledge, source, cite, quote, or copy", sys_inst)
        self.assertIn("--- ATTACHED FILE: hello.py", sys_inst)

        # Verify attachment was automatically unchecked after send!
        self.assertIn(att_id, chat_data["unchecked_attachment_ids"])
        self.assertFalse(chat_data["attachments"][0]["checked"])

        # Verify <file_modification> block was parsed, rendered into a modification card, and applied to hello.py
        self.assertEqual(len(chat_data["file_modifications"]), 1)
        self.assertEqual(chat_data["file_modifications"][0]["filename"], "hello.py")
        self.assertIn("file-mod-card", chat_data["rendered_output"])
        read_res = self.client.get(f"/api/attachments/read/{att_id}")
        self.assertEqual(read_res.status_code, 200)
        self.assertIn("hello world", read_res.get_json()["content"])

    def test_interactions_session_chaining_and_tools(self) -> None:
        # 1. Verify /api/tools discovers web_ui_decomposer in Tools/
        tools_res = self.client.get("/api/tools")
        self.assertEqual(tools_res.status_code, 200)
        tools_data = tools_res.get_json()
        tool_names = [t["name"] for t in tools_data["tools"]]
        self.assertIn("web_ui_decomposer", tool_names)

        # 2. Verify Turn 1 sends system_instruction and Turn 2 sends previous_interaction_id WITH system_instruction
        captured_calls = []

        def _fake_interactions_call(provider_payload, api_key, model):
            captured_calls.append(dict(provider_payload))
            turn_num = len(captured_calls)
            return {
                "id": f"inter-id-{turn_num}",
                "status": "completed",
                "steps": [
                    {"type": "thought_summary", "summary": f"Turn {turn_num} reasoning."},
                    {"type": "model_output", "content": [{"type": "text", "text": f"Turn {turn_num} response."}]},
                ],
            }

        inter_client = chat_app.dispatcher._registered_providers_map["geminiinteractions"]
        with mock.patch.object(chat_app.key_handler, "acquire_key", return_value="FAKE_KEY_123456"):
            with mock.patch.object(inter_client, "execute_call", side_effect=_fake_interactions_call):
                # Turn 1
                res1 = self.client.post(
                    "/api/chat",
                    json={
                        "prompt": "Hello turn 1",
                        "session_id": "sess-test-105",
                        "provider": "geminiinteractions",
                    },
                )
                self.assertEqual(res1.status_code, 200)
                d1 = res1.get_json()
                self.assertEqual(d1["interaction_id"], "inter-id-1")
                self.assertIn("system_instruction", captured_calls[0])
                self.assertNotIn("previous_interaction_id", captured_calls[0])
                self.assertIn("thought-card", d1["rendered_output"])

                # Turn 2 (chained via previous_interaction_id)
                res2 = self.client.post(
                    "/api/chat",
                    json={
                        "prompt": "Hello turn 2",
                        "session_id": "sess-test-105",
                        "provider": "geminiinteractions",
                    },
                )
                self.assertEqual(res2.status_code, 200)
                d2 = res2.get_json()
                self.assertEqual(d2["interaction_id"], "inter-id-2")
                self.assertEqual(captured_calls[1].get("previous_interaction_id"), "inter-id-1")
                self.assertIn("system_instruction", captured_calls[1])

                # Clear session
                clear_res = self.client.post("/api/chat/clear", json={"session_id": "sess-test-105"})
                self.assertEqual(clear_res.status_code, 200)


if __name__ == "__main__":
    unittest.main()
