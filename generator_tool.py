#!/usr/bin/env python3
"""
Name: generator_tool.py
Description: Chat105 Profile & Chunked-104a Tool Generator mimicking Chat105's AI_Core client call with embedded AI_Profile_v3 generator libs.
Version: 1.1.0
Date Created: 2026-11-28
Author: Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
License: PolyForm-Noncommercial-1.0.0
RELATIONAL_ID: 6e5c4b3a-2d1f-4a9e-8c7b-5f4e3d2c1b0a
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import select
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
LIB_DIR = SCRIPT_DIR / "lib"
CONFIG_DIR = SCRIPT_DIR / "config"
PROFILES_DIR = SCRIPT_DIR / "profiles"
TOOLS_DIR = SCRIPT_DIR / "Tools"
CONFIG_FILE = CONFIG_DIR / "config.json"

for lib_subpath in (LIB_DIR, LIB_DIR / "Core", LIB_DIR / "AI_Core", LIB_DIR / "AI_Extensions"):
    if str(lib_subpath) not in sys.path:
        sys.path.insert(0, str(lib_subpath))

from chat_profile_bridge import ProfileModularPreParser, ProfileModularRenderer
from lib_bejson_AI_Core_core_bridge import core_load_json
from lib_bejson_AI_Core_dispatcher import AIDispatcher
from lib_bejson_AI_Core_interactions_session import InteractionsSessionCoordinator
from lib_bejson_AI_Core_jit_key_handler import JITKeyHandler
from lib_bejson_AI_Core_local_guard import redact_secrets
from lib_bejson_AI_Core_models import Resolve_Model_Identifier
from lib_bejson_AI_Core_profile_generator import (
    EMBEDDED_PROFILE_GENERATOR_PROFILE,
    get_embedded_profile_generator_row,
    parse_and_build_profile_from_response,
)
from lib_bejson_AI_Core_profiles import ai_profiles_row, ai_profiles_validate
from lib_bejson_AI_Core_tool_generator import (
    EMBEDDED_TOOL_GENERATOR_PROFILE,
    get_embedded_tool_generator_row,
    parse_and_build_tool_from_response,
)

DIVIDER_49 = "=" * 49
SECUREENV_RELATIVE_PARTS = (".env", "secure", "secureenv_file.json")


class _RedactingLogFilter(logging.Filter):
    """Scrub key/token-shaped text from every log record."""

    def filter(self, log_record: logging.LogRecord) -> bool:
        try:
            log_record.msg = redact_secrets(log_record.getMessage(), 4000)
            log_record.args = ()
        except Exception:
            pass
        return True


logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
)
logger = logging.getLogger("Chat105_Generator_Tool")
for root_handler in logging.getLogger().handlers:
    root_handler.addFilter(_RedactingLogFilter())


def discover_secureenv_path() -> Optional[Path]:
    """Locate the secureenv file using Chat105's config pointer, env vars, or ancestor .env/secure/secureenv_file.json."""
    if CONFIG_FILE.is_file():
        loaded_cfg = core_load_json(CONFIG_FILE)
        if isinstance(loaded_cfg, dict):
            saved_pointer = str(loaded_cfg.get("secureenv_path") or "").strip()
            if saved_pointer:
                saved_candidate = Path(saved_pointer).expanduser()
                if saved_candidate.is_file():
                    return saved_candidate

    for env_var_name in ("BEJSON_SECUREENV_FILE", "SECUREENV_FILE"):
        env_var_value = os.environ.get(env_var_name)
        if env_var_value:
            env_candidate = Path(env_var_value).expanduser()
            if env_candidate.is_file():
                return env_candidate

    for ancestor_directory in SCRIPT_DIR.parents:
        default_candidate = ancestor_directory.joinpath(*SECUREENV_RELATIVE_PARTS)
        if default_candidate.is_file():
            return default_candidate

    return None


_DIVIDER_ONLY_LINE_PATTERN = re.compile(r"^[\s\-=_*#~`<>|]+$")
_TERMINAL_NOISE_PREFIXES = (
    "Chat105 Generator Tool",
    "Select mode [profile/tool]:",
    "Built and saved BEJSON 105",
    "Saved Chunked-105a tool archive",
    "Restored and verified Chat105 tool",
    "Traceback (most recent call last):",
    "[X] execution exited",
    "[✓] EXECUTION COMPLETED",
    "Press Enter to return",
    "NameError:",
    "ValueError:",
    "AIException",
    "KeyboardInterrupt",
)


