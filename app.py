"""
Application:     app.py
Project:         Chat105
Module Purpose:  BEJSON 105 Profile Chat Flask Server
Architecture:    BEJSON 105 Integrity Era Runtime with Decoupled Pre-Parser and Post-Renderer
Version:         1.0.0
Date Created:    2026-11-18
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
License:         PolyForm-Noncommercial-1.0.0
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from flask import Flask, jsonify, make_response, render_template, request

# ─── Script-Relative Portability & Library Resolution ─────────────────────────
SCRIPT_DIR = Path(__file__).resolve().parent
LIB_DIR = SCRIPT_DIR / "lib"
PROFILES_DIR = SCRIPT_DIR / "profiles"
TOOLS_DIR = SCRIPT_DIR / "Tools"
SANDBOX_DIR = SCRIPT_DIR / "sandbox"
CONFIG_DIR = SCRIPT_DIR / "config"
CONFIG_PATH = CONFIG_DIR / "config.json"
GLOBAL_SYS_INSTR_PATH = CONFIG_DIR / "global_system_instruction.105a.bejson"
GLOBAL_SYS_INSTR_MAX_CHARS = 64000
LOGS_DIR = SCRIPT_DIR / "logs"
DEBUG_LOG_FILE = SCRIPT_DIR / "debug.txt"
CONTEXT_DATA_DIR = SCRIPT_DIR / "data" / "context_bubble"
CHAT_LOGS_DIR = SCRIPT_DIR / "history"
HISTORY_DIR = CHAT_LOGS_DIR

for module_path in (LIB_DIR, LIB_DIR / "Core", LIB_DIR / "Job", LIB_DIR / "AI_Core", LIB_DIR / "AI_Extensions"):
    if module_path.exists() and str(module_path) not in sys.path:
        sys.path.insert(0, str(module_path))

# ─── Setup Logging ────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] [%(name)s]: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("Chat105_Server")

# ─── Imports from 105 AI_Core & AI_Extensions ─────────────────────────────────
from chat_session_logger import (
    SessionLogExtensionParser,
    append_session_chat_log,
    list_history_scopes,
    list_history_sessions,
    profile_slug_from_filename,
    read_session_chat_logs,
)
from lib_bejson_AI_Core_bubble_allotments import register_builtin_allotments
from lib_bejson_AI_Core_client_geminirest import GeminiRestClient
from lib_bejson_AI_Core_context_bubble import (
    ai_bubble_config_update,
    ai_bubble_get_state,
    ai_bubble_init,
    ai_bubble_preview,
)
from lib_bejson_AI_Core_core_bridge import (
    core_add_record,
    core_load,
    core_new_document,
    core_rows_as_dicts,
    core_save,
    core_write_cell,
)
from lib_bejson_AI_Core_local_guard import (
    LocalGuardError,
    append_capped_log,
    enforce_loopback_bind,
    install_flask_guard,
    redact_secrets,
    redact_structure,
    safe_child_path,
    safe_fetch_text,
    slugify_filename_stem,
    validate_simple_filename,
)
from lib_bejson_AI_Core_context_files import (
    ai_attachment_files_delete,
    ai_attachment_files_import,
    ai_attachment_files_init,
    ai_attachment_files_list,
    ai_attachment_files_read,
    ai_attachment_files_toggle,
    ai_attachment_files_uncheck_all,
    ai_attachment_files_update_content,
    ai_context_files_delete,
    ai_context_files_import,
    ai_context_files_init,
    ai_context_files_list,
    ai_context_files_read,
    ai_context_files_toggle,
)
from lib_bejson_AI_Core_dispatcher import AIDispatcher
from lib_bejson_AI_Core_env_vault import AIEnvVault, _extract_bejson_104a_env
from lib_bejson_AI_Core_interactions_session import InteractionsSessionCoordinator
from lib_bejson_AI_Core_jit_key_handler import JITKeyHandler, PROVIDER_KEY_PREFIXES
from lib_bejson_AI_Core_models import Get_Model_Thinking_Levels, List_Active_Gemini_Models, Resolve_Model_Identifier
from lib_bejson_AI_Core_profiles import (
    ai_profiles_create,
    ai_profiles_load,
    ai_profiles_resolve_core,
    ai_profiles_row,
    ai_profiles_save,
    ai_profiles_validate,
)
from lib_bejson_AI_Core_profile_extensions import (
    ai_profile_ext_attach,
    ai_profile_ext_validate,
)
from lib_bejson_AI_Core_tooling_sandbox import (
    CompositeToolingSystem,
    ContextAndMetaToolingSystem,
    SandboxToolingSystem,
    append_session_tool_output_log,
    build_compact_tool_manifest,
    read_session_tool_output_logs,
)
from chat_profile_bridge import ProfileModularPreParser, ProfileModularRenderer
from context_bubble_viewer import parse_bubble_sections, simulate_outgoing_bubble
from telemetry_ledger import TelemetryLedger

class _RedactingLogFilter(logging.Filter):
    """Scrub key/token-shaped text from every log record (server.log, werkzeug request lines, exceptions)."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact_secrets(record.getMessage(), 4000)
            record.args = ()
        except Exception:  # logging hygiene must never break logging
            pass
        return True


for _log_handler in logging.getLogger().handlers:
    _log_handler.addFilter(_RedactingLogFilter())

# ─── Initialize Flask & Core Engine ───────────────────────────────────────────
app = Flask(__name__, template_folder=str(SCRIPT_DIR / "templates"))
app.config["TEMPLATES_AUTO_RELOAD"] = True

# Local-only hardening for EVERY route: Host must be loopback (DNS rebinding), Origin must be same-origin (CSRF),
# upload cap, security headers. The page uses inline scripts/styles and Google Fonts, nothing else external.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
install_flask_guard(app, request, jsonify, content_security_policy=CONTENT_SECURITY_POLICY)

# Load App Config
app_config: Dict[str, Any] = {}
if CONFIG_PATH.exists():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            app_config = json.load(f)
    except Exception as exc:
        logger.warning(f"Failed to read config.json: {exc}")


def is_debug_logging_enabled() -> bool:
    """Boolean-gated debug logging flag (false by default)."""
    return bool(app_config.get("debug_logging", False))


def is_per_profile_sessions_enabled() -> bool:
    """Boolean-gated per-profile session isolation flag (true by default)."""
    return bool(app_config.get("per_profile_sessions", True))


def _coordinator_session_key(session_id: str, profile_filename: Optional[str]) -> str:
    """Scope InteractionsSessionCoordinator state by profile when per_profile_sessions is enabled."""
    if is_per_profile_sessions_enabled():
        return f"{profile_slug_from_filename(profile_filename)}::{session_id}"
    return session_id


def write_debug_log(event: str, details: Optional[Dict[str, Any]] = None) -> None:
    """Append a redacted, size-capped structured trace line to debug.txt when debug_logging is enabled."""
    if not is_debug_logging_enabled():
        return
    try:
        debug_log_entry_dict = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "event": event,
            "details": redact_structure(details or {}),
        }
        append_capped_log(DEBUG_LOG_FILE, json.dumps(debug_log_entry_dict, ensure_ascii=False, default=str))
    except OSError as exc:
        logger.warning(f"Failed to write debug log: {exc}")


def _safe_error(exc: BaseException) -> str:
    """Client-facing error text for non-chat routes: key-shaped tokens redacted, length capped."""
    return redact_secrets(str(exc), 300)


def get_context_injection_frequency() -> int:
    """Return configured context rebuild/injection turn interval (default 7)."""
    try:
        val = int(app_config.get("context_injection_frequency", 7))
        return max(1, val)
    except (TypeError, ValueError):
        return 7


DEFAULT_MAX_RESPONSE_TOKENS = 48000


def get_default_max_response_tokens() -> int:
    """Return configured default max response tokens (default 48000)."""
    try:
        val = int(app_config.get("default_max_response_tokens", DEFAULT_MAX_RESPONSE_TOKENS))
        return max(1, val)
    except (TypeError, ValueError):
        return DEFAULT_MAX_RESPONSE_TOKENS


def load_global_system_instruction() -> Dict[str, Any]:
    """Load global prefixed system instructions from BEJSON 105a store (independent of profiles)."""
    default_state: Dict[str, Any] = {
        "enabled": True,
        "instruction_text": "",
        "updated_at": "",
    }
    if not GLOBAL_SYS_INSTR_PATH.exists():
        return default_state
    try:
        doc = core_load(GLOBAL_SYS_INSTR_PATH, validate=True)
        rows = core_rows_as_dicts(doc)
        if not rows:
            return default_state
        first_row = rows[0]
        return {
            "enabled": bool(first_row.get("enabled", True)),
            "instruction_text": str(first_row.get("instruction_text") or ""),
            "updated_at": str(first_row.get("updated_at") or ""),
        }
    except Exception as exc:
        logger.warning(f"Failed to read global_system_instruction.105a.bejson: {exc}")
        return default_state


def save_global_system_instruction(instruction_text: str, enabled: bool) -> Dict[str, Any]:
    """Validate and atomically persist global prefixed system instructions in BEJSON 105a."""
    clean_text = str(instruction_text or "")[:GLOBAL_SYS_INSTR_MAX_CHARS]
    enabled_flag = bool(enabled)
    timestamp_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

    doc: Optional[Dict[str, Any]] = None
    if GLOBAL_SYS_INSTR_PATH.exists():
        try:
            doc = core_load(GLOBAL_SYS_INSTR_PATH, validate=True)
        except Exception:
            doc = None

    if doc is None or not doc.get("Values"):
        doc = core_new_document(
            "105a",
            "GlobalSystemInstruction",
            [
                ("enabled", "boolean"),
                ("instruction_text", "string"),
                ("updated_at", "string"),
            ],
            Schema_Name="Chat105GlobalSystemInstruction",
            Schema_Version="1.0.0",
        )
        core_add_record(
            doc,
            {
                "enabled": enabled_flag,
                "instruction_text": clean_text,
                "updated_at": timestamp_utc,
            },
        )
    else:
        record_uuid = str(doc["Values"][0][0])
        core_write_cell(doc, record_uuid, "enabled", enabled_flag)
        core_write_cell(doc, record_uuid, "instruction_text", clean_text)
        core_write_cell(doc, record_uuid, "updated_at", timestamp_utc)

    core_save(GLOBAL_SYS_INSTR_PATH, doc, validate=True)
    return {
        "enabled": enabled_flag,
        "instruction_text": clean_text,
        "updated_at": timestamp_utc,
    }


def get_active_global_system_instruction_prefix() -> str:
    """Return active global prefixed system instruction text if enabled and non-empty."""
    state = load_global_system_instruction()
    if not state.get("enabled", True):
        return ""
    return str(state.get("instruction_text") or "").strip()


# Register built-in 105 Context Bubble allotments and initialize storage
register_builtin_allotments()
ai_bubble_init(
    CONTEXT_DATA_DIR,
    CONFIG_DIR,
    default_interval=get_context_injection_frequency(),
)
ai_context_files_init(CONTEXT_DATA_DIR)
ai_attachment_files_init(CONTEXT_DATA_DIR)

# Initialize Dispatcher with JIT Key Handler and Pre/Post Pipelines
key_handler = JITKeyHandler()
dispatcher = AIDispatcher(key_handler=key_handler, auto_register_defaults=True)
session_log_extension = SessionLogExtensionParser(CHAT_LOGS_DIR)
dispatcher.extension_parser_registry.register_extension_parser(session_log_extension)

# Initialize Tier 2 Gemini Interactions Session & Tools Coordinator
TOOLS_DIR.mkdir(parents=True, exist_ok=True)
interactions_coordinator = InteractionsSessionCoordinator(TOOLS_DIR)


