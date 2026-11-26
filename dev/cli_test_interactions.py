#!/usr/bin/env python3
"""
Name:           cli_test_interactions.py
Description:    CLI verification tool for Chat105 using the exact same AI_Core,
                AI_Extensions, Core, and chat_profile_bridge imports and dispatch
                pipeline as app.py. Verifies Turn-1/Turn-2 Interactions chaining,
                Tools/ directory discovery, and live or mocked API calls.
Version:        1.0.0
Date Created:   2026-11-26
Author Credit:  Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
License:        PolyForm-Noncommercial-1.0.0
RELATIONAL_ID:  8e41b2c0-7a91-4d38-b52f-91c8d30e4a11
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest import mock

# ── 1. Script-Relative Portability & Same Library Imports as app.py ──────────
SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
LIB_DIR = REPO_ROOT / "lib"
PROFILES_DIR = REPO_ROOT / "profiles"
TOOLS_DIR = REPO_ROOT / "Tools"
CONFIG_DIR = REPO_ROOT / "config"
CONFIG_PATH = CONFIG_DIR / "config.json"

for p in (REPO_ROOT, LIB_DIR, LIB_DIR / "Core", LIB_DIR / "AI_Core", LIB_DIR / "AI_Extensions"):
    if p.exists() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

from lib_bejson_AI_Core_bubble_allotments import register_builtin_allotments  # noqa: E402
from lib_bejson_AI_Core_context_bubble import ai_bubble_clear_allotments, ai_bubble_init  # noqa: E402
from lib_bejson_AI_Core_context_files import ai_attachment_files_init, ai_context_files_init  # noqa: E402
from lib_bejson_AI_Core_dispatcher import AIDispatcher  # noqa: E402
from lib_bejson_AI_Core_interactions_session import InteractionsSessionCoordinator  # noqa: E402
from lib_bejson_AI_Core_jit_key_handler import JITKeyHandler  # noqa: E402
from lib_bejson_AI_Core_models import Resolve_Model_Identifier  # noqa: E402
from lib_bejson_AI_Core_profiles import ai_profiles_load, ai_profiles_row  # noqa: E402
from chat_profile_bridge import ProfileModularPreParser, ProfileModularRenderer  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] [%(name)s]: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("cli_test_interactions")

DIVIDER_49 = "=" * 49
SUBDIV_49 = "-" * 49


def _load_app_config() -> Dict[str, Any]:
    if CONFIG_PATH.is_file():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Failed to read config.json: %s", exc)
    return {}


def _build_runtime(context_dir: Path, app_config: Dict[str, Any]):
    """Initialize the exact same AI_Core pipeline used by app.py."""
    ai_bubble_clear_allotments()
    register_builtin_allotments()
    freq = int(app_config.get("context_injection_frequency", 7) or 7)
    ai_bubble_init(context_dir, CONFIG_DIR, default_interval=max(1, freq))
    ai_context_files_init(context_dir)
    ai_attachment_files_init(context_dir)

    key_handler = JITKeyHandler()
    secureenv_ptr = str(app_config.get("secureenv_path") or "").strip()
    if secureenv_ptr and Path(secureenv_ptr).is_file():
        key_handler.vault.load_vault(secureenv_path=Path(secureenv_ptr))

    dispatcher = AIDispatcher(key_handler=key_handler, auto_register_defaults=True)
    coordinator = InteractionsSessionCoordinator(TOOLS_DIR)

    profile_pre_parser = ProfileModularPreParser()
    dispatcher.parser_registry.register_parser(profile_pre_parser)
    dispatcher.parser_registry.set_pre_parser_enabled(True)
    dispatcher.parser_registry.set_post_parser_enabled(True)

    profile_renderer = ProfileModularRenderer(pre_parser=profile_pre_parser)
    dispatcher.renderer_registry.register_renderer(profile_renderer)
    dispatcher.renderer_registry.set_enabled(True)
    dispatcher.renderer_registry.select_renderer("profile_modular_renderer")

    return key_handler, dispatcher, coordinator, context_dir


def _load_profile(profile_name: Optional[str]) -> Optional[Dict[str, Any]]:
    if not PROFILES_DIR.exists():
        return None
    if profile_name:
        candidate = PROFILES_DIR / profile_name
        if candidate.is_file():
            return ai_profiles_row(ai_profiles_load(candidate))
    for path in sorted(PROFILES_DIR.glob("*.105.bejson")):
        return ai_profiles_row(ai_profiles_load(path))
    return None


def run_mock_verification(model: str, profile_name: Optional[str], tool_name: Optional[str]) -> int:
    app_config = _load_app_config()
    with tempfile.TemporaryDirectory(prefix="cli_test_inter_") as tmp_str:
        context_dir = Path(tmp_str) / "context_bubble"
        key_handler, dispatcher, coordinator, ctx_dir = _build_runtime(context_dir, app_config)

        tools = coordinator.list_tools()
        profile_dict = _load_profile(profile_name)
        canonical_model = Resolve_Model_Identifier(model)
        captured_payloads: List[Dict[str, Any]] = []

        def _fake_interactions_call(provider_payload, api_key, model):
            captured_payloads.append(dict(provider_payload))
            turn_idx = len(captured_payloads)
            return {
                "id": f"cli-mock-inter-{turn_idx}",
                "status": "completed",
                "steps": [
                    {"type": "thought_summary", "summary": f"Turn {turn_idx} verified."},
                    {"type": "model_output", "content": [{"type": "text", "text": f"Mock Interactions Turn {turn_idx} OK."}]},
                ],
            }

        inter_client = dispatcher._registered_providers_map["geminiinteractions"]
        session_id = "cli-mock-session"

        with mock.patch.object(key_handler, "acquire_key", return_value="MOCK_KEY_123456"):
            with mock.patch.object(inter_client, "execute_call", side_effect=_fake_interactions_call):
                # Turn 1
                p1 = coordinator.prepare_request_payload(
                    {
                        "model": canonical_model,
                        "prompt": "Verify Turn 1 system_instruction.",
                        "active_profile": profile_dict,
                        "bubble_context_dir": str(ctx_dir),
                        "bubble_config_dir": str(CONFIG_DIR),
                    },
                    session_id=session_id,
                )
                r1 = dispatcher.dispatch(p1, provider="geminiinteractions")
                coordinator.record_turn(session_id, r1.get("interaction_id"))

                # Turn 2
                p2 = coordinator.prepare_request_payload(
                    {
                        "model": canonical_model,
                        "prompt": "Verify Turn 2 previous_interaction_id.",
                        "active_profile": profile_dict,
                        "bubble_context_dir": str(ctx_dir),
                        "bubble_config_dir": str(CONFIG_DIR),
                    },
                    session_id=session_id,
                )
                r2 = dispatcher.dispatch(p2, provider="geminiinteractions")
                coordinator.record_turn(session_id, r2.get("interaction_id"))

                # Direct Tool Turn (if tool available)
                r3 = None
                if tool_name and coordinator.get_tool(tool_name):
                    p3 = coordinator.prepare_request_payload(
                        {
                            "model": canonical_model,
                            "prompt": "Verify direct tool injection.",
                            "active_profile": profile_dict,
                            "bubble_context_dir": str(ctx_dir),
                            "bubble_config_dir": str(CONFIG_DIR),
                        },
                        session_id=session_id,
                        active_tool_name=tool_name,
                    )
                    r3 = dispatcher.dispatch(p3, provider="geminiinteractions")

        assert "system_instruction" in captured_payloads[0], "Turn 1 missing system_instruction"
        assert "previous_interaction_id" not in captured_payloads[0], "Turn 1 unexpected previous_interaction_id"
        assert captured_payloads[1].get("previous_interaction_id") == "cli-mock-inter-1", "Turn 2 missing previous_interaction_id"
        assert "system_instruction" not in captured_payloads[1], "Turn 2 should omit system_instruction"
        if r3 is not None:
            assert "system_instruction" in captured_payloads[2], "Direct tool turn missing system_instruction"
            assert "previous_interaction_id" not in captured_payloads[2], "Direct tool turn should be unchained"

        sys.stdout.write(f"{DIVIDER_49}\n")
        sys.stdout.write(" Chat105 CLI Interactions Verifier (MOCK)\n")
        sys.stdout.write(f"{DIVIDER_49}\n")
        sys.stdout.write(f" Model     : {canonical_model}\n")
        sys.stdout.write(f" Tools     : {len(tools)} ({', '.join(t['name'] for t in tools) or 'none'})\n")
        sys.stdout.write(f" Turn 1 ID : {r1.get('interaction_id')}\n")
        sys.stdout.write(f" Turn 2 ID : {r2.get('interaction_id')} (chained)\n")
        if r3 is not None:
            sys.stdout.write(f" Tool Turn : {tool_name} -> {r3.get('interaction_id')}\n")
        sys.stdout.write(f"{SUBDIV_49}\n")
        sys.stdout.write(" [✓] ALL MOCK INTERACTIONS CHECKS PASSED\n")
        sys.stdout.write(f"{DIVIDER_49}\n")
        return 0


def run_live_verification(model: str, prompt: str, profile_name: Optional[str], tool_name: Optional[str]) -> int:
    app_config = _load_app_config()
    with tempfile.TemporaryDirectory(prefix="cli_test_live_") as tmp_str:
        context_dir = Path(tmp_str) / "context_bubble"
        _, dispatcher, coordinator, ctx_dir = _build_runtime(context_dir, app_config)

        tools = coordinator.list_tools()
        profile_dict = _load_profile(profile_name)
        canonical_model = Resolve_Model_Identifier(model)
        session_id = "cli-live-session"

        sys.stdout.write(f"{DIVIDER_49}\n")
        sys.stdout.write(" Chat105 CLI Interactions Verifier (LIVE)\n")
        sys.stdout.write(f"{DIVIDER_49}\n")
        sys.stdout.write(f" Model : {canonical_model}\n")
        sys.stdout.write(f" Tools : {len(tools)} ({', '.join(t['name'] for t in tools) or 'none'})\n")
        sys.stdout.write(f"{SUBDIV_49}\n")

        # Turn 1
        p1 = coordinator.prepare_request_payload(
            {
                "model": canonical_model,
                "prompt": prompt,
                "active_profile": profile_dict,
                "bubble_context_dir": str(ctx_dir),
                "bubble_config_dir": str(CONFIG_DIR),
            },
            session_id=session_id,
            active_tool_name=tool_name if tool_name and coordinator.get_tool(tool_name) else None,
        )
        r1 = dispatcher.dispatch(p1, provider="geminiinteractions")
        id1 = str(r1.get("interaction_id") or "")
        text1 = str(r1.get("text") or "").strip()
        coordinator.record_turn(session_id, id1)
        sys.stdout.write(f" Turn 1 ID   : {id1 or 'NONE'}\n")
        sys.stdout.write(f" Turn 1 Text : {text1[:140]}\n")

        # Turn 2 (chained via previous_interaction_id)
        p2 = coordinator.prepare_request_payload(
            {
                "model": canonical_model,
                "prompt": "Reply with exactly: CHAIN_OK",
                "active_profile": profile_dict,
                "bubble_context_dir": str(ctx_dir),
                "bubble_config_dir": str(CONFIG_DIR),
            },
            session_id=session_id,
        )
        r2 = dispatcher.dispatch(p2, provider="geminiinteractions")
        id2 = str(r2.get("interaction_id") or "")
        text2 = str(r2.get("text") or "").strip()
        sys.stdout.write(f" Turn 2 ID   : {id2 or 'NONE'}\n")
        sys.stdout.write(f" Turn 2 Text : {text2[:140]}\n")
        sys.stdout.write(f"{SUBDIV_49}\n")
        if id1 and id2 and text1 and text2:
            sys.stdout.write(" [✓] LIVE INTERACTIONS CALL & CHAIN VERIFIED\n")
            sys.stdout.write(f"{DIVIDER_49}\n")
            return 0
        sys.stdout.write(" [✗] LIVE INTERACTIONS VERIFICATION INCOMPLETE\n")
        sys.stdout.write(f"{DIVIDER_49}\n")
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Chat105 CLI Interactions Dispatch Verifier")
    parser.add_argument("--live", action="store_true", help="Execute live /v1beta/interactions calls using secureenv keys")
    parser.add_argument("--mock", action="store_true", help="Execute deterministic offline mock verification (default)")
    parser.add_argument("--model", default="gemini-3.6-flash", help="Target Gemini model ID")
    parser.add_argument("--profile", default=None, help="Optional profile filename in profiles/")
    parser.add_argument("--tool", default="web_ui_decomposer", help="Optional tool name in Tools/")
    parser.add_argument("--prompt", default="Reply with exactly: INTERACTIONS_OK", help="Prompt for live Turn 1")
    args = parser.parse_args()

    if args.live:
        return run_live_verification(args.model, args.prompt, args.profile, args.tool)
    return run_mock_verification(args.model, args.profile, args.tool)


if __name__ == "__main__":
    sys.exit(main())
