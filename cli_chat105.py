#!/usr/bin/env python3
"""
cli_chat105.py | Chat105 CLI Mirror | 1.0.0 | 2026-12-03 | Elton Boehnen | RELATIONAL_ID: CHAT105_CLI
License: PolyForm-Noncommercial-1.0.0
Mimics Chat105's exact AI_Core 105 call methods (AIDispatcher, JITKeyHandler,
ProfileModularPreParser, ProfileModularRenderer, InteractionsSessionCoordinator).
"""

import argparse
import json
import logging
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
LIB_DIR = SCRIPT_DIR / "lib"
for lib_subdir_path in (LIB_DIR, LIB_DIR / "Core", LIB_DIR / "AI_Core", LIB_DIR / "AI_Extensions"):
    if str(lib_subdir_path) not in sys.path:
        sys.path.insert(0, str(lib_subdir_path))

from lib_bejson_AI_Core_dispatcher import AIDispatcher
from lib_bejson_AI_Core_interactions_session import InteractionsSessionCoordinator
from lib_bejson_AI_Core_jit_key_handler import JITKeyHandler
from lib_bejson_AI_Core_models import Resolve_Model_Identifier
from chat_profile_bridge import ProfileModularPreParser, ProfileModularRenderer

DIVIDER_49 = "=" * 49

logging.basicConfig(
    level=logging.WARNING,
    format="%(levelname)s: %(message)s",
)
logger = logging.getLogger("cli_chat105")


from lib_bejson_AI_Core_tooling_sandbox import (
    CompositeToolingSystem,
    ContextAndMetaToolingSystem,
    SandboxToolingSystem,
)


def build_chat105_pipeline() -> Dict[str, Any]:
    """Initialize Chat105's exact AI_Core 105 dispatcher and registries."""
    tools_dir = SCRIPT_DIR / "Tools"
    profiles_dir = SCRIPT_DIR / "profiles"
    sandbox_dir = SCRIPT_DIR / "sandbox"
    context_data_dir = SCRIPT_DIR / "data" / "context_bubble"
    history_dir = SCRIPT_DIR / "history"
    tools_dir.mkdir(parents=True, exist_ok=True)

    key_handler = JITKeyHandler()
    dispatcher = AIDispatcher(key_handler=key_handler, auto_register_defaults=True)
    interactions_coordinator = InteractionsSessionCoordinator(tools_dir)

    def _make_tool_handler(tool_entry: Dict[str, Any]):
        tool_name = tool_entry["name"]
        tool_si = tool_entry.get("system_instruction", "")

        def _execute_tool(arguments: Dict[str, Any]) -> str:
            if tool_name == "save_profile_schema":
                tool_mod_dir = str(tools_dir / "save_profile_schema")
                if tool_mod_dir not in sys.path:
                    sys.path.insert(0, tool_mod_dir)
                from save_profile import save_profile_file
                return json.dumps(save_profile_file(
                    filename=str(arguments.get("filename", "generated_profile.105.bejson")),
                    name=str(arguments.get("name", "Generated Profile")),
                    archetype=str(arguments.get("archetype", "Custom Persona")),
                    persona=str(arguments.get("persona", "")),
                    system_instruction=str(arguments.get("system_instruction", "")),
                    temperature=float(arguments.get("temperature", 0.7)),
                    structured_thoughts_enabled=bool(arguments.get("structured_thoughts_enabled", False)),
                ))
            if tool_name == "validate_profile_schema":
                tool_mod_dir = str(tools_dir / "validate_profile_schema")
                if tool_mod_dir not in sys.path:
                    sys.path.insert(0, tool_mod_dir)
                from validate_profile import validate_profile_file
                raw_path = str(arguments.get("profile_path", "")).strip()
                profiles_root = profiles_dir.resolve()
                candidate_path = (profiles_root / Path(raw_path).name).resolve()
                if not candidate_path.is_relative_to(profiles_root):
                    return json.dumps({"valid": False, "errors": ["Profile path must reside inside Chat105/profiles/."]})
                return json.dumps(validate_profile_file(str(candidate_path)))

            prompt_text = (
                f"Execute tool '{tool_name}' with arguments:\n"
                f"{json.dumps(arguments, indent=2)}"
            )
            sub_payload: Dict[str, Any] = {
                "prompt": prompt_text,
                "system_instruction": tool_si,
            }
            tool_dispatch_response = dispatcher.dispatch(
                sub_payload, provider="geminiinteractions", tool_loop_enabled=False
            )
            return str(tool_dispatch_response.get("text", "") or f"[Executed {tool_name}]")

        return _execute_tool

    interactions_system = dispatcher.tooling_registry._registered_tooling_systems_map.get(
        "interactions_tools"
    )
    if interactions_system is not None:
        interactions_coordinator.register_into_tooling_system(
            interactions_system, _make_tool_handler
        )

    sandbox_sys = SandboxToolingSystem(
        sandbox_dir, config_manager=dispatcher.tooling_registry.config_manager
    )
    dispatcher.tooling_registry.register_tooling_system(sandbox_sys)
    context_meta_sys = ContextAndMetaToolingSystem(
        tooling_registry=dispatcher.tooling_registry,
        context_data_dir=context_data_dir,
        history_dir=history_dir,
        sandbox_guard=sandbox_sys.guard,
        config_manager=dispatcher.tooling_registry.config_manager,
    )
    dispatcher.tooling_registry.register_tooling_system(context_meta_sys)
    composite_sys = CompositeToolingSystem(
        [s for s in (interactions_system, sandbox_sys, context_meta_sys) if s is not None]
    )
    dispatcher.tooling_registry.register_tooling_system(composite_sys)

    profile_pre_parser = ProfileModularPreParser()
    dispatcher.parser_registry.register_parser(profile_pre_parser)
    dispatcher.parser_registry.set_pre_parser_enabled(True)
    dispatcher.parser_registry.set_post_parser_enabled(True)

    profile_renderer = ProfileModularRenderer(pre_parser=profile_pre_parser)
    dispatcher.renderer_registry.register_renderer(profile_renderer)
    dispatcher.renderer_registry.set_enabled(True)
    dispatcher.renderer_registry.select_renderer("profile_modular_renderer")

    return {
        "key_handler": key_handler,
        "dispatcher": dispatcher,
        "interactions_coordinator": interactions_coordinator,
        "profile_pre_parser": profile_pre_parser,
        "profile_renderer": profile_renderer,
    }


