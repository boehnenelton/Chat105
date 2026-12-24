"""
Tests for dev/security_ast_guard.py — verifies Python AST secret detection,
forbidden file blocking, allow-marker handling, and clean pass on Chat105.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_CHAT_ROOT = Path(__file__).resolve().parent.parent
if str(_CHAT_ROOT / "dev") not in sys.path:
    sys.path.insert(0, str(_CHAT_ROOT / "dev"))

import security_ast_guard as guard  # noqa: E402


class TestSecurityASTGuard(unittest.TestCase):
    def test_detects_hardcoded_google_and_github_tokens_via_ast(self) -> None:
        sample_py = (  # security-guard: allow
            'API_KEY = "AIzaSyD9kL2mN4pQ6rS8tU0vW2xY4zA6bC8dE0f"\n'  # security-guard: allow
            'cfg = {"github_token": "ghp_9xK2mN4pQ6rS8tU0vW2xY4zA6bC8dE0fG1h2"}\n'  # security-guard: allow
        )
        findings = guard.scan_file_content("app_sample.py", sample_py)
        rule_ids = {f.rule_id for f in findings}
        self.assertIn("SEC_GOOGLE_API_KEY", rule_ids)
        self.assertIn("SEC_GITHUB_PAT", rule_ids)

    def test_detects_high_entropy_secret_assignment_and_respects_allow_marker(self) -> None:
        sample_py = 'client_secret = "9xK2mN4pQ6rS8tU0vW2xY4zA6bC8dE"\n'
        findings = guard.scan_file_content("service.py", sample_py)
        self.assertTrue(any(f.rule_id == "SEC_AST_HARDCODED_SECRET_LITERAL" for f in findings))

        allowed_py = 'client_secret = "9xK2mN4pQ6rS8tU0vW2xY4zA6bC8dE"  # security-guard: allow\n'
        self.assertEqual(guard.scan_file_content("service.py", allowed_py), [])

    def test_blocks_forbidden_secret_and_snapshot_files(self) -> None:
        self.assertTrue(guard.scan_file_content("config/secureenv_file.json", "{}"))
        self.assertTrue(guard.scan_file_content(".env", "FOO=bar"))
        self.assertTrue(guard.scan_file_content("data/telemetry/snapshots/bubble_1.json", "{}"))
        self.assertTrue(guard.scan_file_content("certs/id_ed25519", "key"))

    def test_chat105_tracked_repo_passes_cleanly(self) -> None:
        rc = guard.main(["--repo", str(_CHAT_ROOT), "--tracked"])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
