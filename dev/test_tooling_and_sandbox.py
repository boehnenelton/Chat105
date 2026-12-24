#!/usr/bin/env python3
"""
test_tooling_and_sandbox.py | Regression & Verification Suite for Chat105 Modular Tooling,
Library Boolean Gates, Mediated Sandbox, Context/Meta Tools, and Per-Session Tool Output Logs.
Version: 1.0.0 | Date: 2026-12-08 | Author: Elton Boehnen | License: PolyForm-Noncommercial-1.0.0
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

CHAT105_ROOT = Path(__file__).resolve().parents[1]
for sub in (CHAT105_ROOT, CHAT105_ROOT / "lib", CHAT105_ROOT / "lib" / "Core", CHAT105_ROOT / "lib" / "AI_Core", CHAT105_ROOT / "lib" / "AI_Extensions"):
    if str(sub) not in sys.path:
        sys.path.insert(0, str(sub))

from lib_bejson_AI_Core_dispatcher import AIDispatcher
from lib_bejson_AI_Core_tooling_registry import AIGlobalConfigManager, ToolingRegistry
from lib_bejson_AI_Core_tooling_sandbox import (
    CompositeToolingSystem,
    ContextAndMetaToolingSystem,
    SandboxGuard,
    SandboxGuardError,
    SandboxToolingSystem,
    append_session_tool_output_log,
    build_compact_tool_manifest,
    read_session_tool_output_logs,
)
from lib_bejson_AI_Core_client_base import BaseAIClient


from lib_bejson_AI_Core_errors import AIException, ERR_AI_HTTP_TIMEOUT


class _MockInteractionsClient(BaseAIClient):
    provider_name = "geminiinteractions"
    default_model = "gemini-3.6-flash"

    def __init__(self, responses, *, fail_38_once=False):
        self._responses = list(responses)
        self._fail_38_once = fail_38_once
        self.recorded_calls = []

    def execute_call(self, provider_payload, api_key, model):
        self.recorded_calls.append({"payload": dict(provider_payload), "model": model})
        if self._fail_38_once and model == "gemini-3.8-flash":
            self._fail_38_once = False
            raise AIException(ERR_AI_HTTP_TIMEOUT, "HTTP 503 high demand")
        return dict(self._responses.pop(0))


class TestModularToolingAndSandbox(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self._tmp.name)
        self.cfg_path = self.tmp_root / "ai_global_config.105a.bejson"
        self.cfg_mgr = AIGlobalConfigManager(self.cfg_path)
        self.cfg_mgr.set_tooling_enabled(True)
        self.sandbox_root = self.tmp_root / "sandbox"
        self.history_dir = self.tmp_root / "history"
        self.ctx_dir = self.tmp_root / "context_bubble"
        self.ctx_dir.mkdir(parents=True, exist_ok=True)
        self.registry = ToolingRegistry(self.cfg_mgr)
        self.sandbox_sys = SandboxToolingSystem(self.sandbox_root, config_manager=self.cfg_mgr)
        self.meta_sys = ContextAndMetaToolingSystem(
            tooling_registry=self.registry,
            context_data_dir=self.ctx_dir,
            history_dir=self.history_dir,
            sandbox_guard=self.sandbox_sys.guard,
            config_manager=self.cfg_mgr,
        )
        self.composite_sys = CompositeToolingSystem([self.sandbox_sys, self.meta_sys])
        self.registry.register_tooling_system(self.sandbox_sys)
        self.registry.register_tooling_system(self.meta_sys)
        self.registry.register_tooling_system(self.composite_sys)
        self.registry.select_tooling_system("composite_tools")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_sandbox_guard_blocks_traversal_secrets_and_inbox_writes(self) -> None:
        guard = self.sandbox_sys.guard
        with self.assertRaises(SandboxGuardError):
            guard.resolve_zone_path("inbox", "../escape.txt", "read")
        with self.assertRaises(SandboxGuardError):
            guard.resolve_zone_path("workspace", "/etc/passwd", "read")
        with self.assertRaises(SandboxGuardError):
            guard.resolve_zone_path("workspace", ".env.local", "write")
        with self.assertRaises(SandboxGuardError):
            guard.resolve_zone_path("inbox", "readonly.txt", "write")

        # Symlink escape rejected
        outside_file = self.tmp_root / "outside.txt"
        outside_file.write_text("secret", encoding="utf-8")
        sym_path = self.sandbox_root / "inbox" / "link.txt"
        try:
            sym_path.symlink_to(outside_file)
            with self.assertRaises(SandboxGuardError):
                guard.resolve_zone_path("inbox", "link.txt", "read")
        except OSError:
            pass  # Android shared storage may disallow symlinks

    def test_sandbox_crud_bejson_validate_and_boolean_gates(self) -> None:
        write_res = self.sandbox_sys.execute_tool_call({
            "id": "c1",
            "name": "sandbox_write",
            "arguments": {"zone": "workspace", "path": "hello.txt", "content": "line1\nline2\n"},
        })
        self.assertFalse(write_res["is_error"])

        read_res = self.sandbox_sys.execute_tool_call({
            "id": "c2",
            "name": "sandbox_read",
            "arguments": {"zone": "workspace", "path": "hello.txt", "start_line": 2, "end_line": 2},
        })
        payload = json.loads(read_res["result"][0]["text"])
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["content"], "line2")

        # sandbox_run_python blocked by default (sandbox_exec_enabled=False)
        self.sandbox_sys.execute_tool_call({
            "id": "c3",
            "name": "sandbox_write",
            "arguments": {"zone": "workspace", "path": "t.py", "content": "print('hi')\n"},
        })
        exec_blocked = self.sandbox_sys.execute_tool_call({
            "id": "c4",
            "name": "sandbox_run_python",
            "arguments": {"path": "t.py"},
        })
        self.assertTrue(exec_blocked["is_error"])

        # Boolean library gate disables entire sandbox subsystem cleanly
        self.cfg_mgr.update_setting("sandbox_tooling_enabled", False)
        self.assertEqual(self.sandbox_sys.build_provider_tools(), [])
        self.assertNotIn("sandbox_read", self.composite_sys.list_registered_tool_names())

        # Re-enable and verify master kill switch
        self.cfg_mgr.update_setting("sandbox_tooling_enabled", True)
        self.cfg_mgr.set_tooling_enabled(False)
        self.assertIsNone(self.registry.get_active_system())
        self.assertEqual(build_compact_tool_manifest(self.registry), "")

    def test_dispatcher_multi_turn_failover_and_trace_and_explicit_empty_tools(self) -> None:
        mock_client = _MockInteractionsClient([
            {
                "id": "int_turn_1",
                "steps": [
                    {"type": "function_call", "id": "call_1", "name": "list_available_tools", "arguments": {}},
                ],
            },
            {
                "id": "int_turn_2",
                "steps": [
                    {"type": "text", "text": "Tools listed cleanly."},
                ],
            },
        ], fail_38_once=True)
        dispatcher = AIDispatcher(tooling_registry=self.registry, auto_register_defaults=False)
        dispatcher.register_provider(mock_client)
        env = dispatcher.dispatch(
            {"prompt": "What tools exist?", "model": "gemini-3.8-flash"},
            provider="geminiinteractions",
            explicit_keys=["AIzaFakeKeyForUnitTest00000000000000"],
        )
        self.assertEqual(env["text"], "Tools listed cleanly.")
        # Call 0: 3.8-flash (503), Call 1: 3.6-flash failover (function_call), Call 2: Turn 2 MUST stay on 3.6-flash!
        self.assertEqual(mock_client.recorded_calls[0]["model"], "gemini-3.8-flash")
        self.assertEqual(mock_client.recorded_calls[1]["model"], "gemini-3.6-flash")
        self.assertEqual(mock_client.recorded_calls[2]["model"], "gemini-3.6-flash")
        # Intermediate tool_calls must be accumulated in trace
        self.assertEqual(len(env.get("tool_calls") or []), 1)
        self.assertEqual(env["tool_calls"][0]["name"], "list_available_tools")

        # Explicit tools=[] must not be overridden by active tooling system
        mock_no_tools = _MockInteractionsClient([
            {"id": "int_empty", "_effective_model": "gemini-3.6-flash", "steps": [{"type": "text", "text": "Direct ok"}]}
        ])
        dispatcher.register_provider(mock_no_tools)
        dispatcher.dispatch(
            {"prompt": "Direct mode", "tools": []},
            provider="geminiinteractions",
            explicit_keys=["AIzaFakeKeyForUnitTest00000000000000"],
        )
        self.assertNotIn("tools", mock_no_tools.recorded_calls[0]["payload"])

    def test_per_session_sibling_tool_output_log_separate_from_chat_log(self) -> None:
        log_path = append_session_tool_output_log(
            self.history_dir,
            session_id="sess_alpha",
            tool_calls=[{
                "turn": 1,
                "call_id": "call_99",
                "name": "sandbox_list",
                "arguments": {"zone": "workspace"},
                "result_output": "{\"ok\": true, \"files\": []}",
                "is_error": False,
            }],
            interaction_id="int_abc",
            profile_filename="default.105.bejson",
            per_profile=True,
        )
        self.assertIsNotNone(log_path)
        self.assertTrue(log_path.name.endswith("_tool_output.105a.bejson"))
        rows = read_session_tool_output_logs(
            self.history_dir,
            session_id="sess_alpha",
            profile_filename="default.105.bejson",
            per_profile=True,
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["tool_name"], "sandbox_list")
        self.assertEqual(rows[0]["interaction_id"], "int_abc")

    def test_flask_tooling_control_endpoints(self) -> None:
        import app as chat_app_mod
        client = chat_app_mod.app.test_client()
        hdrs = {"Host": "127.0.0.1:5050", "Origin": "http://127.0.0.1:5050"}
        r_status = client.get("/api/tooling/status", headers=hdrs)
        self.assertEqual(r_status.status_code, 200)
        body = r_status.get_json()
        self.assertIn("tooling_enabled", body)
        self.assertIn("sandbox_tooling_enabled", body)
        self.assertIn("available_systems", body)

        r_sb = client.get("/api/sandbox/files", headers=hdrs)
        self.assertEqual(r_sb.status_code, 200)
        r_logs = client.get("/api/tools/logs?session_id=default", headers=hdrs)
        self.assertEqual(r_logs.status_code, 200)


if __name__ == "__main__":
    unittest.main()