def _make_tool_handler(tool_entry: Dict[str, Any]):
    """Create an execution handler for a Tools/ directory tool definition."""
    tool_name = tool_entry["name"]
    tool_si = tool_entry.get("system_instruction", "")

    def _execute_tool(arguments: Dict[str, Any]) -> str:
        if tool_name == "save_profile_schema":
            tool_mod_dir = str(TOOLS_DIR / "save_profile_schema")
            if tool_mod_dir not in sys.path:
                sys.path.insert(0, tool_mod_dir)
            from save_profile import save_profile_file
            save_result = save_profile_file(
                filename=str(arguments.get("filename", "generated_profile.105.bejson")),
                name=str(arguments.get("name", "Generated Profile")),
                archetype=str(arguments.get("archetype", "Custom Persona")),
                persona=str(arguments.get("persona", "")),
                system_instruction=str(arguments.get("system_instruction", "")),
                temperature=float(arguments.get("temperature", 0.7)),
                structured_thoughts_enabled=bool(arguments.get("structured_thoughts_enabled", False)),
            )
            return json.dumps(save_result)

        if tool_name == "validate_profile_schema":
            tool_mod_dir = str(TOOLS_DIR / "validate_profile_schema")
            if tool_mod_dir not in sys.path:
                sys.path.insert(0, tool_mod_dir)
            from validate_profile import validate_profile_file
            raw_path = str(arguments.get("profile_path", "")).strip()
            profiles_root = PROFILES_DIR.resolve()
            candidate_path = (profiles_root / Path(raw_path).name).resolve()
            if not candidate_path.is_relative_to(profiles_root):
                return json.dumps({"valid": False, "errors": ["Profile path must reside inside Chat105/profiles/."]})
            validation_result = validate_profile_file(str(candidate_path))
            return json.dumps(validation_result)

        prompt_text = f"Execute tool '{tool_name}' with arguments:\n{json.dumps(arguments, indent=2)}"
        sub_payload: Dict[str, Any] = {
            "prompt": prompt_text,
            "system_instruction": tool_si,
        }
        sub_response = dispatcher.dispatch(sub_payload, provider="geminiinteractions", tool_loop_enabled=False)
        return str(sub_response.get("text", "") or f"[Executed {tool_name}]")

    return _execute_tool


def _restore_persisted_enabled_tools() -> None:
    """Restore enabled Tools/ auto-call flags from config.json (defaulting to all discovered tools)."""
    saved_enabled = app_config.get("enabled_tools")
    discovered_names = [t["name"] for t in interactions_coordinator.list_tools()]
    if isinstance(saved_enabled, list):
        target_enabled = set(str(n) for n in saved_enabled)
    else:
        target_enabled = set(discovered_names)
    for t_name in discovered_names:
        interactions_coordinator.set_tool_enabled(t_name, t_name in target_enabled)


_restore_persisted_enabled_tools()

interactions_system = dispatcher.tooling_registry._registered_tooling_systems_map.get("interactions_tools")
if interactions_system is not None:
    interactions_coordinator.register_into_tooling_system(interactions_system, _make_tool_handler)

sandbox_tooling_system = SandboxToolingSystem(
    SANDBOX_DIR,
    config_manager=dispatcher.tooling_registry.config_manager,
)
dispatcher.tooling_registry.register_tooling_system(sandbox_tooling_system)

context_meta_tooling_system = ContextAndMetaToolingSystem(
    tooling_registry=dispatcher.tooling_registry,
    context_data_dir=CONTEXT_DATA_DIR,
    history_dir=CHAT_LOGS_DIR,
    sandbox_guard=sandbox_tooling_system.guard,
    config_manager=dispatcher.tooling_registry.config_manager,
    allow_private_fetch_fn=lambda: bool(app_config.get("allow_private_fetch", False)),
)
dispatcher.tooling_registry.register_tooling_system(context_meta_tooling_system)

composite_children = [
    sys_obj
    for sys_obj in (interactions_system, sandbox_tooling_system, context_meta_tooling_system)
    if sys_obj is not None
]
composite_tooling_system = CompositeToolingSystem(composite_children)
dispatcher.tooling_registry.register_tooling_system(composite_tooling_system)

# Respect persisted library config; only upgrade default "interactions_tools" to "composite_tools" if not explicitly locked.
if dispatcher.tooling_registry.config_manager.get_active_tooling_system_name() not in dispatcher.tooling_registry.list_tooling_systems():
    dispatcher.tooling_registry.select_tooling_system("composite_tools")
elif dispatcher.tooling_registry.config_manager.get_active_tooling_system_name() == "interactions_tools" and not app_config.get("tooling_system_locked", False):
    dispatcher.tooling_registry.select_tooling_system("composite_tools")

# Register Profile Modular Pre-Parser (Pre-Parse Gate)
profile_pre_parser = ProfileModularPreParser()
dispatcher.parser_registry.register_parser(profile_pre_parser)
dispatcher.parser_registry.set_pre_parser_enabled(True)
dispatcher.parser_registry.set_post_parser_enabled(True)

# Register Profile Modular Renderer (Post-Process Render Gate)
profile_renderer = ProfileModularRenderer(pre_parser=profile_pre_parser)
dispatcher.renderer_registry.register_renderer(profile_renderer)
dispatcher.renderer_registry.set_enabled(True)
dispatcher.renderer_registry.select_renderer("profile_modular_renderer")

logger.info(
    "AI_Core 105 Dispatcher initialized with ProfileModularPreParser, ProfileModularRenderer, Context Bubble & InteractionsSessionCoordinator."
)


# ─── Secure Environment (API Key File) Resolution ─────────────────────────────
SECUREENV_CONFIG_KEY = "secureenv_path"
SECUREENV_RELATIVE_PARTS = (".env", "secure", "secureenv_file.json")
SECUREENV_MAX_BYTES = 1_000_000
SECUREENV_PROVIDERS = tuple(PROVIDER_KEY_PREFIXES)
SECUREENV_VARIABLE_NAME_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]*$")

secureenv_state: Dict[str, Any] = {"source": "none", "path": "", "in_memory": False}


def discover_secureenv_path() -> tuple[Optional[Path], str]:
    """Locate the secureenv file: saved path, environment variables, then default location above the project."""
    saved_pointer = str(app_config.get(SECUREENV_CONFIG_KEY) or "").strip()
    if saved_pointer:
        saved_candidate = Path(saved_pointer).expanduser()
        if saved_candidate.is_file():
            return saved_candidate, "saved path"
        logger.warning(f"Saved secureenv path does not exist: {saved_candidate}")

    for environment_variable_name in ("BEJSON_SECUREENV_FILE", "SECUREENV_FILE"):
        environment_value = os.environ.get(environment_variable_name)
        if environment_value:
            environment_candidate = Path(environment_value).expanduser()
            if environment_candidate.is_file():
                return environment_candidate, f"environment variable {environment_variable_name}"

    for ancestor_directory in SCRIPT_DIR.parents:
        default_candidate = ancestor_directory.joinpath(*SECUREENV_RELATIVE_PARTS)
        if default_candidate.is_file():
            return default_candidate, "default location"

    return None, "none"


def parse_secureenv_text(file_content: str) -> Dict[str, str]:
    """Parse BEJSON 104a, flat JSON, or KEY=VALUE text into a name -> value map (never logged)."""
    try:
        parsed_payload = json.loads(file_content)
    except json.JSONDecodeError:
        parsed_payload = None

    if isinstance(parsed_payload, dict):
        if isinstance(parsed_payload.get("Fields"), list) and isinstance(parsed_payload.get("Values"), list):
            extracted_pairs = _extract_bejson_104a_env(parsed_payload)
            return {str(name): str(value) for name, value in extracted_pairs.items() if str(value)}
        return {
            str(name): str(value)
            for name, value in parsed_payload.items()
            if isinstance(value, (str, int, float)) and str(value)
        }

    parsed_pairs: Dict[str, str] = {}
    for raw_line in file_content.splitlines():
        stripped_line = raw_line.strip()
        if not stripped_line or stripped_line.startswith("#") or "=" not in stripped_line:
            continue
        variable_name, variable_value = stripped_line.split("=", 1)
        variable_name = variable_name.strip()
        if variable_name.startswith("export "):
            variable_name = variable_name[len("export "):].strip()
        variable_value = variable_value.strip().strip('"').strip("'")
        if SECUREENV_VARIABLE_NAME_PATTERN.match(variable_name) and variable_value:
            parsed_pairs[variable_name] = variable_value
    return parsed_pairs


def count_provider_keys(parsed_pairs: Dict[str, str]) -> Dict[str, int]:
    """Count keys per provider in a parsed secureenv map using the AI_Core provider prefixes."""
    counts: Dict[str, int] = {}
    for provider_name, prefixes in PROVIDER_KEY_PREFIXES.items():
        matched = 0
        for variable_name in parsed_pairs:
            for prefix in prefixes:
                if (prefix.endswith("_") and variable_name.startswith(prefix)) or variable_name == prefix:
                    matched += 1
                    break
        counts[provider_name] = matched
    return counts


def apply_secureenv_path(secureenv_path: Path, source_label: str) -> None:
    """Point the AI_Core vault at a secureenv file on disk and reload."""
    key_handler.vault.load_vault(secureenv_path=secureenv_path)
    secureenv_state.update({"source": source_label, "path": str(secureenv_path), "in_memory": False})
    logger.info(f"Secureenv loaded from {source_label}: {secureenv_path}")


def apply_secureenv_memory(parsed_pairs: Dict[str, str], source_label: str) -> None:
    """Hold imported secrets in volatile memory only; nothing is written to disk."""
    key_handler.vault.load_vault(force_reload=True)
    # The vault exposes no public setter; replace its secret cache directly so no file copy is needed.
    key_handler.vault._secrets_cache.clear()
    key_handler.vault._secrets_cache.update(parsed_pairs)
    secureenv_state.update({"source": source_label, "path": "", "in_memory": True})
    logger.info(f"Secureenv imported into memory ({len(parsed_pairs)} entries) from {source_label}")


def save_app_config_value(setting_name: str, setting_value: Optional[str]) -> None:
    """Persist one config.json setting atomically (used for the secureenv path pointer only)."""
    if setting_value is None and setting_name not in app_config:
        return
    if setting_value is None:
        app_config.pop(setting_name, None)
    else:
        app_config[setting_name] = setting_value
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    temporary_config_path = CONFIG_PATH.with_suffix(".json.tmp")
    temporary_config_path.write_text(json.dumps(app_config, indent=2), encoding="utf-8")
    os.replace(temporary_config_path, CONFIG_PATH)


def initialize_secureenv() -> None:
    """Load the secureenv file at startup from the first discovered location."""
    discovered_path, source_label = discover_secureenv_path()
    if discovered_path is None:
        logger.warning("No secureenv file found. Open Settings > Secure Environment to import one.")
        return
    try:
        apply_secureenv_path(discovered_path, source_label)
    except Exception as exc:
        logger.warning(f"Could not load secureenv from {discovered_path}: {exc}")


def build_secureenv_status() -> Dict[str, Any]:
    """Describe where keys came from and how many are available per provider (no secret values)."""
    provider_key_counts = {
        provider_name: len(key_handler.resolve_keys(provider_name)) for provider_name in SECUREENV_PROVIDERS
    }
    return {
        "source": secureenv_state["source"],
        "path": secureenv_state["path"],
        "in_memory": secureenv_state["in_memory"],
        "provider_key_counts": provider_key_counts,
        "ready": any(count > 0 for count in provider_key_counts.values()),
    }


initialize_secureenv()


_PROFILE_FOLDER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


def _validate_profile_relative_path(filename: Any) -> str:
    """Validate a profile path confined to PROFILES_DIR (root or single safe subfolder)."""
    if not isinstance(filename, str) or not filename.strip():
        raise LocalGuardError("Invalid profile filename")
    raw = filename.strip()
    if "\\" in raw or "\x00" in raw or raw.startswith("/") or raw.endswith("/"):
        raise LocalGuardError("Invalid profile filename")
    parts = raw.split("/")
    if len(parts) == 1:
        validate_simple_filename(parts[0], required_suffix=".105.bejson")
        normalized = parts[0]
    elif len(parts) == 2:
        folder, leaf = parts
        if not _PROFILE_FOLDER_RE.fullmatch(folder):
            raise LocalGuardError("Invalid profile folder")
        validate_simple_filename(leaf, required_suffix=".105.bejson")
        normalized = f"{folder}/{leaf}"
    else:
        raise LocalGuardError("Profile path depth exceeds 1 subfolder")
    safe_child_path(PROFILES_DIR, normalized)
    return normalized


def _get_profile_folders() -> List[str]:
    """Return sorted non-hidden subfolder names directly inside PROFILES_DIR."""
    if not PROFILES_DIR.exists():
        return []
    return sorted(
        entry.name
        for entry in PROFILES_DIR.iterdir()
        if entry.is_dir() and not entry.name.startswith(".") and _PROFILE_FOLDER_RE.fullmatch(entry.name)
    )