def _drain_pending_stdin_lines(First_Line_Text: str) -> str:
    """Read any additional lines already buffered in stdin from a multi-line clipboard paste."""
    collected_lines_list: List[str] = [First_Line_Text]
    try:
        if not sys.stdin.isatty():
            return First_Line_Text
        while True:
            ready_streams, _, _ = select.select([sys.stdin], [], [], 0.08)
            if not ready_streams:
                break
            extra_line_text = sys.stdin.readline()
            if not extra_line_text:
                break
            collected_lines_list.append(extra_line_text.rstrip("\r\n"))
    except Exception:
        pass
    return "\n".join(collected_lines_list)


def sanitize_generation_prompt(raw_prompt_input: str) -> str:
    """
    Clean a user prompt or multi-line clipboard paste:
    - If a full terminal log containing 'Enter generation prompt:' was pasted, extract the prompt portion.
    - Drop pure divider lines ('----', '====') and trailing terminal traceback/status lines.
    - Require at least one alphanumeric character.
    """
    raw_text_block = (raw_prompt_input or "").strip()
    if not raw_text_block:
        return ""

    prompt_marker_token = "Enter generation prompt:"
    if prompt_marker_token in raw_text_block:
        marker_last_position = raw_text_block.rfind(prompt_marker_token)
        raw_text_block = raw_text_block[marker_last_position + len(prompt_marker_token) :].strip()

    cleaned_prompt_lines: List[str] = []
    for candidate_raw_line in raw_text_block.splitlines():
        stripped_candidate_line = candidate_raw_line.strip()
        if not stripped_candidate_line:
            continue
        if _DIVIDER_ONLY_LINE_PATTERN.match(stripped_candidate_line):
            continue
        if any(stripped_candidate_line.startswith(noise_prefix) for noise_prefix in _TERMINAL_NOISE_PREFIXES):
            break
        if stripped_candidate_line.startswith('File "') or stripped_candidate_line.startswith("raise SystemExit"):
            break
        cleaned_prompt_lines.append(stripped_candidate_line)

    assembled_prompt_text = "\n".join(cleaned_prompt_lines).strip()
    if not any(character_item.isalnum() for character_item in assembled_prompt_text):
        return ""
    return assembled_prompt_text


def read_multiline_prompt_with_blank_gate(required_blank_lines: int = 3) -> str:
    """
    Read an interactive multi-line prompt from stdin, requiring `required_blank_lines`
    consecutive blank lines (Enter presses) after content to submit.
    """
    logger.info("Enter generation prompt (%d blank lines to send):", required_blank_lines)
    collected_prompt_lines: List[str] = []
    consecutive_blank_lines = 0

    while True:
        raw_input_line = sys.stdin.readline()
        if raw_input_line == "":
            if collected_prompt_lines:
                break
            raise EOFError("End of input reached before prompt was entered.")

        stripped_input_line = raw_input_line.rstrip("\r\n")
        if not stripped_input_line.strip():
            if collected_prompt_lines:
                consecutive_blank_lines += 1
                if consecutive_blank_lines >= required_blank_lines:
                    break
            continue

        consecutive_blank_lines = 0
        collected_prompt_lines.append(stripped_input_line)

    return "\n".join(collected_prompt_lines)


def normalize_generation_mode_token(raw_mode_input: Optional[str]) -> Optional[str]:
    """Normalize interactive or CLI mode tokens ('profile'/'p'/'1' or 'tool'/'t'/'2')."""
    if not raw_mode_input:
        return None
    cleaned_mode_text = raw_mode_input.strip()
    mode_marker_token = "Select mode [profile/tool]:"
    if mode_marker_token in cleaned_mode_text:
        marker_position = cleaned_mode_text.rfind(mode_marker_token)
        cleaned_mode_text = cleaned_mode_text[marker_position + len(mode_marker_token) :].strip()
    first_word_token = next(iter(cleaned_mode_text.split()), "").lower().strip()
    if first_word_token in ("profile", "p", "1"):
        return "profile"
    if first_word_token in ("tool", "t", "2"):
        return "tool"
    return None


