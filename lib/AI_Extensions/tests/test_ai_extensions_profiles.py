"""
Library:         test_ai_extensions_profiles.py
Family:          AI_Extensions
Module Purpose:  Tests for profile_compiler (v3 delegation, temper engine, payload invariants),
                 profile_abstraction (model class, instruction adaptation, output sanitizing, gated
                 parser dispatch), and profile_runtime (static validation, approval gate, sandboxed run).
Version:         2.0.0
Release_Version: 320
Date:            2026-12-04
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   d45e6f70-8192-4abc-bdef-012345678904
"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

_EXT = Path(__file__).resolve().parent.parent
_CORE = _EXT.parent / "AI_Core"
for _p in (_EXT, _CORE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import lib_bejson_AI_Core_profile_extensions as E  # noqa: E402
import lib_bejson_AI_Core_profiles as P  # noqa: E402
from lib_bejson_AI_Core_errors import AIException  # noqa: E402
import lib_bejson_AI_Extensions_profile_abstraction as A  # noqa: E402
import lib_bejson_AI_Extensions_profile_compiler as C  # noqa: E402
import lib_bejson_AI_Extensions_profile_runtime as R  # noqa: E402

PARSER = "import json\ndef parse(raw_text):\n    return json.loads(raw_text)\n"


def _v3(**kw):
    return P.ai_profiles_create("Ada", "Auditor-type", "Dry and exact.", "Be precise.", **kw)


class TemperTests(unittest.TestCase):
    def test_delta_triggers_and_stability(self):
        d = C.ProfileCompiler2.evaluate_temper_delta
        self.assertEqual(d("this is spaghetti code", ["spaghetti"], [], 2), 5)
        self.assertEqual(d("this is spaghetti code", ["spaghetti"], [], 4), 25)
        self.assertEqual(d("clean tests", ["spaghetti"], ["clean"], 2), -5)
        self.assertEqual(d("neutral", ["x"], ["y"], 4), -6)
        self.assertEqual(d("SPAGHETTI", ["Spaghetti"], [], 1), 2)
        self.assertEqual(d("x", [], [], None), -1)
        self.assertEqual(d("x", None, None, None), 0)

    def test_step_bounds(self):
        s = C.ProfileCompiler2.step_temper
        self.assertEqual((s(95, 25), s(3, -25), s(40, 10)), (100, 0, 50))

    def test_descriptor_bands(self):
        g = C.ProfileCompiler2.get_temper_descriptor
        names = [g(t)[0] for t in (0, 20, 21, 50, 51, 75, 76, 89, 90, 99, 100, 500, -5)]
        self.assertEqual(names, ["Monk / Zen", "Monk / Zen", "Composed / Neutral", "Composed / Neutral",
                                 "Agitated / Spiky", "Agitated / Spiky", "Hostile / Scorched-Earth",
                                 "Hostile / Scorched-Earth", "Frothing Mad", "Frothing Mad",
                                 "Critical Meltdown", "Critical Meltdown", "Monk / Zen"])


class PayloadTests(unittest.TestCase):
    def test_v3_block_order_and_invariants(self):
        doc = _v3(Forbidden_Topics=["politics"], Contextual_Knowledge="Domain facts")
        E.ai_profile_ext_attach(doc, "ext_persona_depth", {
            "Persona_Depth_Enabled": True,
            "Irritations": ["spaghetti"],
            "Pleasures": ["tests"],
            "Starting_Temper": 30,
            "Stability": 3,
        })
        E.ai_profile_ext_attach(doc, "ext_structured_output", {
            "Structured_Output_Enabled": True,
            "Output_Instruction": "Wrap in <out>.",
            "Output_Example": "<out>ok</out>",
        })
        text = C.compiler_compile_profile(doc, knowledge_context="CTX", author_override="Use British spelling")
        order = [text.index(m) for m in (
            "AUTHOR DIRECTIVE OVERRIDE:",
            "Name: Ada",
            "FORBIDDEN TOPICS: politics",
            E.INTERNALIZATION_DIRECTIVE,
            E.CORE_KNOWLEDGE_GUARD,
            "OUTPUT INSTRUCTION:",
        )]
        self.assertEqual(order, sorted(order))
        self.assertIn("Temperament: 30/100", text)
        self.assertIn("Domain facts", text)
        self.assertIn("CTX", text)

    def test_persona_depth_disabled_omits_temper(self):
        doc = _v3()
        text = C.compiler_compile_profile(doc, current_temper=90)
        self.assertNotIn(E.INTERNALIZATION_DIRECTIVE, text)
        self.assertNotIn("Temperament:", text)

    def test_legacy_v1_and_v2_rejected(self):
        bad = copy.deepcopy(_v3())
        bad["Records_Type"] = ["AI_Profile_v2"]
        with self.assertRaises(AIException):
            C.compiler_compile_profile(bad)

    def test_author_sync_truncates_bio(self):
        out = C.ProfileCompiler2.sync_to_author_profile({"Name": "Ada", "Persona": "x" * 400})
        self.assertEqual((out["author_display_name"], len(out["author_bio"])), ("Ada", 280))
        self.assertEqual(C.ProfileCompiler2.sync_to_author_profile({"Name": "Z"})["author_bio"], "Z - AI Ecosystem Profile")


class AbstractionTests(unittest.TestCase):
    def test_detect_class(self):
        d = A.profiles_abstraction_detect_model_class
        self.assertEqual(d("ollamalocal", "x"), A.MODEL_CLASS_LOCAL_SLM)
        self.assertEqual(d("LiteRT_LM", None), A.MODEL_CLASS_LOCAL_SLM)
        self.assertEqual(d("geminirest", "gemma-2b-mobile"), A.MODEL_CLASS_LOCAL_SLM)
        self.assertEqual(d("geminirest", "gemini-flash"), A.MODEL_CLASS_CLOUD)
        self.assertEqual(d(None, None), A.MODEL_CLASS_CLOUD)

    def test_adapt_instruction(self):
        long_text = "word " * 1000
        self.assertEqual(A.profiles_abstraction_adapt_instruction(long_text, "geminirest"), long_text.strip())
        local = A.profiles_abstraction_adapt_instruction(long_text, "litertlm", max_prompt_chars=100)
        self.assertIn("condensed for on-device", local)
        self.assertIn("under 30 words", local)
        self.assertLess(len(local), 400)
        self.assertNotIn("LOCAL EXECUTION RULE", A.profiles_abstraction_adapt_instruction("short", "litertlm", signal_mode=False))
        self.assertEqual(A.profiles_abstraction_adapt_instruction("", "litertlm"), "")

    def test_sanitize_output(self):
        s = A.profiles_abstraction_sanitize_output
        self.assertEqual(s('Sure! ```json\n{"a": 1}\n``` hope that helps'), '{"a": 1}')
        self.assertEqual(s('Here you go: {"a": [1, 2]} thanks'), '{"a": [1, 2]}')
        self.assertEqual(s("  plain  "), "plain")
        self.assertEqual(s(None), "")

    def test_run_parser_gate_and_local_fallback(self):
        doc = _v3(Parser_Language="python", Parser=PARSER)
        fp = P.ai_profiles_embedded_fingerprint(doc)
        refused = A.profiles_abstraction_run_parser(doc, '{"a": 1}', [], "geminirest")
        self.assertFalse(refused["success"])
        ok = A.profiles_abstraction_run_parser(doc, '{"a": 1}', [fp], "geminirest")
        self.assertTrue(ok["success"], ok)
        wrapped = A.profiles_abstraction_run_parser(doc, 'Sure!\n```json\n{"a": 1}\n```', [fp], "ollamalocal")
        self.assertTrue(wrapped["success"], wrapped)
        cloud_wrapped = A.profiles_abstraction_run_parser(doc, 'Sure!\n```json\n{"a": 1}\n```', [fp], "geminirest")
        self.assertFalse(cloud_wrapped["success"])


class RuntimeTests(unittest.TestCase):
    def test_validate_python(self):
        v = R.runtime_validate_python_parser
        self.assertEqual(v(PARSER), [])
        self.assertTrue(any("import not allowed: os" in e for e in v("import os\ndef parse(t):\n    return t")))
        self.assertTrue(v("def parse(t):\n    return open('f')"))
        self.assertTrue(v("def parse(t):\n    return t.__class__"))
        self.assertTrue(v("def other(t):\n    return t"))
        self.assertTrue(v("def parse(t:\n"))
        self.assertTrue(v(""))

    def test_validate_javascript(self):
        v = R.runtime_validate_javascript_parser
        self.assertEqual(v("function parse(t){return t}"), [])
        self.assertTrue(v("function parse(t){return fetch('x')}"))
        self.assertTrue(v("function parse(t){return eval(t)}"))
        self.assertTrue(v("const x = 1"))

    def test_fingerprint_changes_with_each_part(self):
        base = R.runtime_fingerprint("python", PARSER, "function render(){}")
        self.assertEqual(len(base), 64)
        self.assertNotEqual(base, R.runtime_fingerprint("python", PARSER + " ", "function render(){}"))
        self.assertNotEqual(base, R.runtime_fingerprint("python", PARSER, "function render(){ }"))
        self.assertEqual(R.runtime_normalize_language("PY"), "python")
        self.assertIsNone(R.runtime_normalize_language("ruby"))

    def test_run_python_parser_result_and_isolation(self):
        out = R.runtime_run_python_parser(PARSER, '{"k": [1, 2]}')
        self.assertTrue(out["success"], out)
        self.assertIn("k", str(out))
        bad = R.runtime_run_python_parser("def parse(t):\n    return 1/0", "x")
        self.assertFalse(bad["success"])
        loop = R.runtime_run_python_parser("def parse(t):\n    while True:\n        pass", "x", timeout=1.0)
        self.assertFalse(loop["success"])

    def test_unsupported_language(self):
        self.assertFalse(R.runtime_run_parser("ruby", "x", "y")["success"])

    def test_profile_gate_and_embedded_load(self):
        plain = _v3()
        self.assertFalse(R.ai_profiles_run_parser(plain, "x", [])["success"])
        self.assertEqual(R.ai_profiles_validate_embedded(plain), [])
        doc = _v3(Parser_Language="python", Parser=PARSER)
        loaded = R.ai_profiles_load_embedded(doc, [])
        self.assertTrue(loaded["success"] and loaded["has_embedded"] and not loaded["approved"])
        self.assertTrue(R.ai_profiles_load_embedded(doc, [loaded["fingerprint"]], syntax_check_js=False)["approved"])
        bad = _v3(Parser_Language="python", Parser="import os\ndef parse(t):\n    return t")
        self.assertFalse(R.ai_profiles_run_parser(bad, "x", [P.ai_profiles_embedded_fingerprint(bad)])["success"])

    def test_language_without_code_is_flagged(self):
        doc = _v3(Parser_Language="python", Parser="def parse(t):\n    return t")
        P.ai_profiles_update_value(doc, "Parser", "")
        self.assertTrue(any("Parser is empty" in e for e in R.ai_profiles_validate_embedded(doc)))

    def test_sandbox_refused_until_approved_and_escapes_script_close(self):
        doc = _v3(Parser_Language="javascript", Parser="function parse(t){return t}", Renderer="function render(p, el){el.textContent = p}")
        refused = R.ai_profiles_build_sandbox(doc, [])
        self.assertFalse(refused["success"])
        self.assertEqual(refused["srcdoc"], "")
        approved = R.ai_profiles_build_sandbox(doc, [P.ai_profiles_embedded_fingerprint(doc)])
        self.assertTrue(approved["success"], approved)
        self.assertEqual(approved["iframe_attributes"], 'sandbox="allow-scripts"')
        self.assertIn("function parse", approved["srcdoc"])


if __name__ == "__main__":
    unittest.main()