def dispatch_chat105_turn(
    pipeline: Dict[str, Any],
    prompt: str,
    provider: str = "geminiinteractions",
    model: str = "gemini-3.6-flash",
    session_id: Optional[str] = None,
    active_tool: Optional[str] = None,
    reset_session: bool = False,
    explicit_provider: bool = False,
) -> Dict[str, Any]:
    """Execute a single turn using Chat105's exact dispatch & fallback contract."""
    dispatcher: AIDispatcher = pipeline["dispatcher"]
    interactions_coordinator: InteractionsSessionCoordinator = pipeline[
        "interactions_coordinator"
    ]
    profile_renderer: ProfileModularRenderer = pipeline["profile_renderer"]

    canonical_model = Resolve_Model_Identifier(model) if model else "gemini-3.6-flash"
    session_key = session_id or f"cli-{uuid.uuid4().hex[:8]}"

    request_payload: Dict[str, Any] = {
        "prompt": prompt,
        "model": canonical_model,
        "active_profile": None,
        "current_temper": "neutral",
        "url_context": None,
        "history": [],
        "bubble_context_dir": str(SCRIPT_DIR / "data" / "context"),
        "bubble_config_dir": str(SCRIPT_DIR / "config"),
        "bubble_interval_override": 0,
    }

    if provider == "geminiinteractions":
        request_payload = interactions_coordinator.prepare_request_payload(
            request_payload,
            session_id=session_key,
            active_tool_name=active_tool,
            attachments=None,
            force_new_turn=reset_session,
        )
    elif active_tool:
        tool_entry = interactions_coordinator.get_tool(active_tool)
        if tool_entry and tool_entry.get("system_instruction"):
            request_payload["knowledge_context"] = str(tool_entry["system_instruction"])

    try:
        response_envelope = dispatcher.dispatch(request_payload, provider=provider)
    except Exception as primary_exc:
        if provider == "geminiinteractions" and not explicit_provider:
            logger.warning(
                "Interactions dispatch error (%s); falling back to geminirest.",
                primary_exc,
            )
            fallback_payload = dict(request_payload)
            fallback_payload.pop("previous_interaction_id", None)
            fallback_payload.pop("inputs", None)
            fallback_payload.pop("tools", None)
            if fallback_payload.get("model") == "gemini-3.8-flash":
                fallback_payload["model"] = "gemini-3.6-flash"
            response_envelope = dispatcher.dispatch(
                fallback_payload, provider="geminirest"
            )
        else:
            raise

    interaction_id = str(response_envelope.get("interaction_id", "") or "")
    model_used = str(response_envelope.get("model", "") or canonical_model)
    if interaction_id:
        interactions_coordinator.record_turn(session_key, interaction_id, model=model_used)

    raw_text = str(response_envelope.get("text", "") or "")
    thought_text = str(response_envelope.get("thought", "") or "")
    if thought_text and "<thought>" not in raw_text:
        response_envelope["text"] = f"<thought>{thought_text}</thought>\n{raw_text}"
        response_envelope = profile_renderer.render(response_envelope)

    return response_envelope


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Chat105 CLI Mirror (AI_Core 105)"
    )
    parser.add_argument("prompt", nargs="?", help="Prompt text to dispatch")
    parser.add_argument(
        "--provider",
        default="geminiinteractions",
        help="Provider name (default: geminiinteractions)",
    )
    parser.add_argument(
        "--model",
        default="gemini-3.6-flash",
        help="Model identifier (default: gemini-3.6-flash)",
    )
    parser.add_argument("--session-id", default=None, help="Session ID")
    parser.add_argument("--tool", default=None, help="Active tool name")
    parser.add_argument(
        "--reset-session", action="store_true", help="Force new interaction turn"
    )
    parser.add_argument(
        "--verify-init",
        action="store_true",
        help="Verify AI_Core 105 pipeline initialization only",
    )
    cli_parsed_args = parser.parse_args()

    pipeline = build_chat105_pipeline()

    if cli_parsed_args.verify_init:
        providers = sorted(pipeline["dispatcher"]._registered_providers_map.keys())
        sys.stdout.write(f"{DIVIDER_49}\n")
        sys.stdout.write("Chat105 CLI Mirror: INIT OK\n")
        sys.stdout.write(f"Providers: {', '.join(providers)}\n")
        sys.stdout.write(f"{DIVIDER_49}\n")
        return 0

    if not cli_parsed_args.prompt:
        parser.print_help()
        return 1

    chat_dispatch_response = dispatch_chat105_turn(
        pipeline,
        prompt=cli_parsed_args.prompt,
        provider=cli_parsed_args.provider,
        model=cli_parsed_args.model,
        session_id=cli_parsed_args.session_id,
        active_tool=cli_parsed_args.tool,
        reset_session=cli_parsed_args.reset_session,
        explicit_provider=("--provider" in sys.argv),
    )
    sys.stdout.write(f"{DIVIDER_49}\n")
    sys.stdout.write(f"{chat_dispatch_response.get('text', '')}\n")
    sys.stdout.write(f"{DIVIDER_49}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