def build_chat105_client_dispatcher() -> Tuple[AIDispatcher, ProfileModularPreParser, InteractionsSessionCoordinator]:
    """
    Initialize AIDispatcher identically to Chat105 app.py:
    - JITKeyHandler with secureenv vault discovery
    - ProfileModularPreParser (Pre-Parse Gate compiling 17-field Core AI_Profile_v3 + Contextual_Knowledge)
    - ProfileModularRenderer (Post-Process Render Gate)
    - InteractionsSessionCoordinator bound to Tools/
    """
    key_handler = JITKeyHandler()
    discovered_secureenv = discover_secureenv_path()
    if discovered_secureenv is not None:
        key_handler.vault.load_vault(secureenv_path=discovered_secureenv)

    dispatcher = AIDispatcher(key_handler=key_handler, auto_register_defaults=True)

    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    interactions_coordinator = InteractionsSessionCoordinator(TOOLS_DIR)

    profile_pre_parser = ProfileModularPreParser()
    dispatcher.parser_registry.register_parser(profile_pre_parser)
    if not dispatcher.parser_registry.is_pre_parser_enabled():
        dispatcher.parser_registry.set_pre_parser_enabled(True)
    if not dispatcher.parser_registry.is_post_parser_enabled():
        dispatcher.parser_registry.set_post_parser_enabled(True)

    profile_renderer = ProfileModularRenderer(pre_parser=profile_pre_parser)
    dispatcher.renderer_registry.register_renderer(profile_renderer)
    if not dispatcher.renderer_registry.is_enabled():
        dispatcher.renderer_registry.set_enabled(True)
    active_renderer_key = dispatcher.renderer_registry.config_manager.get_active_renderer_name().lower().strip()
    if active_renderer_key != "profile_modular_renderer":
        dispatcher.renderer_registry.select_renderer("profile_modular_renderer")

    return dispatcher, profile_pre_parser, interactions_coordinator


def select_embedded_generator_profile(generation_mode: str) -> Dict[str, Any]:
    """Return the validated 17-field Core embedded AI_Profile_v3 row dict for 'profile' or 'tool' mode."""
    normalized_mode = normalize_generation_mode_token(generation_mode) or generation_mode.strip().lower()
    if normalized_mode == "profile":
        if not ai_profiles_validate(EMBEDDED_PROFILE_GENERATOR_PROFILE):
            raise ValueError("Embedded Profile_Generator profile failed BEJSON 105 validation.")
        return get_embedded_profile_generator_row()
    if normalized_mode == "tool":
        if not ai_profiles_validate(EMBEDDED_TOOL_GENERATOR_PROFILE):
            raise ValueError("Embedded Tool_Generator profile failed BEJSON 105 validation.")
        return get_embedded_tool_generator_row()
    raise ValueError(f"Unsupported mode '{generation_mode}'. Expected 'profile' or 'tool'.")


def compose_generator_prompt(generation_mode: str, user_prompt_text: str, target_name: Optional[str] = None) -> str:
    """Enrich user prompt with explicit target name and structural delivery reminder."""
    normalized_mode = normalize_generation_mode_token(generation_mode) or generation_mode.strip().lower()
    name_directive = f"\nTarget Name / Identifier: {target_name.strip()}" if target_name and target_name.strip() else ""
    if normalized_mode == "profile":
        return (
            f"Generate a complete 17-field Core BEJSON 105 AI_Profile_v3 profile specification for Chat105.\n"
            f"User Request: {user_prompt_text.strip()}{name_directive}\n"
            f"Return ONLY valid JSON conforming to the 17 CORE_PROFILE_FIELDS contract."
        )
    return (
        f"Generate a complete Chat105 client tool packaged as a Chunked-105a (Records_Type ['105_Chunk']) chunk archive "
        f"containing '<tool_slug>/tool_def.json' and '<tool_slug>/system_instruction.md'.\n"
        f"User Request: {user_prompt_text.strip()}{name_directive}\n"
        f"Return ONLY the valid Chunked-105a JSON document."
    )


