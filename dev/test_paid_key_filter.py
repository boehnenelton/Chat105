"""
test_paid_key_filter.py | Unit tests for optional secureenv paid_only / required_flags / excluded_flags filtering in Chat105/lib/AI_Core | 1.0.0 | 2026-12-05 | Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton | 7a1d8b3e-22c4-4f91-a8d0-1c2b3d4e5f6a
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional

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

from lib_bejson_AI_Core_client_base import BaseAIClient  # noqa: E402
from lib_bejson_AI_Core_dispatcher import AIDispatcher  # noqa: E402
from lib_bejson_AI_Core_env_vault import AIEnvVault  # noqa: E402
from lib_bejson_AI_Core_errors import AIException  # noqa: E402
from lib_bejson_AI_Core_jit_key_handler import JITKeyHandler  # noqa: E402


def _make_secureenv_doc(rows: List[List[Any]]) -> Dict[str, Any]:
    return {
        "Format": "BEJSON",
        "Format_Version": "104a",
        "Format_Creator": "Elton Boehnen",
        "Records_Type": ["GlobalEnv"],
        "Fields": [
            {"name": "var_name", "type": "string"},
            {"name": "var_value", "type": "string"},
            {"name": "flags", "type": "array"},
        ],
        "Values": rows,
    }


class PaidKeyFilterTests(unittest.TestCase):
    def test_paid_only_required_and_excluded_flags_filtering(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            vault_file = Path(temp_dir) / "secureenv_file.json"
            vault_file.write_text(
                json.dumps(
                    _make_secureenv_doc([
                        ["GEMINI_KEY_1", "AIzaFreeKey111111111111111111", ["free"]],
                        ["GEMINI_KEY_2", "AIzaPaidKey222222222222222222", ["paid"]],
                        ["GEMINI_KEY_3", "AIzaPaidBackup33333333333333", ["paid", "backup"]],
                    ])
                ),
                encoding="utf-8",
            )

            vault = AIEnvVault(secureenv_path=vault_file)
            key_handler = JITKeyHandler(vault=vault)

            # Default (no filter): returns all 3 keys
            all_keys = key_handler.resolve_keys("geminirest", vault_path=vault_file, allow_process_env=False)
            self.assertEqual(len(all_keys), 3)

            # paid_only=True: skips free key
            paid_keys = key_handler.resolve_keys(
                "geminirest",
                vault_path=vault_file,
                allow_process_env=False,
                paid_only=True,
            )
            self.assertEqual([name for name, _ in paid_keys], ["GEMINI_KEY_2", "GEMINI_KEY_3"])

            # paid_only=True + excluded_flags=["backup"]: only GEMINI_KEY_2
            primary_paid_keys = key_handler.resolve_keys(
                "geminirest",
                vault_path=vault_file,
                allow_process_env=False,
                paid_only=True,
                excluded_flags=["backup"],
            )
            self.assertEqual([name for name, _ in primary_paid_keys], ["GEMINI_KEY_2"])

            # Dispatcher.dispatch with paid_only=True uses only paid key
            seen_keys: List[Optional[str]] = []

            class CaptureClient(BaseAIClient):
                provider_name = "geminirest"

                def execute_call(self, provider_payload, api_key=None, model=None, timeout=60):
                    seen_keys.append(api_key)
                    return {
                        "candidates": [{"content": {"parts": [{"text": "Paid OK"}], "role": "model"}}],
                        "usageMetadata": {"promptTokenCount": 2, "candidatesTokenCount": 2},
                    }

            dispatcher = AIDispatcher(key_handler=key_handler, auto_register_defaults=False)
            dispatcher.register_provider(CaptureClient())
            resp = dispatcher.dispatch(
                {"prompt": "Hello paid"},
                provider="geminirest",
                vault_path=vault_file,
                tool_loop_enabled=False,
                paid_only=True,
                excluded_flags=["backup"],
            )
            self.assertEqual(resp["text"], "Paid OK")
            self.assertEqual(seen_keys, ["AIzaPaidKey222222222222222222"])

            # Missing required flag raises AIException
            with self.assertRaises(AIException):
                key_handler.acquire_key(
                    "geminirest",
                    vault_path=vault_file,
                    allow_process_env=False,
                    required_flags=["enterprise"],
                )


if __name__ == "__main__":
    unittest.main()
