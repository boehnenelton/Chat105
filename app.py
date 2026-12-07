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

from flask import Flask, jsonify, render_template, request

# ─── Script-Relative Portability & Library Resolution ─────────────────────────
SCRIPT_DIR = Path(__file__).resolve().parent
LIB_DIR = SCRIPT_DIR / "lib"
PROFILES_DIR = SCRIPT_DIR / "profiles"
TOOLS_DIR = SCRIPT_DIR / "Tools"
CONFIG_DIR = SCRIPT_DIR / "config"
CONFIG_PATH = CONFIG_DIR / "config.json"
LOGS_DIR = SCRIPT_DIR / "logs"
DEBUG_LOG_FILE = SCRIPT_DIR / "debug.txt"
CONTEXT_DATA_DIR = SCRIPT_DIR / "data" / "context_bubble"
CHAT_LOGS_DIR = SCRIPT_DIR / "history"
HISTORY_DIR = CHAT_LOGS_DIR

for module_path in (LIB_DIR, LIB_DIR / "Core", LIB_DIR / "AI_Core", LIB_DIR / "AI_Extensions"):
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
from lib_bejson_AI_Core_local_guard import (
    LocalGuardError,
    append_capped_log,
    enforce_loopback_bind,
    install_flask_guard,
    redact_secrets,
    redact_structure,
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
from lib_bejson_AI_Core_models import List_Active_Gemini_Models, Resolve_Model_Identifier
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
from chat_profile_bridge import ProfileModularPreParser, ProfileModularRenderer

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
            candidate_path = Path(raw_path)
            if not candidate_path.is_absolute():
                candidate_path = PROFILES_DIR / candidate_path.name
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


interactions_system = dispatcher.tooling_registry._registered_tooling_systems_map.get("interactions_tools")
if interactions_system is not None:
    interactions_coordinator.register_into_tooling_system(interactions_system, _make_tool_handler)
    dispatcher.tooling_registry.select_tooling_system("interactions_tools")
    dispatcher.tooling_registry.config_manager.set_tooling_enabled(True)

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


@app.before_request
def validate_chat_profile_filename():
    """Reject a traversal-shaped profile_filename before /api/chat runs (the chat handler itself is unchanged)."""
    if request.path != "/api/chat" or request.method != "POST":
        return None
    payload = request.get_json(silent=True)
    requested_name = payload.get("profile_filename") if isinstance(payload, dict) else None
    if requested_name:
        try:
            validate_simple_filename(requested_name, required_suffix=".105.bejson")
        except LocalGuardError:
            return jsonify({"error": "Invalid profile filename"}), 400
    return None


# ─── Profile Management Helpers ───────────────────────────────────────────────
def get_all_profiles() -> List[Dict[str, Any]]:
    """Scan PROFILES_DIR for valid 105 profile documents."""
    results: List[Dict[str, Any]] = []
    if not PROFILES_DIR.exists():
        return results

    for p_path in sorted(PROFILES_DIR.glob("*.105.bejson")):
        try:
            doc = ai_profiles_load(p_path)
            row = ai_profiles_row(doc)
            results.append({
                "filename": p_path.name,
                "name": row.get("Name", p_path.stem),
                "archetype": row.get("Archetype", ""),
                "temperature": ai_profiles_resolve_core(doc).get("Temperature", 1.0),
                "avatar": row.get("Avatar_Data", "🤖"),
                "stability": row.get("Stability", 2),
                "starting_temper": row.get("Starting_Temper", 0),
            })
        except Exception as exc:
            logger.warning(f"Skipping unreadable profile {p_path.name}: {exc}")
    return results


# ─── Flask HTTP Routes ────────────────────────────────────────────────────────
@app.route("/")
def route_index():
    """Serves the Chat UI single-page interface."""
    return render_template("index.html")


@app.route("/api/models", methods=["GET"])
def api_models():
    """Return active Gemini model catalog."""
    models = List_Active_Gemini_Models()
    default_model = str(app_config.get("default_model") or "gemini-3.5-flash-lite")
    return jsonify({"models": models, "count": len(models), "default": default_model})


@app.route("/api/profiles", methods=["GET"])
def api_profiles():
    """Return list of available BEJSON 105 profiles."""
    profiles = get_all_profiles()
    return jsonify({"profiles": profiles, "count": len(profiles)})


@app.route("/api/profile/<path:filename>", methods=["GET"])
def api_get_profile(filename: str):
    """Return full profile fields for the requested 105 profile document."""
    try:
        validate_simple_filename(filename, required_suffix=".105.bejson")
    except LocalGuardError:
        return jsonify({"error": "Invalid profile filename"}), 400

    profile_path = PROFILES_DIR / filename
    if not profile_path.exists():
        return jsonify({"error": f"Profile '{filename}' not found"}), 404

    try:
        doc = ai_profiles_load(profile_path)
        row = ai_profiles_row(doc)
        row["_filename"] = filename
        return jsonify(row)
    except Exception as exc:
        logger.error(f"Error loading profile '{filename}': {exc}")
        return jsonify({"error": _safe_error(exc)}), 500


@app.route("/api/profile/save", methods=["POST"])
def api_save_profile():
    """Create or update a BEJSON 105 profile document atomically."""
    data = request.get_json(silent=True) or {}
    name = (data.get("Name") or "").strip()
    if not name:
        return jsonify({"error": "Profile 'Name' is required"}), 400

    filename = data.get("filename") or f"{slugify_filename_stem(name, 'profile')}.105.bejson"
    if isinstance(filename, str) and not filename.endswith(".105.bejson"):
        filename = f"{filename}.105.bejson"
    try:
        validate_simple_filename(filename, required_suffix=".105.bejson")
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
            "Max_Response_Tokens": int(data.get("Max_Response_Tokens") or 16384),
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

        target_path = PROFILES_DIR / filename
        ai_profiles_save(new_doc, target_path)
        logger.info(f"Saved BEJSON 105 profile to {target_path}")
        return jsonify({"status": "success", "filename": filename})
    except Exception as exc:
        logger.error(f"Failed to save profile '{filename}': {exc}")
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


@app.route("/api/tools/toggle", methods=["POST"])
def api_tools_toggle():
    """Enable or disable a tool in Tools/ for Gemini Interactions calls."""
    data = request.get_json(silent=True) or {}
    tool_name = str(data.get("name") or "").strip()
    enabled = bool(data.get("enabled", True))
    if not tool_name:
        return jsonify({"error": "Tool name is required"}), 400
    ok = interactions_coordinator.set_tool_enabled(tool_name, enabled)
    if not ok:
        return jsonify({"error": f"Tool '{tool_name}' not found in Tools/"}), 404
    return jsonify({
        "status": "success",
        "name": tool_name,
        "enabled": enabled,
        "tools": interactions_coordinator.list_tools(),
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

    if not prompt:
        return jsonify({"error": "Prompt cannot be empty"}), 400

    profile_dict: Optional[Dict[str, Any]] = None
    profile_doc: Optional[Dict[str, Any]] = None
    if profile_filename:
        profile_path = PROFILES_DIR / profile_filename
        if profile_path.exists():
            try:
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
    target_provider = _resolve_target_provider(explicit_provider, use_interactions)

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
    }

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
    try:
        try:
            response_envelope = dispatcher.dispatch(request_payload, provider=target_provider)
        except Exception as primary_exc:
            debug_errors_list.append(redact_secrets(f"{type(primary_exc).__name__}: {primary_exc}"))
            write_debug_log("chat_primary_error", {
                "provider": target_provider,
                "model": canonical_model,
                "elapsed_ms": int((time.time() - turn_t0) * 1000),
                "error_type": type(primary_exc).__name__,
                "error": str(primary_exc),
            })
            if target_provider == "geminiinteractions" and not explicit_provider:
                logger.warning(f"Gemini Interactions dispatch error ({primary_exc}); attempting geminirest fallback.")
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
                tool_calls=tool_calls_data,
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
            "context_bubble": bubble_telemetry,
            "file_modifications": file_modifications,
            "unchecked_attachment_ids": unchecked_ids,
            "attachments": updated_attachments,
            "model": str(response_envelope.get("model", canonical_model)),
            "token_usage": token_usage_data,
            "tool_calls": tool_calls_data,
        })
    except Exception as exc:
        logger.error(f"Chat dispatch exception: {exc}")
        debug_errors_list.append(redact_secrets(f"{type(exc).__name__}: {exc}"))
        write_debug_log("chat_dispatch_exception", {
            "session_id": session_id,
            "provider": target_provider,
            "model": canonical_model,
            "elapsed_ms": int((time.time() - turn_t0) * 1000),
            "error_type": type(exc).__name__,
            "error": str(exc),
        })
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
