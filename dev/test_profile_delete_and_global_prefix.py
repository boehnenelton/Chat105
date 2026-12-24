"""
Test:            test_profile_delete_and_global_prefix.py
Project:         Chat105
Description:     Verify UI/API profile deletion and global prefixed system instructions independent of profiles.
Version:         1.0.0
Date Created:    2026-12-18
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
License:         PolyForm-Noncommercial-1.0.0
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
for sub in (REPO_ROOT / "lib", REPO_ROOT / "lib" / "Core", REPO_ROOT / "lib" / "AI_Core", REPO_ROOT / "lib" / "AI_Extensions"):
    if sub.exists() and str(sub) not in sys.path:
        sys.path.insert(0, str(sub))

import app as chat105_app
from chat_profile_bridge import ProfileModularPreParser
from lib_bejson_AI_Core_core_bridge import core_load, core_validate


class TestProfileDeleteAndGlobalPrefix(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self._tmpdir.name)
        self.tmp_profiles = self.tmp_root / "profiles"
        self.tmp_profiles.mkdir(parents=True, exist_ok=True)
        self.tmp_config = self.tmp_root / "config"
        self.tmp_config.mkdir(parents=True, exist_ok=True)
        self.tmp_global_path = self.tmp_config / "global_system_instruction.105a.bejson"

        self._orig_profiles_dir = chat105_app.PROFILES_DIR
        self._orig_config_dir = chat105_app.CONFIG_DIR
        self._orig_global_path = chat105_app.GLOBAL_SYS_INSTR_PATH

        chat105_app.PROFILES_DIR = self.tmp_profiles
        chat105_app.CONFIG_DIR = self.tmp_config
        chat105_app.GLOBAL_SYS_INSTR_PATH = self.tmp_global_path

        self.client = chat105_app.app.test_client()
        self.headers = {"Host": "127.0.0.1:5050", "Origin": "http://127.0.0.1:5050"}

    def tearDown(self) -> None:
        chat105_app.PROFILES_DIR = self._orig_profiles_dir
        chat105_app.CONFIG_DIR = self._orig_config_dir
        chat105_app.GLOBAL_SYS_INSTR_PATH = self._orig_global_path
        self._tmpdir.cleanup()

    def _create_profile(self, name: str, filename: str) -> None:
        res = self.client.post(
            "/api/profile/save",
            json={
                "filename": filename,
                "Name": name,
                "Archetype": "Test",
                "Persona": "Concise test persona.",
                "System_Instruction": f"Profile instruction for {name}.",
            },
            headers=self.headers,
        )
        self.assertEqual(res.status_code, 200, res.get_json())

    def test_delete_profile_endpoints_and_last_profile_guard(self) -> None:
        self._create_profile("Alpha", "alpha.105.bejson")
        self._create_profile("Beta", "beta.105.bejson")
        self._create_profile("Gamma", "gamma.105.bejson")

        # DELETE by filename
        res_del = self.client.delete("/api/profile/beta.105.bejson", headers=self.headers)
        self.assertEqual(res_del.status_code, 200, res_del.get_json())
        self.assertEqual(res_del.get_json()["deleted"], "beta.105.bejson")
        self.assertFalse((self.tmp_profiles / "beta.105.bejson").exists())

        # Deleting again returns 404
        res_missing = self.client.delete("/api/profile/beta.105.bejson", headers=self.headers)
        self.assertEqual(res_missing.status_code, 404)

        # POST /api/profile/delete works
        res_post_del = self.client.post(
            "/api/profile/delete",
            json={"filename": "gamma.105.bejson"},
            headers=self.headers,
        )
        self.assertEqual(res_post_del.status_code, 200, res_post_del.get_json())
        self.assertFalse((self.tmp_profiles / "gamma.105.bejson").exists())

        # Last remaining profile cannot be deleted
        res_last = self.client.delete("/api/profile/alpha.105.bejson", headers=self.headers)
        self.assertEqual(res_last.status_code, 400)
        self.assertTrue((self.tmp_profiles / "alpha.105.bejson").exists())

        # Invalid filename / traversal rejected
        res_bad = self.client.post(
            "/api/profile/delete",
            json={"filename": "../evil.105.bejson"},
            headers=self.headers,
        )
        self.assertEqual(res_bad.status_code, 400)

    def test_global_system_instruction_persistence_and_toggle(self) -> None:
        res_init = self.client.get("/api/system_instruction/global", headers=self.headers)
        self.assertEqual(res_init.status_code, 200)
        init_body = res_init.get_json()
        self.assertEqual(init_body["instruction_text"], "")
        self.assertTrue(init_body["enabled"])

        # Save global prefix
        prefix_text = "ALWAYS answer in plain factual prose without filler."
        res_save = self.client.post(
            "/api/system_instruction/global",
            json={"enabled": True, "instruction_text": prefix_text},
            headers=self.headers,
        )
        self.assertEqual(res_save.status_code, 200, res_save.get_json())
        self.assertTrue(self.tmp_global_path.is_file())

        # Validate BEJSON 105a document on disk
        doc = core_load(self.tmp_global_path, validate=True)
        self.assertEqual(core_validate(doc), [])
        self.assertEqual(doc["Format_Version"], "105a")
        self.assertEqual(chat105_app.get_active_global_system_instruction_prefix(), prefix_text)

        # Disable without erasing text
        res_disable = self.client.post(
            "/api/system_instruction/global",
            json={"enabled": False},
            headers=self.headers,
        )
        self.assertEqual(res_disable.status_code, 200)
        self.assertEqual(res_disable.get_json()["instruction_text"], prefix_text)
        self.assertEqual(chat105_app.get_active_global_system_instruction_prefix(), "")

    def test_bridge_prepends_global_prefix_independently_of_profiles(self) -> None:
        parser = ProfileModularPreParser()
        prefix = "GLOBAL RULE: Prefix verified."

        # With a profile
        payload_with_profile = {
            "prompt": "Hello",
            "active_profile": {
                "Name": "Tester",
                "Archetype": "QA",
                "Persona": "Direct.",
                "System_Instruction": "Profile baseline instruction.",
                "Persona_Depth_Enabled": False,
            },
            "global_system_instruction_prefix": prefix,
        }
        out_with = parser.parse_pre(payload_with_profile)
        sys_instr = out_with["system_instruction"]
        self.assertTrue(sys_instr.startswith("=== [GLOBAL SYSTEM INSTRUCTIONS] ===\n" + prefix))
        self.assertIn("Profile baseline instruction.", sys_instr)
        self.assertTrue(out_with["_profile_telemetry"]["global_prefix_active"])

        # Without any profile
        payload_no_profile = {
            "prompt": "Hello",
            "system_instruction": "Ad-hoc instruction.",
            "global_system_instruction_prefix": prefix,
        }
        out_no = parser.parse_pre(payload_no_profile)
        self.assertTrue(out_no["system_instruction"].startswith("=== [GLOBAL SYSTEM INSTRUCTIONS] ===\n" + prefix))
        self.assertIn("Ad-hoc instruction.", out_no["system_instruction"])

    def test_ui_template_contains_controls(self) -> None:
        html_text = (REPO_ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        for token in (
            "deleteProfile(",
            "deleteEditingProfile()",
            "id=\"btnDeleteProfile\"",
            "id=\"globalSystemInstructionCard\"",
            "id=\"globalSysInstrTextarea\"",
            "saveGlobalSystemInstruction()",
            "openGlobalSystemInstructionsSettings()",
        ):
            self.assertIn(token, html_text, f"Missing UI token: {token}")


if __name__ == "__main__":
    unittest.main()