def execute_generator_workflow(
    generation_mode: str,
    user_prompt_text: str,
    model_identifier: str = "gemini-3.6-flash",
    provider_name: str = "geminiinteractions",
    target_name_override: Optional[str] = None,
    profiles_directory: Path = PROFILES_DIR,
    tools_directory: Path = TOOLS_DIR,
    save_chunk_path: Optional[Path] = None,
    chunker_dir: Optional[Path] = None,
    response_file_path: Optional[Path] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Execute the end-to-end generation workflow:
    1. Load the embedded 17-field Core AI_Profile_v3 generator profile (Profile_Generator or Tool_Generator).
    2. Compile the request payload through ProfileModularPreParser (including Contextual_Knowledge & Persona Depth).
    3. Dispatch via AIDispatcher (with geminiinteractions -> geminirest fallback matching Chat105 app.py),
       or read from response_file_path when supplied.
    4. Parse the response and build the validated artifact directly into Chat105's profiles/ or Tools/ folder.
    """
    normalized_mode = normalize_generation_mode_token(generation_mode) or generation_mode.strip().lower()
    cleaned_user_prompt = sanitize_generation_prompt(user_prompt_text)
    if not cleaned_user_prompt and response_file_path is None:
        raise ValueError("Generation prompt is empty or contained only divider/log lines.")

    embedded_profile_row = select_embedded_generator_profile(normalized_mode)
    canonical_model = Resolve_Model_Identifier(model_identifier)
    compiled_user_prompt = compose_generator_prompt(
        normalized_mode,
        cleaned_user_prompt or "offline response parse",
        target_name=target_name_override,
    )
    knowledge_context_text = str(embedded_profile_row.get("Contextual_Knowledge") or "")

    dispatcher, profile_pre_parser, interactions_coordinator = build_chat105_client_dispatcher()

    request_payload: Dict[str, Any] = {
        "model": canonical_model,
        "prompt": compiled_user_prompt,
        "active_profile": embedded_profile_row,
        "knowledge_context": knowledge_context_text,
    }

    if dry_run:
        preview_payload = profile_pre_parser.parse_pre(dict(request_payload))
        return {
            "dry_run": True,
            "mode": normalized_mode,
            "profile_name": embedded_profile_row.get("Name"),
            "profile_archetype": embedded_profile_row.get("Archetype"),
            "profile_model": embedded_profile_row.get("Model_Id"),
            "model": canonical_model,
            "provider": provider_name,
            "target_folder": str(profiles_directory if normalized_mode == "profile" else tools_directory),
            "compiled_system_instruction_chars": len(str(preview_payload.get("system_instruction") or "")),
            "prompt": compiled_user_prompt,
        }

    if response_file_path is not None:
        logger.info("[*] Reading response from %s", response_file_path)
        raw_response_text = Path(response_file_path).read_text(encoding="utf-8")
        response_envelope: Dict[str, Any] = {"text": raw_response_text, "source": str(response_file_path)}
    else:
        target_provider = provider_name.strip().lower()
        prompt_preview_text = (
            cleaned_user_prompt[:44] + "..." if len(cleaned_user_prompt) > 47 else cleaned_user_prompt
        )
        logger.info("[*] Mode: %s | Model: %s", normalized_mode, canonical_model)
        logger.info("[*] Prompt: %s", prompt_preview_text)
        logger.info("[*] Calling %s API (please wait)...", target_provider)
        dispatch_start_timestamp = time.time()
        if target_provider == "geminiinteractions":
            request_payload = interactions_coordinator.prepare_request_payload(
                request_payload,
                session_id=f"generator_{normalized_mode}",
                force_new_turn=True,
            )
        try:
            response_envelope = dispatcher.dispatch(request_payload, provider=target_provider, tool_loop_enabled=False)
        except Exception as primary_dispatch_error:
            if target_provider == "geminiinteractions":
                logger.warning(
                    "Interactions dispatch error (%s); falling back to geminirest.",
                    primary_dispatch_error,
                )
                fallback_payload = dict(request_payload)
                fallback_payload.pop("previous_interaction_id", None)
                fallback_payload.pop("inputs", None)
                fallback_payload.pop("tools", None)
                response_envelope = dispatcher.dispatch(
                    fallback_payload,
                    provider="geminirest",
                    tool_loop_enabled=False,
                )
            else:
                raise
        raw_response_text = str(response_envelope.get("text", "") or "")
        dispatch_elapsed_seconds = time.time() - dispatch_start_timestamp
        logger.info(
            "[✓] Response received (%d chars in %.1fs)",
            len(raw_response_text),
            dispatch_elapsed_seconds,
        )

    if normalized_mode == "profile":
        saved_profile_path, built_profile_doc = parse_and_build_profile_from_response(
            raw_response_text=raw_response_text,
            profiles_directory_path=profiles_directory,
            filename_override=target_name_override,
        )
        built_profile_row = ai_profiles_row(built_profile_doc)
        return {
            "status": "success",
            "mode": "profile",
            "saved_path": str(saved_profile_path),
            "profile_name": built_profile_row.get("Name", ""),
            "fields_count": len(built_profile_doc.get("Fields", [])),
        }

    tool_folder_path, chunked_104a_doc, discovered_tool_meta = parse_and_build_tool_from_response(
        raw_response_text=raw_response_text,
        tools_directory_path=tools_directory,
        tool_name_override=target_name_override,
        save_chunk_path=save_chunk_path,
        chunker_dir=chunker_dir,
    )
    return {
        "status": "success",
        "mode": "tool",
        "tool_name": discovered_tool_meta.get("name"),
        "tool_folder": str(tool_folder_path),
        "chunk_schema": chunked_104a_doc.get("Schema_Name"),
        "chunk_files_count": len(chunked_104a_doc.get("Values", [])),
        "has_system_instruction": discovered_tool_meta.get("has_system_instruction", False),
    }


def parse_cli_arguments(argv_list: Optional[list[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments for generator_tool.py."""
    argument_parser = argparse.ArgumentParser(
        description="Chat105 Profile & Chunked-105a Tool Generator powered by embedded AI_Core libs."
    )
    argument_parser.add_argument(
        "--mode",
        choices=["profile", "tool"],
        help="Generation mode: 'profile' (builds profiles/<name>.105.bejson) or 'tool' (unchunks Chunked-105a into Tools/<name>/).",
    )
    argument_parser.add_argument(
        "--prompt",
        type=str,
        help="Prompt describing the profile or tool to generate.",
    )
    argument_parser.add_argument(
        "--name",
        type=str,
        default=None,
        help="Optional explicit profile filename/stem or tool slug override.",
    )
    argument_parser.add_argument(
        "--model",
        type=str,
        default="gemini-3.6-flash",
        help="Target model identifier (default: gemini-3.6-flash).",
    )
    argument_parser.add_argument(
        "--provider",
        type=str,
        default="geminiinteractions",
        choices=["geminiinteractions", "geminirest"],
        help="AI_Core provider (default: geminiinteractions with geminirest fallback).",
    )
    argument_parser.add_argument(
        "--profiles-dir",
        type=Path,
        default=PROFILES_DIR,
        help="Target profiles directory (default: ./profiles).",
    )
    argument_parser.add_argument(
        "--tools-dir",
        type=Path,
        default=TOOLS_DIR,
        help="Target Tools directory (default: ./Tools).",
    )
    argument_parser.add_argument(
        "--save-chunk",
        type=Path,
        default=None,
        help="Optional path to also save the intermediate Chunked-105a .105a.bejson archive when generating a tool.",
    )
    argument_parser.add_argument(
        "--chunker-dir",
        type=Path,
        default=None,
        help="CLI_Chunker_105 directory (default: $CLI_CHUNKER_105_DIR or sibling ../CLI_Chunker_105).",
    )
    argument_parser.add_argument(
        "--from-response-file",
        type=Path,
        default=None,
        help="Optional path to an existing AI response text/JSON file to parse and build offline without an API call.",
    )
    argument_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compile request through ProfileModularPreParser and output summary without calling the API.",
    )
    return argument_parser.parse_args(argv_list)


