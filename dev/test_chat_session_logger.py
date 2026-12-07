"""
test_chat_session_logger.py | Unit and Flask integration tests for AI_Core physical 105a session chat logs | 2.0.0 | 2026-12-05 | Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton | b3f19d04-7c21-4d89-8e1a-55c9e01f2b3a
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
for module_path in (
    str(REPO_ROOT),
    str(REPO_ROOT / "lib"),
    str(REPO_ROOT / "lib" / "Core"),
    str(REPO_ROOT / "lib" / "AI_Core"),
    str(REPO_ROOT / "lib" / "AI_Extensions"),
):
    if module_path not in sys.path:
        sys.path.insert(0, module_path)

from lib_bejson_AI_Core_session_logger import (  # noqa: E402
    SessionLogExtensionParser,
    append_session_chat_log,
    list_history_scopes,
    list_history_sessions,
    read_session_chat_logs,
    resolve_session_log_path,
)
from lib_bejson_Core_bejson_validator import (  # noqa: E402
    bejson_validator_check_105_strict_integrity,
    validate_bejson,
)


class ChatSessionLoggerTests(unittest.TestCase):
    def test_per_profile_and_global_session_logging_with_date_started_and_debug_log(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            history_root_dir = Path(temp_dir)

            # 1. Per-profile session logging (debug_enabled=False -> debug_log must stay empty)
            first_result = append_session_chat_log(
                history_root_dir,
                session_id="sess_alpha",
                sent="Hello AIzaSySecretLeakKey1234567890",
                received="Hi back!",
                token_usage={"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
                debug_errors="",
                debug_log={"provider": "geminirest", "elapsed_ms": 42},
                debug_enabled=False,
                tool_calls=[{"name": "lookup_doc", "status": "ok"}],
                profile_filename="leethaxor69.105.bejson",
                per_profile=True,
                started_date_str="26-12-05",
            )
            expected_profile_path = history_root_dir / "leethaxor69" / "sess_alpha" / "26-12-05_.bejson"
            self.assertEqual(first_result["file_path"], str(expected_profile_path))
            self.assertTrue(expected_profile_path.is_file())

            # Reusing same session on a later date must keep writing to the start-date file!
            second_result = append_session_chat_log(
                history_root_dir,
                session_id="sess_alpha",
                sent="Follow-up turn",
                received="Second reply",
                token_usage={"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10},
                debug_log={"provider": "geminirest", "elapsed_ms": 99},
                debug_enabled=True,
                profile_filename="leethaxor69.105.bejson",
                per_profile=True,
                started_date_str="26-12-06",
            )
            self.assertEqual(second_result["file_path"], str(expected_profile_path))

            # 2. Global session logging (per_profile=False)
            global_result = append_session_chat_log(
                history_root_dir,
                session_id="sess_global",
                sent="Global turn",
                received="Global reply",
                token_usage={},
                debug_errors="RuntimeError: upstream timeout",
                debug_log={"provider": "geminiinteractions", "elapsed_ms": 150},
                debug_enabled=True,
                tool_calls=[],
                profile_filename="default.105.bejson",
                per_profile=False,
                started_date_str="26-12-05",
            )
            expected_global_path = history_root_dir / "sess_global" / "26-12-05_.bejson"
            self.assertEqual(global_result["file_path"], str(expected_global_path))
            self.assertTrue(expected_global_path.is_file())

            # Validate 105a structure & strict integrity
            document_dict = json.loads(expected_profile_path.read_text(encoding="utf-8"))
            self.assertEqual(document_dict["Format"], "BEJSON")
            self.assertEqual(document_dict["Format_Version"], "105a")
            self.assertEqual(document_dict["Records_Type"], ["Chat_Session_Log"])
            self.assertEqual(document_dict["Session_Scope"], "profile")
            self.assertEqual(document_dict["Profile_Slug"], "leethaxor69")
            self.assertEqual(document_dict["Started_Date"], "26-12-05")
            self.assertTrue(validate_bejson(document_dict).valid)
            self.assertEqual(bejson_validator_check_105_strict_integrity(document_dict), [])

            # Verify scopes, sessions, secret redaction, and conditional debug_log
            scopes_list = list_history_scopes(history_root_dir)
            self.assertEqual({entry["scope"] for entry in scopes_list}, {"global", "profile:leethaxor69"})

            alpha_sessions = list_history_sessions(history_root_dir, scope="profile:leethaxor69")
            self.assertEqual(len(alpha_sessions), 1)
            self.assertEqual(alpha_sessions[0]["entry_count"], 2)

            alpha_entries = read_session_chat_logs(
                history_root_dir,
                session_id="sess_alpha",
                scope="profile:leethaxor69",
            )
            self.assertEqual(len(alpha_entries), 2)
            self.assertNotIn("AIzaSySecretLeakKey1234567890", alpha_entries[0]["sent"])
            self.assertEqual(alpha_entries[0]["debug_log"], "")
            self.assertIn("elapsed_ms", alpha_entries[1]["debug_log"])
            self.assertIn("lookup_doc", alpha_entries[0]["tool_calls"])

    def test_session_log_extension_parser_post_hook(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            history_root_dir = Path(temp_dir)
            extension_parser = SessionLogExtensionParser(history_root_dir)
            envelope_dict = {
                "text": "Extension logged reply",
                "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7},
                "tool_calls": [],
                "_session_log_context": {
                    "session_id": "sess_ext",
                    "sent": "Extension prompt",
                    "profile_filename": "default.105.bejson",
                    "per_profile": True,
                    "debug_enabled": True,
                    "debug_log": {"hook": "extension_post"},
                },
            }
            updated_envelope = extension_parser.parse_extension_post(envelope_dict)
            self.assertIn("_session_log_result", updated_envelope)
            logged_entries = read_session_chat_logs(
                history_root_dir,
                session_id="sess_ext",
                scope="profile:default",
            )
            self.assertEqual(len(logged_entries), 1)
            self.assertEqual(logged_entries[0]["received"], "Extension logged reply")
            self.assertIn("extension_post", logged_entries[0]["debug_log"])

    def test_flask_session_config_and_logs_endpoints(self) -> None:
        import app as chat_app

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_history_dir = Path(temp_dir)
            mock_envelope = {
                "text": "Mocked reply",
                "rendered_output": "<p>Mocked reply</p>",
                "provider": "geminirest",
                "model": "gemini-3.6-flash",
                "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
                "tool_calls": [{"name": "demo_tool", "args": {"q": "ok"}}],
            }
            original_per_profile = chat_app.app_config.get("per_profile_sessions", True)
            with patch.object(chat_app, "CHAT_LOGS_DIR", temp_history_dir), patch.object(
                chat_app, "HISTORY_DIR", temp_history_dir
            ), patch.object(chat_app.dispatcher, "dispatch", return_value=mock_envelope):
                try:
                    client = chat_app.app.test_client()

                    # Ensure per_profile_sessions=True writes to history/leethaxor69/sess_flask_test/<yy-mm-dd>_.bejson
                    cfg_resp = client.get("/api/session/config", headers={"Host": "127.0.0.1:5050"})
                    self.assertEqual(cfg_resp.status_code, 200)
                    self.assertTrue(cfg_resp.get_json()["per_profile_sessions"])

                    chat_resp = client.post(
                        "/api/chat",
                        json={
                            "prompt": "Test session log prompt",
                            "session_id": "sess_flask_test",
                            "profile_filename": "leethaxor69.105.bejson",
                            "provider": "geminirest",
                        },
                        headers={"Host": "127.0.0.1:5050"},
                    )
                    self.assertEqual(chat_resp.status_code, 200)
                    expected_path = resolve_session_log_path(
                        temp_history_dir,
                        session_id="sess_flask_test",
                        profile_filename="leethaxor69.105.bejson",
                        per_profile=True,
                    )
                    self.assertTrue(expected_path.is_file())

                    logs_resp = client.get(
                        "/api/chat/logs?scope=profile:leethaxor69&session_id=sess_flask_test",
                        headers={"Host": "127.0.0.1:5050"},
                    )
                    self.assertEqual(logs_resp.status_code, 200)
                    payload = logs_resp.get_json()
                    self.assertEqual(payload["count"], 1)
                    entry = payload["logs"][0]
                    self.assertEqual(entry["session_id"], "sess_flask_test")
                    self.assertEqual(entry["profile"], "leethaxor69")
                    self.assertEqual(entry["sent"], "Test session log prompt")
                    self.assertEqual(entry["received"], "Mocked reply")
                    self.assertIn("demo_tool", entry["tool_calls"])
                finally:
                    chat_app.app_config["per_profile_sessions"] = original_per_profile


if __name__ == "__main__":
    unittest.main()