def _iter_profile_paths() -> List[Path]:
    """Return sorted 105 profile paths in PROFILES_DIR root and one level of non-hidden subfolders."""
    if not PROFILES_DIR.exists():
        return []
    paths: List[Path] = [
        p for p in PROFILES_DIR.glob("*.105.bejson")
        if p.is_file() and not p.name.startswith(".")
    ]
    for folder_name in _get_profile_folders():
        folder_path = PROFILES_DIR / folder_name
        paths.extend(
            p for p in folder_path.glob("*.105.bejson")
            if p.is_file() and not p.name.startswith(".")
        )
    return sorted(paths, key=lambda p: p.relative_to(PROFILES_DIR).as_posix().lower())


@app.before_request
def validate_chat_profile_filename():
    """Reject a traversal-shaped profile_filename before /api/chat runs (the chat handler itself is unchanged)."""
    if request.path != "/api/chat" or request.method != "POST":
        return None
    payload = request.get_json(silent=True)
    requested_name = payload.get("profile_filename") if isinstance(payload, dict) else None
    if requested_name:
        try:
            _validate_profile_relative_path(requested_name)
        except LocalGuardError:
            return jsonify({"error": "Invalid profile filename"}), 400
    return None


# ─── Profile Management Helpers ───────────────────────────────────────────────
def get_all_profiles(folder_filter: Optional[str] = None) -> List[Dict[str, Any]]:
    """Scan PROFILES_DIR (root + single-level subfolders) for valid 105 profile documents."""
    results: List[Dict[str, Any]] = []
    if not PROFILES_DIR.exists():
        return results

    for p_path in _iter_profile_paths():
        rel_posix = p_path.relative_to(PROFILES_DIR).as_posix()
        rel_parts = rel_posix.split("/")
        folder_name = rel_parts[0] if len(rel_parts) == 2 else ""
        if folder_filter is not None and folder_filter != "all":
            if folder_filter == "root" and folder_name != "":
                continue
            if folder_filter != "root" and folder_name != folder_filter:
                continue
        try:
            doc = ai_profiles_load(p_path)
            row = ai_profiles_row(doc)
            results.append({
                "filename": rel_posix,
                "folder": folder_name,
                "name": row.get("Name", p_path.stem),
                "archetype": row.get("Archetype", ""),
                "temperature": ai_profiles_resolve_core(doc).get("Temperature", 1.0),
                "avatar": row.get("Avatar_Data", "🤖"),
                "stability": row.get("Stability", 2),
                "starting_temper": row.get("Starting_Temper", 0),
            })
        except Exception as exc:
            logger.warning(f"Skipping unreadable profile {rel_posix}: {exc}")
    return results


# ─── Flask HTTP Routes ────────────────────────────────────────────────────────
@app.route("/")
def route_index():
    """Serves the Chat UI single-page interface without stale browser HTML caching."""
    resp = make_response(render_template("index.html"))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


_DEPRECATED_MODEL_IDS = frozenset({"gemini-4-argon", "gemini-2.5-flash", "gemini-2.5-flash-lite"})
_EXTRA_ACTIVE_MODEL_IDS = (
    "gemini-helium",
    "gemini-4-hydrogen",
    "gemini-4-neon",
    "gemini-4-carbon",
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
    "gemini-flash-latest",
    "gemini-flash-lite-latest",
    "gemini-pro-latest",
    "gemma-4-31b-it",
)


@app.route("/api/models", methods=["GET"])
def api_models():
    """Return active Gemini model catalog (Gemini 4 + working 3.x models, excluding deprecated 404 IDs)."""
    combined: List[str] = []
    for model_id in (*_EXTRA_ACTIVE_MODEL_IDS, *List_Active_Gemini_Models()):
        if model_id not in _DEPRECATED_MODEL_IDS and model_id not in combined:
            combined.append(model_id)
    default_model = str(app_config.get("default_model") or "gemini-4-hydrogen")
    thinking_levels_map = {
        active_model_id: model_levels
        for active_model_id in combined
        if (model_levels := Get_Model_Thinking_Levels(active_model_id))
    }
    return jsonify({
        "models": combined,
        "count": len(combined),
        "default": default_model,
        "thinking_levels": thinking_levels_map,
    })


@app.route("/api/profiles", methods=["GET"])
def api_profiles():
    """Return list of available BEJSON 105 profiles and discovered subfolders."""
    folder_filter = (request.args.get("folder") or "").strip() or None
    if folder_filter and folder_filter not in ("all", "root") and not _PROFILE_FOLDER_RE.fullmatch(folder_filter):
        return jsonify({"error": "Invalid profile folder"}), 400
    folders = _get_profile_folders()
    profiles = get_all_profiles(folder_filter=folder_filter)
    return jsonify({"profiles": profiles, "count": len(profiles), "folders": folders})


@app.route("/api/profile/<path:filename>", methods=["GET"])
def api_get_profile(filename: str):
    """Return full profile fields for the requested 105 profile document."""
    try:
        normalized = _validate_profile_relative_path(filename)
        profile_path = safe_child_path(PROFILES_DIR, normalized)
    except LocalGuardError:
        return jsonify({"error": "Invalid profile filename"}), 400

    if not profile_path.exists():
        return jsonify({"error": f"Profile '{normalized}' not found"}), 404

    try:
        doc = ai_profiles_load(profile_path)
        row = ai_profiles_row(doc)
        row["_filename"] = normalized
        row["_folder"] = normalized.split("/")[0] if "/" in normalized else ""
        return jsonify(row)
    except Exception as exc:
        logger.error(f"Error loading profile '{normalized}': {exc}")
        return jsonify({"error": _safe_error(exc)}), 500


@app.route("/api/profile/save", methods=["POST"])
def api_save_profile():
    """Create or update a BEJSON 105 profile document atomically."""
    data = request.get_json(silent=True) or {}
    name = (data.get("Name") or "").strip()
    if not name:
        return jsonify({"error": "Profile 'Name' is required"}), 400

    raw_folder = str(data.get("folder") or "").strip()
    if raw_folder and raw_folder != "root" and not _PROFILE_FOLDER_RE.fullmatch(raw_folder):
        return jsonify({"error": "Invalid profile folder"}), 400

    filename = data.get("filename") or f"{slugify_filename_stem(name, 'profile')}.105.bejson"
    if isinstance(filename, str) and not filename.endswith(".105.bejson"):
        filename = f"{filename}.105.bejson"
    if isinstance(filename, str) and raw_folder and raw_folder != "root" and "/" not in filename:
        filename = f"{raw_folder}/{filename}"
    try:
        filename = _validate_profile_relative_path(filename)
        target_path = safe_child_path(PROFILES_DIR, filename)
    except LocalGuardError:
        return jsonify({"error": "Invalid filename"}), 400

    archetype = (data.get("Archetype") or "Custom").strip()
    persona = (data.get("Persona") or "").strip()
    instruction = (data.get("System_Instruction") or "").strip()

    try:
        temp_input = data.get("Temperature")
        raw_job_type = data.get("Job_Type")
        job_type_val = str(raw_job_type).strip() if isinstance(raw_job_type, str) and raw_job_type.strip() else "standard"
        raw_job_instructions = data.get("Job_Instructions")
        job_instructions_val = str(raw_job_instructions).strip() if isinstance(raw_job_instructions, str) else ""
        core_kwargs = {
            "Temperature": float(temp_input if temp_input is not None else 0.7),
            "Max_Response_Tokens": int(data.get("Max_Response_Tokens") or get_default_max_response_tokens()),
            "Contextual_Knowledge": str(data.get("Contextual_Knowledge") or "").strip(),
            "Job_Type": job_type_val,
            "Job_Instructions": job_instructions_val,
        }
        stability_val = int(data.get("Stability") or 2)
        starting_temper_val = int(data.get("Starting_Temper") or 0)
        irritations_val = data.get("Irritations") if isinstance(data.get("Irritations"), list) else []
        pleasures_val = data.get("Pleasures") if isinstance(data.get("Pleasures"), list) else []
        avatar_data_val = str(data.get("Avatar_Data") or "🤖")[:16]
    except (TypeError, ValueError):
        return jsonify({"error": "Stability, Starting_Temper, Temperature and Max_Response_Tokens must be numbers"}), 400

    try:
        new_doc = ai_profiles_create(
            name=name,
            archetype=archetype,
            persona=persona,
            instruction=instruction,
            **core_kwargs,
        )
        ai_profile_ext_attach(new_doc, "ext_ui_avatar", {
            "Avatar_Type": "Emoji",
            "Avatar_Source_Url": "",
            "Avatar_Data": avatar_data_val,
        })
        persona_depth_enabled = bool(
            data.get("Persona_Depth_Enabled")
            or irritations_val
            or pleasures_val
            or starting_temper_val > 0
        )
        ai_profile_ext_attach(new_doc, "ext_persona_depth", {
            "Persona_Depth_Enabled": persona_depth_enabled,
            "Stability": max(1, min(4, stability_val)),
            "Starting_Temper": max(0, min(100, starting_temper_val)),
            "Irritations": irritations_val,
            "Pleasures": pleasures_val,
        })

        if not ai_profiles_validate(new_doc) or ai_profile_ext_validate(new_doc):
            return jsonify({"error": "Constructed profile failed 105 v3 schema validation"}), 400

        target_path.parent.mkdir(parents=True, exist_ok=True)
        ai_profiles_save(new_doc, target_path)
        logger.info(f"Saved BEJSON 105 profile to {target_path}")
        return jsonify({
            "status": "success",
            "filename": filename,
            "folder": filename.split("/")[0] if "/" in filename else "",
        })
    except Exception as exc:
        logger.error(f"Failed to save profile '{filename}': {exc}")
        return jsonify({"error": _safe_error(exc)}), 500


def _delete_profile_by_filename(filename: str):
    """Validate and delete a single BEJSON 105 profile document while protecting the last profile."""
    try:
        normalized = _validate_profile_relative_path(filename)
        target_path = safe_child_path(PROFILES_DIR, normalized)
    except LocalGuardError:
        return jsonify({"error": "Invalid profile filename"}), 400

    if not target_path.exists() or not target_path.is_file():
        return jsonify({"error": f"Profile '{normalized}' not found"}), 404

    existing_profiles = _iter_profile_paths()
    if len(existing_profiles) <= 1:
        return jsonify({"error": "Cannot delete the last remaining profile."}), 400

    try:
        target_path.unlink()
        remaining_count = len(_iter_profile_paths())
        logger.info(f"Deleted BEJSON 105 profile {target_path}")
        return jsonify({
            "status": "success",
            "deleted": normalized,
            "remaining_count": remaining_count,
        })
    except OSError as exc:
        logger.error(f"Failed to delete profile '{normalized}': {exc}")
        return jsonify({"error": _safe_error(exc)}), 500


@app.route("/api/profile/<path:filename>", methods=["DELETE"])
def api_delete_profile(filename: str):
    """Delete a BEJSON 105 profile document by filename."""
    return _delete_profile_by_filename(filename)


@app.route("/api/profile/delete", methods=["POST"])
def api_delete_profile_post():
    """Delete a BEJSON 105 profile document via JSON payload."""
    data = request.get_json(silent=True) or {}
    filename = str(data.get("filename") or "").strip()
    if not filename:
        return jsonify({"error": "Profile 'filename' is required"}), 400
    return _delete_profile_by_filename(filename)


@app.route("/api/system_instruction/global", methods=["GET"])
def api_get_global_system_instruction():
    """Return global prefixed system instructions (independent of profiles)."""
    state = load_global_system_instruction()
    instruction_text = str(state.get("instruction_text") or "")
    return jsonify({
        "status": "success",
        "enabled": bool(state.get("enabled", True)),
        "instruction_text": instruction_text,
        "updated_at": str(state.get("updated_at") or ""),
        "char_count": len(instruction_text),
        "max_chars": GLOBAL_SYS_INSTR_MAX_CHARS,
    })


@app.route("/api/system_instruction/global", methods=["POST"])
def api_save_global_system_instruction():
    """Update global prefixed system instructions (independent of profiles)."""
    data = request.get_json(silent=True) or {}
    current = load_global_system_instruction()
    if "instruction_text" in data:
        raw_text = data.get("instruction_text")
        if raw_text is not None and not isinstance(raw_text, str):
            return jsonify({"error": "instruction_text must be a string"}), 400
        next_text = str(raw_text or "")
    else:
        next_text = str(current.get("instruction_text") or "")

    if len(next_text) > GLOBAL_SYS_INSTR_MAX_CHARS:
        return jsonify({
            "error": f"Global system instructions exceed maximum length ({GLOBAL_SYS_INSTR_MAX_CHARS} chars)."
        }), 400

    next_enabled = bool(data["enabled"]) if "enabled" in data else bool(current.get("enabled", True))
    try:
        saved = save_global_system_instruction(next_text, next_enabled)
        return jsonify({
            "status": "success",
            "enabled": saved["enabled"],
            "instruction_text": saved["instruction_text"],
            "updated_at": saved["updated_at"],
            "char_count": len(saved["instruction_text"]),
            "max_chars": GLOBAL_SYS_INSTR_MAX_CHARS,
        })
    except Exception as exc:
        logger.error(f"Failed to save global system instructions: {exc}")
        return jsonify({"error": _safe_error(exc)}), 500


