"""
Application:     app.py
Project:         TestChat105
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
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from flask import Flask, jsonify, render_template, request

# ─── Script-Relative Portability & Library Resolution ─────────────────────────
SCRIPT_DIR = Path(__file__).resolve().parent
LIB_DIR = SCRIPT_DIR / "lib"
PROFILES_DIR = SCRIPT_DIR / "profiles"
CONFIG_DIR = SCRIPT_DIR / "config"
CONFIG_PATH = CONFIG_DIR / "config.json"

for p in (LIB_DIR, LIB_DIR / "Core", LIB_DIR / "AI_Core", LIB_DIR / "AI_Extensions"):
    if p.exists() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

# ─── Setup Logging ────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] [%(name)s]: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("TestChat105_Server")

# ─── Imports from 105 AI_Core & AI_Extensions ─────────────────────────────────
from lib_bejson_AI_Core_dispatcher import AIDispatcher
from lib_bejson_AI_Core_env_vault import AIEnvVault
from lib_bejson_AI_Core_jit_key_handler import JITKeyHandler
from lib_bejson_AI_Core_models import List_Active_Gemini_Models, Resolve_Model_Identifier
from lib_bejson_AI_Core_profiles import (
    ai_profiles_create,
    ai_profiles_load,
    ai_profiles_row,
    ai_profiles_save,
    ai_profiles_validate,
)
from chat_profile_bridge import ProfileModularPreParser, ProfileModularRenderer

# ─── Initialize Flask & Core Engine ───────────────────────────────────────────
app = Flask(__name__, template_folder=str(SCRIPT_DIR / "templates"))

# Load App Config
app_config: Dict[str, Any] = {}
if CONFIG_PATH.exists():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            app_config = json.load(f)
    except Exception as exc:
        logger.warning(f"Failed to read config.json: {exc}")

# Initialize Dispatcher with JIT Key Handler and Pre/Post Pipelines
key_handler = JITKeyHandler()
dispatcher = AIDispatcher(key_handler=key_handler, auto_register_defaults=True)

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
    "AI_Core 105 Dispatcher initialized with ProfileModularPreParser & ProfileModularRenderer."
)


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
                "job": row.get("Job", "Chat"),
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
    return jsonify({"models": models, "count": len(models)})


@app.route("/api/profiles", methods=["GET"])
def api_profiles():
    """Return list of available BEJSON 105 profiles."""
    profiles = get_all_profiles()
    return jsonify({"profiles": profiles, "count": len(profiles)})


@app.route("/api/profile/<path:filename>", methods=["GET"])
def api_get_profile(filename: str):
    """Return full profile fields for the requested 105 profile document."""
    if ".." in filename or "/" in filename:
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
        return jsonify({"error": str(exc)}), 500


@app.route("/api/profile/save", methods=["POST"])
def api_save_profile():
    """Create or update a BEJSON 105 profile document atomically."""
    data = request.get_json(silent=True) or {}
    name = (data.get("Name") or "").strip()
    if not name:
        return jsonify({"error": "Profile 'Name' is required"}), 400

    filename = data.get("filename") or f"{name.lower().replace(' ', '_')}.105.bejson"
    if not filename.endswith(".105.bejson"):
        filename = f"{filename}.105.bejson"

    if ".." in filename or "/" in filename:
        return jsonify({"error": "Invalid filename"}), 400

    archetype = (data.get("Archetype") or "Custom").strip()
    persona = (data.get("Persona") or "").strip()
    instruction = (data.get("System_Instruction") or "").strip()

    kwargs = {
        "Job": data.get("Job") or "Chat",
        "Avatar_Data": data.get("Avatar_Data") or "🤖",
        "Avatar_Type": "Emoji",
        "Stability": int(data.get("Stability") or 2),
        "Starting_Temper": int(data.get("Starting_Temper") or 0),
        "Irritations": data.get("Irritations") or [],
        "Pleasures": data.get("Pleasures") or [],
        "Creativity": float(data.get("Creativity") or 0.7),
        "Max_Response_Tokens": int(data.get("Max_Response_Tokens") or 16384),
    }

    try:
        new_doc = ai_profiles_create(
            name=name,
            archetype=archetype,
            persona=persona,
            instruction=instruction,
            v2=True,
            **kwargs,
        )

        if not ai_profiles_validate(new_doc):
            return jsonify({"error": "Constructed profile failed 105 schema validation"}), 400

        target_path = PROFILES_DIR / filename
        ai_profiles_save(new_doc, target_path)
        logger.info(f"Saved BEJSON 105 profile to {target_path}")
        return jsonify({"status": "success", "filename": filename})
    except Exception as exc:
        logger.error(f"Failed to save profile '{filename}': {exc}")
        return jsonify({"error": str(exc)}), 500


@app.route("/api/fetch_url", methods=["POST"])
def api_fetch_url():
    """Scrape and extract clean text context from external web page."""
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    if not url or not (url.startswith("http://") or url.startswith("https://")):
        return jsonify({"error": "Valid http/https URL is required"}), 400

    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) TestChat105/1.0"
            },
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            content_type = resp.headers.get("Content-Type", "")
            raw_data = resp.read(250000)  # Cap at 250 KB
            text = raw_data.decode("utf-8", errors="replace")

            # Strip scripts, styles, and tags
            text = re.sub(r"<script.*?</script>", " ", text, flags=re.DOTALL | re.IGNORECASE)
            text = re.sub(r"<style.*?</style>", " ", text, flags=re.DOTALL | re.IGNORECASE)
            text = re.sub(r"<[^>]+>", " ", text)
            text = html.unescape(text)
            text = re.sub(r"\s+", " ", text).strip()

            preview = text[:8000]  # Cap context text
            return jsonify({"status": "success", "text": preview, "length": len(preview)})
    except Exception as exc:
        logger.error(f"URL fetch error for '{url}': {exc}")
        return jsonify({"error": str(exc)}), 502


@app.route("/api/chat", methods=["POST"])
def api_chat():
    """
    Main Chat Dispatch Route:
    Executes AIDispatcher with registered ProfileModularPreParser (evaluates triggers & compiles Job instructions)
    and ProfileModularRenderer (compiles rich Markdown/HTML output with thoughts and code containers).
    """
    data = request.get_json(silent=True) or {}
    prompt = (data.get("prompt") or "").strip()
    model = (data.get("model") or "gemini-flash-latest").strip()
    profile_filename = (data.get("profile_filename") or "").strip()
    current_temper = data.get("current_temper")
    url_context = (data.get("url_context") or "").strip()

    if not prompt:
        return jsonify({"error": "Prompt cannot be empty"}), 400

    profile_dict: Optional[Dict[str, Any]] = None
    if profile_filename:
        profile_path = PROFILES_DIR / profile_filename
        if profile_path.exists():
            try:
                doc = ai_profiles_load(profile_path)
                profile_dict = ai_profiles_row(doc)
            except Exception as exc:
                logger.warning(f"Could not load requested profile '{profile_filename}': {exc}")

    # Fallback to first profile if none specified or loaded
    if not profile_dict:
        all_profs = get_all_profiles()
        if all_profs:
            fallback_path = PROFILES_DIR / all_profs[0]["filename"]
            doc = ai_profiles_load(fallback_path)
            profile_dict = ai_profiles_row(doc)

    canonical_model = Resolve_Model_Identifier(model)

    request_payload: Dict[str, Any] = {
        "model": canonical_model,
        "prompt": prompt,
        "active_profile": profile_dict,
        "current_temper": current_temper,
        "url_context": url_context,
    }

    try:
        # Dispatch through AI_Core pipeline
        response_envelope = dispatcher.dispatch(request_payload)

        raw_text = str(response_envelope.get("text", "") or "")
        rendered_output = str(response_envelope.get("rendered_output", "") or "")
        telemetry = response_envelope.get("_profile_telemetry") or {}

        # If renderer didn't execute for any reason, provide basic paragraph fallback
        if not rendered_output and raw_text:
            rendered_output = f'<p class="chat-p">{html.escape(raw_text)}</p>'

        return jsonify({
            "status": "success",
            "text": raw_text,
            "rendered_output": rendered_output,
            "telemetry": telemetry,
            "model": canonical_model,
        })
    except Exception as exc:
        logger.error(f"Chat dispatch exception: {exc}")
        return jsonify({"error": str(exc)}), 502


# ─── Server Entrypoint ────────────────────────────────────────────────────────
DEFAULT_HOST = os.environ.get("HOST") or app_config.get("host") or "127.0.0.1"
DEFAULT_PORT = int(os.environ.get("PORT") or app_config.get("port") or 5050)

if __name__ == "__main__":
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

    DIVIDER_49 = "=" * 49
    print(DIVIDER_49)
    print(" TestChat105 — BEJSON 105 Profile Chat Runtime")
    print(" Author: Elton Boehnen · boehnenelton2024")
    print(DIVIDER_49)
    print(f" Host: {DEFAULT_HOST} | Port: {DEFAULT_PORT}")
    print(f" Loaded Profiles: {len(get_all_profiles())}")
    print(f" Local URL: http://localhost:{DEFAULT_PORT}")
    print(DIVIDER_49)
    app.run(host=DEFAULT_HOST, port=DEFAULT_PORT, debug=False, threaded=True)