def main(argv_list: Optional[list[str]] = None) -> int:
    """Main CLI entrypoint adhering to 49-column terminal discipline."""
    cli_parsed_args = parse_cli_arguments(argv_list)

    logger.info(DIVIDER_49)
    logger.info("Chat105 Generator Tool (AI_Core Embedded)")
    logger.info(DIVIDER_49)

    try:
        selected_mode = normalize_generation_mode_token(cli_parsed_args.mode)
        while not selected_mode:
            raw_mode_line = input("Select mode [profile/tool]: ")
            drained_mode_block = _drain_pending_stdin_lines(raw_mode_line)
            selected_mode = normalize_generation_mode_token(drained_mode_block)
            if not selected_mode:
                logger.warning("[!] Enter 'profile' (or 1) or 'tool' (or 2).")

        generation_prompt = sanitize_generation_prompt(cli_parsed_args.prompt or "")
        while not generation_prompt and cli_parsed_args.from_response_file is None:
            raw_prompt_block = read_multiline_prompt_with_blank_gate(required_blank_lines=3)
            generation_prompt = sanitize_generation_prompt(raw_prompt_block)
            if not generation_prompt:
                logger.warning("[!] Prompt empty or divider-only; try again.")

        workflow_summary = execute_generator_workflow(
            generation_mode=selected_mode,
            user_prompt_text=generation_prompt or "offline response parse",
            model_identifier=cli_parsed_args.model,
            provider_name=cli_parsed_args.provider,
            target_name_override=cli_parsed_args.name,
            profiles_directory=cli_parsed_args.profiles_dir,
            tools_directory=cli_parsed_args.tools_dir,
            save_chunk_path=cli_parsed_args.save_chunk,
            chunker_dir=cli_parsed_args.chunker_dir,
            response_file_path=cli_parsed_args.from_response_file,
            dry_run=cli_parsed_args.dry_run,
        )
    except KeyboardInterrupt:
        logger.warning("\n[!] Cancelled by user (Ctrl+C).")
        return 130
    except EOFError:
        logger.error("\n[X] End of input reached without a valid prompt.")
        return 1
    except Exception as workflow_exception:
        logger.error("[X] Generator failed: %s", workflow_exception)
        return 1

    logger.info(DIVIDER_49)
    logger.info(json.dumps(workflow_summary, indent=2))
    logger.info(DIVIDER_49)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
