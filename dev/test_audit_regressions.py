#!/usr/bin/env python3
"""
Name: test_audit_regressions.py
Description: Regression tests for the Dec-2026 deep audit (job executor NameError, /api/chat/logs error path,
             browser double-launch guard, static undefined-name guard).
Date Created: 2026-12-27
Author: Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

CHAT105_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = CHAT105_ROOT / "lib"
for p in (CHAT105_ROOT, LIB_DIR, LIB_DIR / "Core", LIB_DIR / "Job", LIB_DIR / "AI_Core", LIB_DIR / "AI_Extensions"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import app as chat105_app  # noqa: E402
import server_manager  # noqa: E402


class TestJobExecutorSharedParserGuard(unittest.TestCase):
    """_make_job_ai_executor used an undefined `pre_parser`, so every Job AI step raised NameError."""

    def test_executor_runs_and_restores_parser_state(self) -> None:
        parser = chat105_app.profile_pre_parser
        parser.last_telemetry = {"keep": "telemetry"}
        parser.last_bubble = {"keep": "bubble"}

        def fake_dispatch(payload, provider=None, tool_loop_enabled=True):
            parser.last_telemetry = {"clobbered": True}
            parser.last_bubble = {"clobbered": True}
            return {"text": "job reply"}

        executor = chat105_app._make_job_ai_executor("k", {"Model_Id": "m"}, "job:test:k")
        with patch.object(chat105_app._job_runner_mod.JobRunner, "render_prompt", return_value="p"), \
                patch.object(chat105_app.dispatcher, "dispatch", side_effect=fake_dispatch):
            self.assertEqual(executor({}), "job reply")
        self.assertEqual(parser.last_telemetry, {"keep": "telemetry"})
        self.assertEqual(parser.last_bubble, {"keep": "bubble"})


class TestChatLogsErrorPath(unittest.TestCase):
    """api_chat_logs referenced undefined sanitize_error_text, turning a handled 500 into an unhandled one."""

    def test_returns_json_500_with_redacted_error(self) -> None:
        client = chat105_app.app.test_client()
        with patch.object(chat105_app, "list_history_scopes", side_effect=RuntimeError("boom AIzaSyA1234567890abcdefghijklmnopqrstuvwx")):
            resp = client.get("/api/chat/logs", base_url="http://127.0.0.1:5050", headers={"Origin": "http://127.0.0.1:5050"})
        self.assertEqual(resp.status_code, 500)
        err = resp.get_json()["error"]
        self.assertIn("boom", err)
        self.assertNotIn("AIzaSyA1234567890abcdefghijklmnopqrstuvwx", err)


class TestBrowserLaunchGuard(unittest.TestCase):
    def test_server_manager_marks_child_env_to_skip_second_browser_launch(self) -> None:
        captured = {}

        class _Proc:
            pid = 4242

        def fake_popen(cmd, **kw):
            captured["env"] = kw.get("env", {})
            return _Proc()

        with patch.object(server_manager, "require_loopback_host"), \
                patch.object(server_manager, "read_pid", return_value=None), \
                patch.object(server_manager.subprocess, "Popen", side_effect=fake_popen), \
                patch.object(server_manager.time, "sleep"), \
                patch.object(Path, "write_text"), \
                patch("builtins.open", unittest.mock.mock_open()), \
                patch("builtins.print"):
            server_manager.start_server(open_browser=False)
        self.assertEqual(captured["env"].get("CHAT105_NO_BROWSER"), "1")


class TestStaticUndefinedNames(unittest.TestCase):
    """Guard against NameError-class regressions in code outside lib/Core and lib/AI_Core."""

    @unittest.skipUnless(shutil.which("ruff"), "ruff not installed")
    def test_no_undefined_names(self) -> None:
        targets = ["app.py", "server_manager.py", "run_chat.py", "cli_chat105.py", "generator_tool.py",
                   "lib/chat_profile_bridge.py", "lib/chat_session_logger.py", "lib/context_bubble_viewer.py",
                   "lib/job_conductor.py", "lib/telemetry_ledger.py", "lib/Job", "lib/AI_Extensions"]
        proc = subprocess.run(["ruff", "check", "--select", "F821,F811,E9", "--no-cache", *targets],
                              cwd=str(CHAT105_ROOT), capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