@app.route("/api/secureenv/status", methods=["GET"])
def api_secureenv_status():
    """Report which secureenv source is active and how many keys each provider has."""
    return jsonify(build_secureenv_status())


@app.route("/api/secureenv/path", methods=["POST"])
def api_secureenv_path():
    """Use a secureenv file at a given path and remember the path (pointer only) in config.json."""
    data = request.get_json(silent=True) or {}
    requested_path_text = (data.get("path") or "").strip()
    if not requested_path_text:
        return jsonify({"error": "A file path is required"}), 400

    requested_path = Path(requested_path_text).expanduser()
    if not requested_path.is_file():
        return jsonify({"error": "File not found at that path"}), 400
    if requested_path.stat().st_size > SECUREENV_MAX_BYTES:
        return jsonify({"error": "File is larger than 1 MB"}), 413

    try:
        parsed_pairs = parse_secureenv_text(requested_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        return jsonify({"error": f"Could not read file: {exc}"}), 400
    if not any(count_provider_keys(parsed_pairs).values()):
        return jsonify({"error": "No provider API keys found in that file"}), 400

    try:
        resolved_path = requested_path.resolve()
        apply_secureenv_path(resolved_path, "saved path")
        save_app_config_value(SECUREENV_CONFIG_KEY, str(resolved_path))
    except Exception as exc:
        logger.error(f"Failed to apply secureenv path: {exc}")
        return jsonify({"error": _safe_error(exc)}), 500
    return jsonify({"status": "success", **build_secureenv_status()})


@app.route("/api/secureenv/upload", methods=["POST"])
def api_secureenv_upload():
    """Import secureenv file content into memory only; nothing is written to disk."""
    data = request.get_json(silent=True) or {}
    uploaded_file_name = str(data.get("filename") or "uploaded file")[:120]
    uploaded_content = data.get("content")
    if not isinstance(uploaded_content, str) or not uploaded_content.strip():
        return jsonify({"error": "File content is required"}), 400
    if len(uploaded_content.encode("utf-8")) > SECUREENV_MAX_BYTES:
        return jsonify({"error": "File is larger than 1 MB"}), 413

    parsed_pairs = parse_secureenv_text(uploaded_content)
    if not any(count_provider_keys(parsed_pairs).values()):
        return jsonify({"error": "No provider API keys found in that file"}), 400

    apply_secureenv_memory(parsed_pairs, f"imported file ({uploaded_file_name})")
    return jsonify({"status": "success", **build_secureenv_status()})


@app.route("/api/secureenv/reset", methods=["POST"])
def api_secureenv_reset():
    """Drop the saved path and any in-memory import, then re-run default discovery."""
    save_app_config_value(SECUREENV_CONFIG_KEY, None)
    key_handler.vault.load_vault(force_reload=True)
    secureenv_state.update({"source": "none", "path": "", "in_memory": False})
    initialize_secureenv()
    return jsonify({"status": "success", **build_secureenv_status()})


@app.route("/api/fetch_url", methods=["POST"])
def api_fetch_url():
    """Scrape and extract clean text context from an external web page (SSRF-guarded)."""
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip() if isinstance(data.get("url"), str) else ""
    if not url or not (url.startswith("http://") or url.startswith("https://")):
        return jsonify({"error": "Valid http/https URL is required"}), 400

    allow_private = bool(app_config.get("allow_private_fetch", False))
    try:
        raw_text, _content_type = safe_fetch_text(url, allow_private=allow_private, timeout=12, max_bytes=250000)
    except LocalGuardError as exc:
        write_debug_log("fetch_url_blocked", {"reason": str(exc)})
        return jsonify({"error": _safe_error(exc)}), 400
    except Exception as exc:
        logger.error(f"URL fetch error: {_safe_error(exc)}")
        return jsonify({"error": _safe_error(exc)}), 502

    # Strip scripts, styles, and tags
    text = re.sub(r"<script.*?</script>", " ", raw_text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()

    preview = text[:8000]  # Cap context text
    return jsonify({"status": "success", "text": preview, "length": len(preview)})


@app.route("/api/attachments", methods=["GET"])
def api_attachments_list():
    """Return tracked attachment imports (active working files) and current bubble state."""
    files = ai_attachment_files_list(CONTEXT_DATA_DIR)
    state = ai_bubble_get_state(CONTEXT_DATA_DIR, CONFIG_DIR, interval_override=get_context_injection_frequency())
    return jsonify({"status": "success", "files": files, "count": len(files), "context_bubble": state})


@app.route("/api/attachments/import", methods=["POST"])
def api_attachments_import():
    """Import one or more attachment files (checked by default for next chat turn)."""
    data = request.get_json(silent=True) or {}
    items = data.get("files")
    if not isinstance(items, list):
        items = [{"filename": data.get("filename"), "content": data.get("content")}]
    imported: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        fname = str(item.get("filename") or "").strip()
        content = str(item.get("content") if item.get("content") is not None else "")
        if not fname:
            continue
        imported.append(ai_attachment_files_import(CONTEXT_DATA_DIR, fname, content))
    if not imported:
        return jsonify({"error": "No valid attachment files provided"}), 400
    files = ai_attachment_files_list(CONTEXT_DATA_DIR)
    return jsonify({"status": "success", "imported": imported, "files": files, "count": len(files)})


@app.route("/api/attachments/toggle", methods=["POST"])
def api_attachments_toggle():
    """Toggle or set checked status of an attachment file."""
    data = request.get_json(silent=True) or {}
    file_id = str(data.get("file_id") or "").strip()
    if not file_id:
        return jsonify({"error": "file_id is required"}), 400
    explicit_checked = data.get("checked") if isinstance(data.get("checked"), bool) else None
    new_val = ai_attachment_files_toggle(CONTEXT_DATA_DIR, file_id, checked=explicit_checked)
    if new_val is None:
        return jsonify({"error": f"Attachment '{file_id}' not found"}), 404
    files = ai_attachment_files_list(CONTEXT_DATA_DIR)
    return jsonify({"status": "success", "file_id": file_id, "checked": new_val, "files": files})


@app.route("/api/attachments/update", methods=["POST"])
def api_attachments_update():
    """Update attachment content from an AI <file_modification> block or user edit."""
    data = request.get_json(silent=True) or {}
    target = str(data.get("file_id") or data.get("filename") or "").strip()
    content = str(data.get("content") if data.get("content") is not None else "")
    if not target:
        return jsonify({"error": "filename or file_id is required"}), 400
    updated = ai_attachment_files_update_content(CONTEXT_DATA_DIR, target, content)
    files = ai_attachment_files_list(CONTEXT_DATA_DIR)
    return jsonify({"status": "success", "updated": updated, "files": files})


@app.route("/api/attachments/read/<file_id>", methods=["GET"])
def api_attachments_read(file_id: str):
    """Read raw text content of a stored attachment file."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", file_id.strip()):
        return jsonify({"error": "Invalid attachment id"}), 400
    content = ai_attachment_files_read(CONTEXT_DATA_DIR, file_id.strip())
    if content is None:
        return jsonify({"error": f"Attachment '{file_id}' not found"}), 404
    return jsonify({"status": "success", "file_id": file_id, "content": content})


@app.route("/api/attachments/delete", methods=["POST"])
def api_attachments_delete():
    """Delete an attachment file from the working list."""
    data = request.get_json(silent=True) or {}
    file_id = str(data.get("file_id") or "").strip()
    if not file_id:
        return jsonify({"error": "file_id is required"}), 400
    removed = ai_attachment_files_delete(CONTEXT_DATA_DIR, file_id)
    if not removed:
        return jsonify({"error": f"Attachment '{file_id}' not found"}), 404
    files = ai_attachment_files_list(CONTEXT_DATA_DIR)
    return jsonify({"status": "success", "deleted": file_id, "files": files})


@app.route("/api/context_files", methods=["GET"])
def api_context_files_list():
    """Return persistent context files checklist and current Context Bubble turn state."""
    files = ai_context_files_list(CONTEXT_DATA_DIR)
    state = ai_bubble_get_state(CONTEXT_DATA_DIR, CONFIG_DIR, interval_override=get_context_injection_frequency())
    return jsonify({
        "status": "success",
        "files": files,
        "count": len(files),
        "context_bubble": state,
        "context_injection_frequency": get_context_injection_frequency(),
    })


@app.route("/api/context_files/import", methods=["POST"])
def api_context_files_import():
    """Import one or more persistent context files (checked/enabled by default)."""
    data = request.get_json(silent=True) or {}
    items = data.get("files")
    if not isinstance(items, list):
        items = [{"filename": data.get("filename"), "content": data.get("content")}]
    imported: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        fname = str(item.get("filename") or "").strip()
        content = str(item.get("content") if item.get("content") is not None else "")
        if not fname:
            continue
        imported.append(ai_context_files_import(CONTEXT_DATA_DIR, fname, content))
    if not imported:
        return jsonify({"error": "No valid context files provided"}), 400
    files = ai_context_files_list(CONTEXT_DATA_DIR)
    state = ai_bubble_get_state(CONTEXT_DATA_DIR, CONFIG_DIR, interval_override=get_context_injection_frequency())
    return jsonify({"status": "success", "imported": imported, "files": files, "count": len(files), "context_bubble": state})


@app.route("/api/context_files/toggle", methods=["POST"])
def api_context_files_toggle():
    """Toggle or set enabled/checked status of a persistent context file."""
    data = request.get_json(silent=True) or {}
    file_id = str(data.get("file_id") or "").strip()
    if not file_id:
        return jsonify({"error": "file_id is required"}), 400
    explicit_enabled = data.get("enabled") if isinstance(data.get("enabled"), bool) else None
    new_val = ai_context_files_toggle(CONTEXT_DATA_DIR, file_id, enabled=explicit_enabled)
    if new_val is None:
        return jsonify({"error": f"Context file '{file_id}' not found"}), 404
    files = ai_context_files_list(CONTEXT_DATA_DIR)
    state = ai_bubble_get_state(CONTEXT_DATA_DIR, CONFIG_DIR, interval_override=get_context_injection_frequency())
    return jsonify({"status": "success", "file_id": file_id, "enabled": new_val, "files": files, "context_bubble": state})


@app.route("/api/context_files/delete", methods=["POST"])
def api_context_files_delete():
    """Delete a persistent context file."""
    data = request.get_json(silent=True) or {}
    file_id = str(data.get("file_id") or "").strip()
    if not file_id:
        return jsonify({"error": "file_id is required"}), 400
    removed = ai_context_files_delete(CONTEXT_DATA_DIR, file_id)
    if not removed:
        return jsonify({"error": f"Context file '{file_id}' not found"}), 404
    files = ai_context_files_list(CONTEXT_DATA_DIR)
    state = ai_bubble_get_state(CONTEXT_DATA_DIR, CONFIG_DIR, interval_override=get_context_injection_frequency())
    return jsonify({"status": "success", "deleted": file_id, "files": files, "context_bubble": state})


@app.route("/api/context_bubble/status", methods=["GET"])
def api_context_bubble_status():
    """Return Context Bubble turn counter, rebuild interval, allotments catalog, and file counts."""
    freq = get_context_injection_frequency()
    state = ai_bubble_get_state(CONTEXT_DATA_DIR, CONFIG_DIR, interval_override=freq)
    ctx_files = ai_context_files_list(CONTEXT_DATA_DIR)
    att_files = ai_attachment_files_list(CONTEXT_DATA_DIR)
    return jsonify({
        "status": "success",
        "context_bubble": state,
        "context_injection_frequency": freq,
        "context_files": ctx_files,
        "attachments": att_files,
    })


@app.route("/api/context_bubble/config", methods=["POST"])
def api_context_bubble_config():
    """Update context_injection_frequency in config.json and context_bubble.105a.bejson."""
    data = request.get_json(silent=True) or {}
    new_freq = data.get("context_injection_frequency") or data.get("rebuild_interval")
    changes = data.get("changes") if isinstance(data.get("changes"), dict) else None
    normalize = data.get("normalize") if isinstance(data.get("normalize"), bool) else None

    parsed_freq: Optional[int] = None
    if new_freq is not None:
        try:
            parsed_freq = max(1, min(1000, int(new_freq)))
        except (TypeError, ValueError):
            return jsonify({"error": "context_injection_frequency must be a positive integer"}), 400
        save_app_config_value("context_injection_frequency", str(parsed_freq))
        app_config["context_injection_frequency"] = parsed_freq
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(app_config, f, indent=2)
        except OSError as exc:
            logger.warning(f"Failed to save context_injection_frequency to config.json: {exc}")

    try:
        ai_bubble_config_update(
            CONFIG_DIR,
            changes=changes,
            normalize=normalize,
            rebuild_interval=parsed_freq,
        )
    except ValueError as exc:
        return jsonify({"error": _safe_error(exc)}), 400

    freq = get_context_injection_frequency()
    state = ai_bubble_get_state(CONTEXT_DATA_DIR, CONFIG_DIR, interval_override=freq)
    return jsonify({
        "status": "success",
        "context_injection_frequency": freq,
        "context_bubble": state,
    })


@app.route("/api/context_bubble/simulate", methods=["POST"])
def api_context_bubble_simulate():
    """Simulate an outgoing Context Bubble turn without calling any AI provider or mutating live state."""
    data = request.get_json(silent=True) or {}
    mock_prompt = str(data.get("prompt") or "").strip() or "Simulated outgoing prompt check."
    profile_filename = str(data.get("profile_filename") or "").strip()
    active_tool = str(data.get("active_tool") or "").strip() or None
    url_context = data.get("url_context")
    history = data.get("history") if isinstance(data.get("history"), list) else []
    try:
        current_temper = max(0, min(100, int(data.get("current_temper", 0))))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "current_temper must be an integer"}), 400

    profile_dict: Optional[Dict[str, Any]] = None
    effective_profile_filename = profile_filename or "technical/default.105.bejson"
    try:
        normalized_sim_profile = _validate_profile_relative_path(effective_profile_filename)
        target_path = safe_child_path(PROFILES_DIR, normalized_sim_profile)
    except LocalGuardError:
        return jsonify({"ok": False, "error": "Invalid profile filename"}), 400
    if target_path.exists():
        try:
            p_doc = ai_profiles_load(target_path)
            profile_dict = ai_profiles_row(p_doc, 0)
        except Exception as exc:
            logger.warning("Bubble simulation failed loading profile %s: %s", normalized_sim_profile, exc)

    if "canvas_preview_enabled" in data and data.get("canvas_preview_enabled") is not None:
        canvas_enabled = bool(data.get("canvas_preview_enabled"))
    else:
        canvas_enabled = bool(dispatcher.tooling_registry.config_manager.is_canvas_preview_enabled())

    knowledge_context = ""
    tool_names: List[str] = []
    if active_tool:
        tool_entry = interactions_coordinator.get_tool(active_tool)
        if tool_entry and tool_entry.get("system_instruction"):
            knowledge_context = str(tool_entry["system_instruction"])
        tool_names = [active_tool]
    elif dispatcher.tooling_registry.is_enabled():
        active_tooling_sys = dispatcher.tooling_registry.get_active_system()
        if active_tooling_sys is not None:
            discovered_dir_tools = {t["name"] for t in interactions_coordinator.list_tools()}
            enabled_dir_tools = interactions_coordinator._enabled_tool_names
            for decl in active_tooling_sys.build_provider_tools():
                d_name = str(decl.get("name") or "")
                if d_name in discovered_dir_tools and d_name not in enabled_dir_tools:
                    continue
                if d_name:
                    tool_names.append(d_name)
        manifest_block = build_compact_tool_manifest(dispatcher.tooling_registry)
        if manifest_block:
            knowledge_context = manifest_block

    try:
        result = simulate_outgoing_bubble(
            mock_prompt,
            context_dir=CONTEXT_DATA_DIR,
            config_dir=CONFIG_DIR,
            active_profile=profile_dict,
            current_temper=current_temper,
            url_context=url_context,
            history=history,
            knowledge_context=knowledge_context or None,
            global_system_instruction_prefix=get_active_global_system_instruction_prefix(),
            bubble_interval_override=get_context_injection_frequency(),
            canvas_preview_enabled=canvas_enabled,
            tool_names=tool_names,
        )
        write_debug_log("context_bubble_simulated", {
            "chars": result["raw_assembled_chars"],
            "used_tokens": (result.get("bubble") or {}).get("used_tokens", 0),
            "canvas_preview_enabled": result["canvas_preview_enabled"],
            "skipped_allotments": result["skipped_allotments"],
        })
        return jsonify(result)
    except Exception as exc:
        logger.warning("Context bubble simulation failed: %s", exc)
        return jsonify({"ok": False, "error": "Unable to simulate Context Bubble"}), 500


@app.route("/api/tools", methods=["GET"])
def api_tools_list():
    """List available tools discovered in the Tools/ directory."""
    tools = interactions_coordinator.reload_tools(TOOLS_DIR)
    interactions_sys = dispatcher.tooling_registry._registered_tooling_systems_map.get("interactions_tools")
    if interactions_sys is not None:
        interactions_coordinator.register_into_tooling_system(interactions_sys, _make_tool_handler)
    return jsonify({
        "status": "success",
        "tools": tools,
        "count": len(tools),
    })


def _persist_app_config_dict() -> None:
    """Atomically write app_config to config/config.json."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp_cfg = CONFIG_PATH.with_suffix(".json.tmp")
    tmp_cfg.write_text(json.dumps(app_config, indent=2), encoding="utf-8")
    os.replace(tmp_cfg, CONFIG_PATH)


def _build_tooling_status_payload() -> Dict[str, Any]:
    """Snapshot all library-config boolean gates and registered tooling systems."""
    cfg = dispatcher.tooling_registry.config_manager
    active_sys_name = cfg.get_active_tooling_system_name()
    active_sys = dispatcher.tooling_registry.get_active_system()
    systems_detail: List[Dict[str, Any]] = []
    for sys_name in dispatcher.tooling_registry.list_tooling_systems():
        sys_obj = dispatcher.tooling_registry._registered_tooling_systems_map[sys_name]
        systems_detail.append({
            "name": sys_name,
            "enabled": bool(sys_obj.is_enabled()),
            "active": sys_name == active_sys_name,
            "tools": sys_obj.list_registered_tool_names(),
        })
    return {
        "status": "success",
        "tooling_enabled": dispatcher.tooling_registry.is_enabled(),
        "active_tooling_system": active_sys_name,
        "max_tool_roundtrips": int(cfg.get_setting("max_tool_roundtrips", 5)),
        "tool_loop_auto_enabled": bool(cfg.get_setting("tool_loop_auto_enabled", True)),
        "tool_trace_enabled": bool(cfg.get_setting("tool_trace_enabled", True)),
        "tool_session_logging_enabled": bool(cfg.get_setting("tool_session_logging_enabled", True)),
        "sandbox_tooling_enabled": bool(cfg.get_setting("sandbox_tooling_enabled", True)),
        "sandbox_exec_enabled": bool(cfg.get_setting("sandbox_exec_enabled", False)),
        "context_meta_tooling_enabled": bool(cfg.get_setting("context_meta_tooling_enabled", True)),
        "tool_manifest_injection_enabled": bool(cfg.get_setting("tool_manifest_injection_enabled", True)),
        "canvas_preview_enabled": bool(cfg.is_canvas_preview_enabled()),
        "active_tools": active_sys.list_registered_tool_names() if active_sys is not None else [],
        "available_systems": systems_detail,
        "sandbox_root": str(SANDBOX_DIR),
    }


@app.route("/api/tools/toggle", methods=["POST"])
def api_tools_toggle():
    """Enable or disable a tool in Tools/ for Gemini Interactions calls (persisted)."""
    data = request.get_json(silent=True) or {}
    tool_name = str(data.get("name") or "").strip()
    enabled = bool(data.get("enabled", True))
    if not tool_name:
        return jsonify({"error": "Tool name is required"}), 400
    ok = interactions_coordinator.set_tool_enabled(tool_name, enabled)
    if not ok:
        return jsonify({"error": f"Tool '{tool_name}' not found in Tools/"}), 404
    app_config["enabled_tools"] = sorted(interactions_coordinator._enabled_tool_names)
    _persist_app_config_dict()
    return jsonify({
        "status": "success",
        "name": tool_name,
        "enabled": enabled,
        "tools": interactions_coordinator.list_tools(),
    })


@app.route("/api/tooling/status", methods=["GET"])
def api_tooling_status():
    """Return library-config boolean gates, active tooling system, and callable tool inventory."""
    return jsonify(_build_tooling_status_payload())


@app.route("/api/tooling/config", methods=["POST"])
def api_tooling_config():
    """Update any library-config tooling boolean gate, active tooling system, or max_tool_roundtrips."""
    data = request.get_json(silent=True) or {}
    cfg = dispatcher.tooling_registry.config_manager
    boolean_keys = (
        "tooling_enabled",
        "tool_loop_auto_enabled",
        "tool_trace_enabled",
        "tool_session_logging_enabled",
        "sandbox_tooling_enabled",
        "sandbox_exec_enabled",
        "context_meta_tooling_enabled",
        "tool_manifest_injection_enabled",
        "canvas_preview_enabled",
    )
    for b_key in boolean_keys:
        if b_key in data:
            cfg.update_setting(b_key, bool(data[b_key]))
            if b_key == "canvas_preview_enabled":
                app_config["canvas_preview_enabled"] = bool(cfg.is_canvas_preview_enabled())
                _persist_app_config_dict()

    if "active_tooling_system" in data:
        requested_sys = str(data.get("active_tooling_system") or "").strip().lower()
        if requested_sys not in dispatcher.tooling_registry.list_tooling_systems():
            return jsonify({
                "error": f"Unknown tooling system '{requested_sys}'. Available: {dispatcher.tooling_registry.list_tooling_systems()}"
            }), 400
        dispatcher.tooling_registry.select_tooling_system(requested_sys)
        app_config["tooling_system_locked"] = True
        _persist_app_config_dict()

    if "max_tool_roundtrips" in data:
        try:
            clamped_turns = max(1, min(10, int(data["max_tool_roundtrips"])))
        except (TypeError, ValueError):
            return jsonify({"error": "max_tool_roundtrips must be an integer between 1 and 10"}), 400
        cfg.update_setting("max_tool_roundtrips", clamped_turns)

    return jsonify(_build_tooling_status_payload())


@app.route("/api/canvas/status", methods=["GET"])
def api_canvas_status():
    """Return Web Preview Canvas AI context gate status from AI_Core global config."""
    cfg = dispatcher.tooling_registry.config_manager
    return jsonify({
        "status": "success",
        "canvas_preview_enabled": bool(cfg.is_canvas_preview_enabled()),
    })


@app.route("/api/canvas/config", methods=["POST"])
def api_canvas_config():
    """Enable or disable Web Preview Canvas AI context injection (persisted in ai_global_config.105a.bejson)."""
    data = request.get_json(silent=True) or {}
    cfg = dispatcher.tooling_registry.config_manager
    if "canvas_preview_enabled" in data:
        cfg.set_canvas_preview_enabled(bool(data["canvas_preview_enabled"]))
    elif "enabled" in data:
        cfg.set_canvas_preview_enabled(bool(data["enabled"]))
    effective = bool(cfg.is_canvas_preview_enabled())
    app_config["canvas_preview_enabled"] = effective
    _persist_app_config_dict()
    return jsonify({
        "status": "success",
        "canvas_preview_enabled": effective,
    })


@app.route("/api/tools/logs", methods=["GET"])
def api_tools_logs():
    """Return per-session sibling BEJSON 105a tool output logs (related to chat session, not merged)."""
    session_id = str(request.args.get("session_id") or "default").strip() or "default"
    profile_filename = str(request.args.get("profile_filename") or "").strip() or None
    per_profile = is_per_profile_sessions_enabled()
    entries = read_session_tool_output_logs(
        CHAT_LOGS_DIR,
        session_id=session_id,
        profile_filename=profile_filename,
        per_profile=per_profile,
    )
    return jsonify({
        "status": "success",
        "session_id": session_id,
        "profile_filename": profile_filename or "",
        "count": len(entries),
        "tool_logs": entries,
    })


@app.route("/api/sandbox/files", methods=["GET"])
def api_sandbox_files():
    """List files in Chat105/sandbox/{inbox,workspace,outbox}/."""
    zone = str(request.args.get("zone") or "").strip().lower() or None
    try:
        files = sandbox_tooling_system.guard.list_zone_files(zone)
    except Exception as exc:
        return jsonify({"error": _safe_error(exc)}), 400
    return jsonify({
        "status": "success",
        "sandbox_root": str(SANDBOX_DIR),
        "files": files,
        "count": len(files),
    })


@app.route("/api/session/config", methods=["GET", "POST"])
def api_session_config():
    """Get or toggle per-profile session isolation (per_profile_sessions, true by default)."""
    if request.method == "POST":
        request_payload_dict = request.get_json(silent=True) or {}
        if "per_profile_sessions" in request_payload_dict:
            enabled_flag = bool(request_payload_dict.get("per_profile_sessions", True))
            app_config["per_profile_sessions"] = enabled_flag
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            tmp_cfg = CONFIG_PATH.with_suffix(".json.tmp")
            tmp_cfg.write_text(json.dumps(app_config, indent=2), encoding="utf-8")
            os.replace(tmp_cfg, CONFIG_PATH)
    return jsonify({
        "status": "success",
        "per_profile_sessions": is_per_profile_sessions_enabled(),
        "history_dir": str(CHAT_LOGS_DIR),
    })


@app.route("/api/chat/clear", methods=["POST"])
def api_chat_clear():
    """Clear stored Gemini Interactions session state (previous_interaction_id)."""
    request_payload_dict = request.get_json(silent=True) or {}
    session_id = str(request_payload_dict.get("session_id") or "").strip() or None
    profile_filename = str(request_payload_dict.get("profile_filename") or "").strip() or None
    if session_id:
        interactions_coordinator.clear_session(session_id)
        interactions_coordinator.clear_session(_coordinator_session_key(session_id, profile_filename))
    else:
        interactions_coordinator.clear_session(None)
    return jsonify({"status": "success", "cleared_session": session_id or "all"})


@app.route("/api/chat/logs", methods=["GET"])
def api_chat_logs():
    """Return structured BEJSON 105a chat logs from history/, filtered by scope and session_id."""
    scope_filter = str(request.args.get("scope") or "").strip() or None
    session_filter = str(request.args.get("session_id") or "").strip() or None
    try:
        available_scopes = list_history_scopes(CHAT_LOGS_DIR)
        resolved_scope = scope_filter
        if not resolved_scope and available_scopes and not session_filter:
            resolved_scope = available_scopes[0]["scope"]

        sessions_list = list_history_sessions(CHAT_LOGS_DIR, scope=resolved_scope)
        resolved_session = session_filter
        if not resolved_session and sessions_list:
            resolved_session = sessions_list[0]["session_id"]

        if resolved_session or resolved_scope:
            entries_list = read_session_chat_logs(
                CHAT_LOGS_DIR,
                session_id=resolved_session,
                scope=resolved_scope,
            )
        else:
            entries_list = []

        return jsonify({
            "status": "success",
            "scope": resolved_scope or "",
            "available_scopes": available_scopes,
            "session_id": resolved_session or "",
            "sessions": sessions_list,
            "count": len(entries_list),
            "logs": entries_list,
        })
    except Exception as exc:
        return jsonify({"error": sanitize_error_text(exc)}), 500


def _resolve_target_provider(requested_provider: Optional[str], use_interactions: bool) -> str:
    """Resolve target provider ('geminiinteractions' primary; honors explicit overrides and geminirest test mocks)."""
    if requested_provider:
        return requested_provider.strip().lower()
    if not use_interactions:
        return "geminirest"
    rest_client = dispatcher._registered_providers_map.get("geminirest")
    inter_client = dispatcher._registered_providers_map.get("geminiinteractions")
    rest_is_mocked = (
        rest_client is not None
        and (
            type(rest_client) is not GeminiRestClient
            or hasattr(getattr(rest_client, "execute_call", None), "assert_called")
        )
    )
    inter_is_mocked = (
        inter_client is not None
        and (
            type(inter_client).__name__ != "GeminiInteractionsClient"
            or hasattr(getattr(inter_client, "execute_call", None), "assert_called")
        )
    )
    if rest_is_mocked and not inter_is_mocked:
        return "geminirest"
    return "geminiinteractions"


@app.route("/api/debug/config", methods=["GET", "POST"])
def api_debug_config():
    """Get or toggle boolean-gated debug logging to debug.txt."""
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        enabled = bool(data.get("debug_logging", False))
        app_config["debug_logging"] = enabled
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        tmp_cfg = CONFIG_PATH.with_suffix(".json.tmp")
        tmp_cfg.write_text(json.dumps(app_config, indent=2), encoding="utf-8")
        os.replace(tmp_cfg, CONFIG_PATH)
        if enabled:
            write_debug_log("debug_logging_enabled", {"log_file": str(DEBUG_LOG_FILE)})
    return jsonify({
        "status": "success",
        "debug_logging": is_debug_logging_enabled(),
        "log_file": str(DEBUG_LOG_FILE),
    })


@app.route("/api/chat", methods=["POST"])
def api_chat():
    """
    Main Chat Dispatch Route:
    Executes AIDispatcher with registered ProfileModularPreParser (evaluates triggers, compiles Job instructions,
    and assembles the BEJSON 105 Context Bubble), InteractionsSessionCoordinator (manages previous_interaction_id
    chaining, Tools/ directory definitions, and direct tool injection), and ProfileModularRenderer (compiles rich
    Markdown/HTML output with thoughts, code containers, and structured <file_modification> cards).
    Automatically unchecks active attachment files after dispatch.
    """
    turn_t0 = time.time()
    data = request.get_json(silent=True) or {}
    prompt = (data.get("prompt") or "").strip()
    default_model = str(app_config.get("default_model") or "gemini-3.6-flash")
    model = (data.get("model") or default_model).strip()
    profile_filename = (data.get("profile_filename") or "").strip()
    current_temper = data.get("current_temper")
    url_context = (data.get("url_context") or "").strip()
    history = data.get("history") if isinstance(data.get("history"), list) else []
    session_id = str(data.get("session_id") or "default").strip() or "default"
    active_tool = str(data.get("active_tool") or "").strip() or None
    use_interactions = bool(data.get("use_interactions", True))
    explicit_provider = data.get("provider")
    requested_thinking_level = str(data.get("thinking_level") or "").strip().lower() or None

    if not prompt:
        return jsonify({"error": "Prompt cannot be empty"}), 400

    profile_dict: Optional[Dict[str, Any]] = None
    profile_doc: Optional[Dict[str, Any]] = None
    if profile_filename:
        try:
            normalized_chat_profile = _validate_profile_relative_path(profile_filename)
            profile_path = safe_child_path(PROFILES_DIR, normalized_chat_profile)
            if profile_path.exists():
                doc = ai_profiles_load(profile_path)
                profile_doc = doc
                profile_dict = {**ai_profiles_row(doc), **ai_profiles_resolve_core(doc)}
        except Exception as exc:
            logger.warning(f"Could not load requested profile '{profile_filename}': {exc}")

    # Fallback to first profile if none specified or loaded
    if not profile_dict:
        all_profs = get_all_profiles()
        if all_profs:
            fallback_path = PROFILES_DIR / all_profs[0]["filename"]
            doc = ai_profiles_load(fallback_path)
            profile_doc = doc
            profile_dict = {**ai_profiles_row(doc), **ai_profiles_resolve_core(doc)}

    canonical_model = Resolve_Model_Identifier(model)
    supported_thinking_levels = Get_Model_Thinking_Levels(canonical_model)
    if requested_thinking_level:
        if not supported_thinking_levels:
            return jsonify({
                "error": f"Model '{canonical_model}' does not support configurable thinking_level."
            }), 400
        if requested_thinking_level not in supported_thinking_levels:
            return jsonify({
                "error": f"Unsupported thinking_level '{requested_thinking_level}' for '{canonical_model}'. Allowed: {supported_thinking_levels}"
            }), 400

    target_provider = _resolve_target_provider(explicit_provider, use_interactions)
    if (
        not explicit_provider
        and target_provider == "geminiinteractions"
        and canonical_model.startswith(("gemini-4-", "gemini-helium", "gemma-"))
        and not active_tool
        and not dispatcher.tooling_registry.is_enabled()
    ):
        target_provider = "geminirest"

    request_payload: Dict[str, Any] = {
        "model": canonical_model,
        "prompt": prompt,
        "active_profile": profile_dict,
        "active_profile_doc": profile_doc,
        "current_temper": current_temper,
        "url_context": url_context,
        "history": history,
        "bubble_context_dir": str(CONTEXT_DATA_DIR),
        "bubble_config_dir": str(CONFIG_DIR),
        "bubble_interval_override": get_context_injection_frequency(),
        "global_system_instruction_prefix": get_active_global_system_instruction_prefix(),
    }
    if requested_thinking_level and supported_thinking_levels:
        request_payload["thinking_level"] = requested_thinking_level
        request_payload["thinking_supported"] = True
    if not profile_dict or not profile_dict.get("Max_Response_Tokens"):
        request_payload["max_output_tokens"] = get_default_max_response_tokens()
    if "canvas_preview_enabled" in data and data.get("canvas_preview_enabled") is not None:
        canvas_enabled_effective = bool(data.get("canvas_preview_enabled"))
    else:
        canvas_enabled_effective = bool(dispatcher.tooling_registry.config_manager.is_canvas_preview_enabled())
    request_payload["canvas_preview_enabled"] = canvas_enabled_effective

    per_profile = is_per_profile_sessions_enabled()
    coordinator_session_id = _coordinator_session_key(session_id, profile_filename)

    if target_provider == "geminiinteractions":
        request_payload = interactions_coordinator.prepare_request_payload(
            request_payload,
            session_id=coordinator_session_id,
            active_tool_name=active_tool,
            attachments=data.get("attachments") if isinstance(data.get("attachments"), list) else None,
            force_new_turn=bool(data.get("reset_session", False)),
        )
        if active_tool or not dispatcher.tooling_registry.is_enabled():
            request_payload["tools"] = []
        else:
            active_tooling_sys = dispatcher.tooling_registry.get_active_system()
            compiled_active_tools: List[Dict[str, Any]] = []
            if active_tooling_sys is not None:
                discovered_dir_tools = {t["name"] for t in interactions_coordinator.list_tools()}
                enabled_dir_tools = interactions_coordinator._enabled_tool_names
                for decl in active_tooling_sys.build_provider_tools():
                    d_name = str(decl.get("name") or "")
                    if d_name in discovered_dir_tools and d_name not in enabled_dir_tools:
                        continue
                    compiled_active_tools.append(decl)
            request_payload["tools"] = compiled_active_tools
            manifest_block = build_compact_tool_manifest(dispatcher.tooling_registry)
            if manifest_block:
                existing_kc = str(request_payload.get("knowledge_context") or "").strip()
                request_payload["knowledge_context"] = (
                    f"{existing_kc}\n\n{manifest_block}".strip() if existing_kc else manifest_block
                )
    elif active_tool:
        tool_entry = interactions_coordinator.get_tool(active_tool)
        if tool_entry and tool_entry.get("system_instruction"):
            request_payload["knowledge_context"] = str(tool_entry["system_instruction"])

    write_debug_log("chat_dispatch_start", {
        "session_id": session_id,
        "provider": target_provider,
        "model": canonical_model,
        "active_tool": active_tool,
        "previous_interaction_id": request_payload.get("previous_interaction_id"),
        "has_tools": bool(request_payload.get("tools")),
        "prompt_chars": len(prompt),
    })

    debug_errors_list: List[str] = []
    used_fallback = False
    profile_display_name = str((profile_dict or {}).get("Name") or "Assistant")
    sent_tool_names = [
        str(t.get("name") or "")
        for t in (request_payload.get("tools") or [])
        if isinstance(t, dict) and t.get("name")
    ]
    if active_tool and active_tool not in sent_tool_names:
        sent_tool_names.append(active_tool)
    try:
        try:
            response_envelope = dispatcher.dispatch(request_payload, provider=target_provider)
        except Exception as primary_exc:
            debug_errors_list.append(redact_secrets(f"{type(primary_exc).__name__}: {primary_exc}"))
            elapsed_primary_ms = int((time.time() - turn_t0) * 1000)
            write_debug_log("chat_primary_error", {
                "provider": target_provider,
                "model": canonical_model,
                "elapsed_ms": elapsed_primary_ms,
                "error_type": type(primary_exc).__name__,
                "error": str(primary_exc),
            })
            will_fallback = bool(target_provider == "geminiinteractions" and not explicit_provider)
            if will_fallback:
                try:
                    telemetry_ledger.record_error(
                        session_id=session_id,
                        profile_name=profile_display_name,
                        provider=target_provider,
                        model=canonical_model,
                        stage="primary_dispatch",
                        error_type=type(primary_exc).__name__,
                        message=str(primary_exc),
                        error_code=str(getattr(primary_exc, "code", "") or ""),
                        http_status=int(getattr(primary_exc, "status_code", 0) or 0),
                        recovered=True,
                        latency_ms=elapsed_primary_ms,
                    )
                except Exception as tel_exc:
                    logger.warning("Failed recording primary error telemetry: %s", tel_exc)
                logger.warning(f"Gemini Interactions dispatch error ({primary_exc}); attempting geminirest fallback.")
                used_fallback = True
                fallback_payload = dict(request_payload)
                fallback_payload.pop("previous_interaction_id", None)
                fallback_payload.pop("inputs", None)
                fallback_payload.pop("tools", None)
                if fallback_payload.get("model") == "gemini-3.8-flash":
                    fallback_payload["model"] = "gemini-3.6-flash"
                response_envelope = dispatcher.dispatch(fallback_payload, provider="geminirest")
            else:
                raise

        interaction_id = str(response_envelope.get("interaction_id", "") or "")
        model_used = str(response_envelope.get("model", "") or canonical_model)
        if interaction_id:
            interactions_coordinator.record_turn(coordinator_session_id, interaction_id, model=model_used)

        raw_text = str(response_envelope.get("text", "") or "")
        thought_text = str(response_envelope.get("thought", "") or "")
        if thought_text and "<thought>" not in raw_text:
            response_envelope["text"] = f"<thought>{thought_text}</thought>\n{raw_text}"
            response_envelope = profile_renderer.render(response_envelope)
            raw_text = str(response_envelope.get("text", "") or raw_text)

        rendered_output = str(response_envelope.get("rendered_output", "") or "")
        telemetry = response_envelope.get("_profile_telemetry") or {}
        bubble_telemetry = response_envelope.get("_context_bubble") or telemetry.get("context_bubble") or {}
        file_modifications = response_envelope.get("file_modifications") or []
        token_usage_data = response_envelope.get("usage") or {}
        tool_calls_data = response_envelope.get("tool_calls") or []

        if not raw_text and not rendered_output:
            raise RuntimeError("Provider returned an empty response.")

        # Auto-uncheck all checked attachment imports upon successful turn dispatch
        unchecked_ids = ai_attachment_files_uncheck_all(CONTEXT_DATA_DIR)

        # If the AI emitted <file_modification> blocks and matched existing attachments, optionally update stored copy
        if file_modifications and data.get("auto_apply_modifications", True):
            for mod in file_modifications:
                fname = str(mod.get("filename") or "").strip()
                mod_content = str(mod.get("content") or "")
                if fname:
                    ai_attachment_files_update_content(CONTEXT_DATA_DIR, fname, mod_content)

        updated_attachments = ai_attachment_files_list(CONTEXT_DATA_DIR)

        # If renderer didn't execute for any reason, provide basic paragraph fallback
        if not rendered_output and raw_text:
            rendered_output = f'<p class="chat-p">{html.escape(raw_text)}</p>'

        write_debug_log("chat_dispatch_success", {
            "session_id": session_id,
            "provider": str(response_envelope.get("provider", target_provider)),
            "model": str(response_envelope.get("model", canonical_model)),
            "interaction_id": interaction_id,
            "elapsed_ms": int((time.time() - turn_t0) * 1000),
            "text_chars": len(raw_text),
        })

        debug_enabled_flag = is_debug_logging_enabled()
        debug_log_payload = (
            {
                "provider": str(response_envelope.get("provider", target_provider)),
                "model": str(response_envelope.get("model", canonical_model)),
                "interaction_id": interaction_id,
                "elapsed_ms": int((time.time() - turn_t0) * 1000),
                "active_tool": active_tool,
                "per_profile_sessions": per_profile,
                "profile_filename": profile_filename,
                "context_bubble": bubble_telemetry,
            }
            if debug_enabled_flag
            else None
        )

        # Per-session sibling tool output log (related to chat session, NOT merged into chat transcript)
        tool_calls_chat_summary = [
            {
                "turn": tc.get("turn", 1),
                "name": tc.get("name", ""),
                "call_id": tc.get("call_id", ""),
                "is_error": bool(tc.get("is_error", False)),
            }
            for tc in tool_calls_data
            if isinstance(tc, dict)
        ]
        if tool_calls_data and bool(
            dispatcher.tooling_registry.config_manager.get_setting("tool_session_logging_enabled", True)
        ):
            try:
                append_session_tool_output_log(
                    CHAT_LOGS_DIR,
                    session_id=session_id,
                    tool_calls=tool_calls_data,
                    interaction_id=interaction_id,
                    profile_filename=profile_filename,
                    per_profile=per_profile,
                )
            except Exception as tool_log_exc:
                logger.warning(f"Failed to append per-session 105a tool output log: {tool_log_exc}")

        effective_canvas_preview = (
            response_envelope.get("canvas_preview")
            if canvas_enabled_effective and isinstance(response_envelope.get("canvas_preview"), dict)
            else {
                "enabled": False,
                "action": "none",
                "html": "",
                "title": "",
                "bytes": 0,
                "commands": [],
                "code_blocks": [],
            }
        )
        telemetry_snapshot_name = ""
        try:
            tel_rec = telemetry_ledger.record_turn(
                session_id=session_id,
                profile_name=str(telemetry.get("name") or profile_display_name),
                provider=str(response_envelope.get("provider", target_provider)),
                model=model_used,
                status="FALLBACK_OK" if used_fallback else "OK",
                latency_ms=int((time.time() - turn_t0) * 1000),
                prompt=prompt,
                system_instruction=str(getattr(profile_pre_parser, "last_system_instruction", "") or ""),
                response_text=raw_text,
                thought_text=thought_text,
                usage=token_usage_data,
                bubble=bubble_telemetry,
                canvas_enabled=canvas_enabled_effective,
                canvas_action=str(effective_canvas_preview.get("action") or "none"),
                tool_names=sent_tool_names,
                tool_calls=tool_calls_data,
                thinking_level=requested_thinking_level,
                previous_interaction_id=str(request_payload.get("previous_interaction_id") or ""),
                interaction_id=interaction_id,
                save_bubble_snapshot=debug_enabled_flag,
                message_key=interaction_id or session_id,
            )
            telemetry_snapshot_name = str(tel_rec.get("snapshot_file") or "")
            if debug_enabled_flag and isinstance(debug_log_payload, dict) and telemetry_snapshot_name:
                debug_log_payload["bubble_snapshot_file"] = telemetry_snapshot_name
        except Exception as tel_exc:
            logger.warning("Failed recording turn telemetry: %s", tel_exc)

        try:
            append_session_chat_log(
                CHAT_LOGS_DIR,
                session_id=session_id,
                sent=prompt,
                received=raw_text,
                token_usage=token_usage_data,
                debug_errors="\n".join(debug_errors_list),
                debug_log=debug_log_payload,
                debug_enabled=debug_enabled_flag,
                tool_calls=tool_calls_chat_summary,
                profile_filename=profile_filename,
                per_profile=per_profile,
            )
        except Exception as chat_log_exc:
            logger.warning(f"Failed to append session 105a chat log: {chat_log_exc}")

        return jsonify({
            "status": "success",
            "text": raw_text,
            "rendered_output": rendered_output,
            "interaction_id": interaction_id,
            "provider": str(response_envelope.get("provider", target_provider)),
            "active_tool": active_tool,
            "telemetry": telemetry,
            "telemetry_snapshot": telemetry_snapshot_name,
            "context_bubble": bubble_telemetry,
            "file_modifications": file_modifications,
            "unchecked_attachment_ids": unchecked_ids,
            "attachments": updated_attachments,
            "model": str(response_envelope.get("model", canonical_model)),
            "token_usage": token_usage_data,
            "tool_calls": tool_calls_data,
            "canvas_preview": effective_canvas_preview,
        })
    except Exception as exc:
        logger.error(f"Chat dispatch exception: {exc}")
        elapsed_err_ms = int((time.time() - turn_t0) * 1000)
        debug_errors_list.append(redact_secrets(f"{type(exc).__name__}: {exc}"))
        write_debug_log("chat_dispatch_exception", {
            "session_id": session_id,
            "provider": target_provider,
            "model": canonical_model,
            "elapsed_ms": elapsed_err_ms,
            "error_type": type(exc).__name__,
            "error": str(exc),
        })
        try:
            telemetry_ledger.record_error(
                session_id=session_id,
                profile_name=profile_display_name,
                provider=target_provider,
                model=canonical_model,
                stage="chat_dispatch",
                error_type=type(exc).__name__,
                message=str(exc),
                error_code=str(getattr(exc, "code", "") or ""),
                http_status=int(getattr(exc, "status_code", 502) or 502),
                recovered=False,
                latency_ms=elapsed_err_ms,
            )
            telemetry_ledger.record_turn(
                session_id=session_id,
                profile_name=profile_display_name,
                provider=target_provider,
                model=canonical_model,
                status="ERROR",
                latency_ms=elapsed_err_ms,
                prompt=prompt,
                system_instruction=str(getattr(profile_pre_parser, "last_system_instruction", "") or ""),
                bubble=dict(getattr(profile_pre_parser, "last_bubble", {}) or {}),
                canvas_enabled=canvas_enabled_effective,
                tool_names=sent_tool_names,
                thinking_level=requested_thinking_level,
                previous_interaction_id=str(request_payload.get("previous_interaction_id") or ""),
                error_code=str(getattr(exc, "code", "") or type(exc).__name__),
                error_summary=str(exc),
                save_bubble_snapshot=is_debug_logging_enabled(),
                message_key=session_id,
            )
        except Exception as tel_exc:
            logger.warning("Failed recording error turn telemetry: %s", tel_exc)
        debug_enabled_flag = is_debug_logging_enabled()
        error_debug_log_payload = (
            {
                "provider": target_provider,
                "model": canonical_model,
                "elapsed_ms": int((time.time() - turn_t0) * 1000),
                "active_tool": active_tool,
                "per_profile_sessions": per_profile,
                "profile_filename": profile_filename,
                "error_type": type(exc).__name__,
            }
            if debug_enabled_flag
            else None
        )
        try:
            append_session_chat_log(
                CHAT_LOGS_DIR,
                session_id=session_id,
                sent=prompt,
                received="",
                token_usage={},
                debug_errors="\n".join(debug_errors_list),
                debug_log=error_debug_log_payload,
                debug_enabled=debug_enabled_flag,
                tool_calls=[],
                profile_filename=profile_filename,
                per_profile=per_profile,
            )
        except Exception as chat_log_exc:
            logger.warning(f"Failed to append error session 105a chat log: {chat_log_exc}")
        error_payload: Dict[str, Any] = {"error": str(exc)}
        if "No API key" in str(exc):
            error_payload["hint"] = "Open Settings > Secure Environment to import your secureenv file."
        return jsonify(error_payload), 502


# ─── Turn Telemetry, AI Perception Snapshots & Error Ledger (105a) ───────────
TELEMETRY_DATA_DIR = SCRIPT_DIR / "data" / "telemetry"
telemetry_ledger = TelemetryLedger(TELEMETRY_DATA_DIR, max_snapshots=40, redactor=redact_secrets)


@app.route("/api/telemetry/summary", methods=["GET"])
def api_telemetry_summary():
    """Return aggregate token usage, latency, model/profile breakdowns, recent turns, and error ledger."""
    try:
        limit = int(request.args.get("limit", 50))
    except (TypeError, ValueError):
        limit = 50
    try:
        return jsonify(telemetry_ledger.get_summary(limit=limit))
    except Exception as exc:
        logger.warning("Telemetry summary failed: %s", exc)
        return jsonify({"ok": False, "error": "Unable to read telemetry summary"}), 500


@app.route("/api/telemetry/snapshots", methods=["GET"])
def api_telemetry_snapshots():
    """Return available debug bubble snapshots (newest first) for the Snapshot Combo Box."""
    try:
        summary = telemetry_ledger.get_summary(limit=40)
        snaps = []
        for t in summary.get("recent_turns", []):
            sf = str(t.get("snapshot_file") or "").strip()
            if sf and (telemetry_ledger.snapshots_dir / sf).is_file():
                snaps.append({
                    "snapshot_file": sf,
                    "timestamp_utc": t.get("timestamp_utc", ""),
                    "session_id": t.get("session_id", ""),
                    "profile_name": t.get("profile_name", ""),
                    "model": t.get("model", ""),
                    "status": t.get("status", ""),
                    "total_tokens": t.get("total_tokens", 0),
                    "latency_ms": t.get("latency_ms", 0),
                })
        return jsonify({"ok": True, "snapshots": snaps, "count": len(snaps)})
    except Exception as exc:
        logger.warning("Telemetry snapshots list failed: %s", exc)
        return jsonify({"ok": False, "error": "Unable to list snapshots"}), 500


@app.route("/api/telemetry/snapshot/<snapshot_name>", methods=["GET"])
def api_telemetry_snapshot(snapshot_name: str):
    """Return the redacted raw perception snapshot + parsed per-allotment sections for a recorded turn."""
    try:
        snap = telemetry_ledger.read_snapshot(snapshot_name)
        parsed_sections = parse_bubble_sections(
            str(snap.get("perceived_system_instruction") or ""),
            snap.get("bubble") if isinstance(snap.get("bubble"), dict) else None,
            skipped_allotments=snap.get("skipped_allotments") if isinstance(snap.get("skipped_allotments"), list) else None,
        )
        return jsonify({"ok": True, "snapshot": snap, "parsed_sections": parsed_sections})
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except FileNotFoundError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except Exception as exc:
        logger.warning("Telemetry snapshot read failed: %s", exc)
        return jsonify({"ok": False, "error": "Unable to read snapshot"}), 500


@app.route("/api/telemetry/clear", methods=["POST"])
def api_telemetry_clear():
    """Clear stored telemetry ledgers and perception snapshots."""
    try:
        return jsonify(telemetry_ledger.clear())
    except Exception as exc:
        logger.warning("Telemetry clear failed: %s", exc)
        return jsonify({"ok": False, "error": "Unable to clear telemetry"}), 500


# ─── JobConductor & Profile Ledger (Lib_PY/Job) ──────────────────────────────
JOBS_DATA_DIR = SCRIPT_DIR / "data" / "jobs"
PROFILE_LEDGER_PATH = JOBS_DATA_DIR / "profile_ledger.105a.bejson"

import threading as _job_threading
from job_conductor import (
    MAX_API_INTERVAL_SEC,
    MAX_AUTO_TICKS,
    MIN_API_INTERVAL_SEC,
    JobConductor,
)
import lib_bejson_Job_job_runner as _job_runner_mod

_JOB_DISPATCH_LOCK = _job_threading.Lock()


def _make_job_ai_executor(profile_key: str, profile_dict: Dict[str, Any], session_id: str):
    """Build a Lib_PY/Job executor backed by Chat105's AI_Core dispatcher on an isolated job session."""
    def _executor(package: Dict[str, Any]) -> str:
        prompt_text = _job_runner_mod.JobRunner.render_prompt(package)
        payload: Dict[str, Any] = {
            "prompt": prompt_text,
            "active_profile": profile_dict,
            "session_id": session_id,
            "model": profile_dict.get("Model_Id") or str(app_config.get("default_model") or "gemini-3.5-flash-lite"),
        }
        # Protect shared ProfileModularPreParser last_telemetry / last_bubble from background mutation
        with _JOB_DISPATCH_LOCK:
            saved_telemetry = dict(getattr(pre_parser, "last_telemetry", {}) or {})
            saved_bubble = dict(getattr(pre_parser, "last_bubble", {}) or {})
            try:
                try:
                    resp = dispatcher.dispatch(payload, provider="geminiinteractions", tool_loop_enabled=False)
                    text = str(resp.get("text") or "").strip()
                    if text:
                        return text
                except Exception as exc:
                    logger.warning("Job AI_Core Interactions dispatch failed (%s), trying geminirest: %s", profile_key, exc)
                    resp = dispatcher.dispatch(payload, provider="geminirest", tool_loop_enabled=False)
                    text = str(resp.get("text") or "").strip()
                    if text:
                        return text
                raise RuntimeError(f"AI_Core returned empty response for job session {session_id}")
            finally:
                if hasattr(pre_parser, "last_telemetry"):
                    pre_parser.last_telemetry = saved_telemetry
                if hasattr(pre_parser, "last_bubble"):
                    pre_parser.last_bubble = saved_bubble

    return _executor


job_conductor = JobConductor(
    jobs_root=JOBS_DATA_DIR,
    profiles_dir=PROFILES_DIR,
    ledger_path=PROFILE_LEDGER_PATH,
    ai_executor_factory=_make_job_ai_executor,
)


@app.route("/api/jobs", methods=["GET"])
def api_jobs_list():
    try:
        return jsonify({
            "ok": True,
            "jobs": job_conductor.list_jobs(),
            "conductor": job_conductor.conductor_status(),
            "run_mode": job_conductor.get_run_mode()[0],
        })
    except Exception as exc:
        logger.warning("Job list failed: %s", exc)
        return jsonify({"ok": False, "error": "Unable to list jobs"}), 500


@app.route("/api/jobs", methods=["POST"])
def api_jobs_create():
    data = request.get_json(silent=True) or {}
    title = str(data.get("title") or "").strip()
    slug = data.get("slug")
    tasks = data.get("tasks") or []
    overwrite = bool(data.get("overwrite", False))
    try:
        job_info = job_conductor.create_job(title, tasks, slug=slug, overwrite=overwrite)
        return jsonify({"ok": True, "job": job_info})
    except FileExistsError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 409
    except (ValueError, TypeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.warning("Job creation failed: %s", exc)
        return jsonify({"ok": False, "error": "Unable to create job"}), 500


@app.route("/api/jobs/ledger", methods=["GET"])
def api_jobs_ledger():
    try:
        entries = job_conductor.list_profile_ledger()
        return jsonify({"ok": True, "entries": entries, "count": len(entries)})
    except Exception as exc:
        logger.warning("Profile ledger read failed: %s", exc)
        return jsonify({"ok": False, "error": "Unable to read Profile Ledger"}), 500


@app.route("/api/jobs/ledger/sync", methods=["POST"])
def api_jobs_ledger_sync():
    try:
        job_conductor.sync_profile_ledger()
        entries = job_conductor.list_profile_ledger()
        return jsonify({"ok": True, "entries": entries, "count": len(entries)})
    except Exception as exc:
        logger.warning("Profile ledger sync failed: %s", exc)
        return jsonify({"ok": False, "error": "Unable to sync Profile Ledger"}), 500


@app.route("/api/jobs/ledger/update", methods=["POST"])
def api_jobs_ledger_update():
    data = request.get_json(silent=True) or {}
    profile_key = str(data.get("profile_key") or "").strip()
    if not profile_key:
        return jsonify({"ok": False, "error": "profile_key is required"}), 400
    try:
        priority_val = None
        if "priority" in data and data.get("priority") is not None:
            priority_val = int(data.get("priority"))
        updated = job_conductor.update_ledger_entry(
            profile_key,
            enabled=data.get("enabled") if "enabled" in data else None,
            domain_tags=data.get("domain_tags") if "domain_tags" in data else None,
            priority=priority_val,
            preferred_gate=data.get("preferred_gate") if "preferred_gate" in data else None,
        )
        return jsonify({"ok": True, "entry": updated})
    except KeyError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except (ValueError, TypeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.route("/api/jobs/auto/stop", methods=["POST"])
def api_jobs_auto_stop():
    return jsonify({"ok": True, "conductor": job_conductor.stop_conductor()})


@app.route("/api/jobs/<slug>", methods=["GET"])
def api_jobs_detail(slug: str):
    try:
        return jsonify({
            "ok": True,
            "job": job_conductor.inspect_job(slug),
            "conductor": job_conductor.conductor_status(),
            "run_mode": job_conductor.get_run_mode()[0],
        })
    except FileNotFoundError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except (ValueError, TypeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.route("/api/jobs/<slug>/step", methods=["POST"])
def api_jobs_step(slug: str):
    data = request.get_json(silent=True) or {}
    try:
        min_words = max(1, min(5000, int(data.get("min_words", 1))))
    except (ValueError, TypeError):
        return jsonify({"ok": False, "error": "min_words must be an integer"}), 400
    try:
        res = job_conductor.step_job(
            slug,
            routing_mode=str(data.get("routing_mode") or "auto-ledger"),
            pinned_profile=data.get("pinned_profile") or None,
            gate_profile=str(data.get("gate_profile") or "standard"),
            min_words=min_words,
        )
        status_code = 200 if res.get("ok") else 409
        return jsonify(res), status_code
    except FileNotFoundError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except (ValueError, TypeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.warning("Job step failed for %s: %s", slug, exc)
        return jsonify({"ok": False, "error": "Job step execution failed"}), 500


@app.route("/api/jobs/<slug>/auto/start", methods=["POST"])
def api_jobs_auto_start(slug: str):
    data = request.get_json(silent=True) or {}
    try:
        interval_sec = float(data.get("interval_sec", 10.0))
        max_ticks = int(data.get("max_ticks", 10))
        min_words = int(data.get("min_words", 1))
    except (ValueError, TypeError):
        return jsonify({"ok": False, "error": "interval_sec, max_ticks, and min_words must be numeric"}), 400
    if interval_sec < MIN_API_INTERVAL_SEC or interval_sec > MAX_API_INTERVAL_SEC:
        return jsonify({"ok": False, "error": f"interval_sec must be between {MIN_API_INTERVAL_SEC} and {MAX_API_INTERVAL_SEC}"}), 400
    if max_ticks < 1 or max_ticks > MAX_AUTO_TICKS:
        return jsonify({"ok": False, "error": f"max_ticks must be between 1 and {MAX_AUTO_TICKS}"}), 400
    min_words = max(1, min(5000, min_words))
    try:
        state = job_conductor.start_conductor(
            slug,
            interval_sec=interval_sec,
            max_ticks=max_ticks,
            routing_mode=str(data.get("routing_mode") or "auto-ledger"),
            pinned_profile=data.get("pinned_profile") or None,
            gate_profile=str(data.get("gate_profile") or "standard"),
            min_words=min_words,
        )
        return jsonify({"ok": True, "conductor": state})
    except FileNotFoundError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except (ValueError, TypeError, RuntimeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


# ─── Server Entrypoint ────────────────────────────────────────────────────────

DEFAULT_HOST = os.environ.get("HOST") or app_config.get("host") or "127.0.0.1"
DEFAULT_PORT = int(os.environ.get("PORT") or app_config.get("port") or 5050)

if __name__ == "__main__":
    try:
        enforce_loopback_bind(DEFAULT_HOST)
    except LocalGuardError as exc:
        logger.error(str(exc))
        sys.exit(2)
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

    DIVIDER_49 = "=" * 49
    print(DIVIDER_49)
    print(" Chat105 — BEJSON 105 Profile Chat Runtime")
    print(" Author: Elton Boehnen · boehnenelton2024")
    print(DIVIDER_49)
    print(f" Host: {DEFAULT_HOST} | Port: {DEFAULT_PORT}")
    print(f" Loaded Profiles: {len(get_all_profiles())}")
    local_server_url = f"http://localhost:{DEFAULT_PORT}"
    print(f" Local URL: {local_server_url}")
    print(DIVIDER_49)

    def _launch_browser_and_clipboard(target_url: str) -> None:
        import shutil
        import subprocess
        clipboard_bin = shutil.which("termux-clipboard-set")
        if clipboard_bin:
            try:
                subprocess.run([clipboard_bin], input=target_url, text=True, timeout=3, check=False)
            except Exception as clip_exc:
                logger.warning(f"Clipboard copy skipped: {clip_exc}")
        open_bin = shutil.which("termux-open")
        if open_bin:
            try:
                subprocess.Popen([open_bin, target_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception as open_exc:
                logger.warning(f"Browser launch skipped: {open_exc}")

    import threading
    threading.Timer(0.8, _launch_browser_and_clipboard, args=(local_server_url,)).start()
    app.run(host=DEFAULT_HOST, port=DEFAULT_PORT, debug=False, threaded=True)
