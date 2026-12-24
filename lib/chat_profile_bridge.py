"""
Library:         chat_profile_bridge.py
Family:          Chat105
Module Purpose:  Modular Pre-Parser and Renderer Bridge connecting BEJSON 105 Profiles to AI_Core Dispatcher
Architecture:    BEJSON 105 Modular Architecture (Pre-Parse & Post-Process Rendering)
Version:         1.0.0
Release_Version: 320
Date Created:    2026-11-18
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
License:         PolyForm-Noncommercial-1.0.0
"""
from __future__ import annotations

import html
import logging
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_CURRENT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _CURRENT_DIR.parent
_AI_CORE_DIR = _CURRENT_DIR / "AI_Core"
_AI_EXT_DIR = _CURRENT_DIR / "AI_Extensions"
_CORE_DIR = _CURRENT_DIR / "Core"

for p in (_CORE_DIR, _AI_CORE_DIR, _AI_EXT_DIR):
    if p.exists() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

from lib_bejson_AI_Core_context_bubble import (
    REFRESH_TURN,
    ai_bubble_prepare,
    ai_bubble_register_allotment,
)
from lib_bejson_AI_Core_parser_base import BaseModularParser
from lib_bejson_AI_Core_canvas_preview import (
    build_canvas_preview_context,
    strip_canvas_directives,
)
from lib_bejson_AI_Core_renderer_base import BaseRenderer
from lib_bejson_AI_Extensions_profile_compiler import ProfileCompiler2

logger = logging.getLogger("chat_profile_bridge")


def _build_canvas_preview_allotment(ctx: Any) -> str:
    """Return Web Preview Canvas instructions only when explicitly enabled via checkbox."""
    if not bool(getattr(ctx, "extras", {}).get("canvas_preview_enabled", False)):
        return ""
    return build_canvas_preview_context()


ai_bubble_register_allotment(
    "canvas_preview",
    _build_canvas_preview_allotment,
    label="Canvas Preview",
    rank=7,
    pct=5.0,
    refresh=REFRESH_TURN,
    directive="Web Preview Canvas live rendering instructions (active only when Canvas checkbox is enabled).",
)


class ProfileModularPreParser(BaseModularParser):
    """
    Tier 2 Modular Pre-Parser acting on inbound AI_Core request payloads.
    Evaluates dynamic affective temper delta from user prompt against active profile triggers,
    steps temper state bounded [0, 100], compiles supreme Job-contract system instructions,
    assembles the BEJSON 105 Context Bubble (Policy, Profile, Attachments, Silent Context,
    URL Context, and Session History), and configures provider parameters before dispatch.
    """

    parser_name: str = "profile_modular_pre_parser"

    def __init__(self, fallback_profile_dict: Optional[Dict[str, Any]] = None) -> None:
        self.active_profile_dict: Optional[Dict[str, Any]] = fallback_profile_dict
        self.session_temper_cache: Dict[str, int] = {}
        self.last_telemetry: Dict[str, Any] = {}
        self.last_bubble: Dict[str, Any] = {}
        self.last_system_instruction: str = ""

    def set_active_profile(self, profile_dict: Dict[str, Any]) -> None:
        self.active_profile_dict = profile_dict

    def parse_pre(self, incoming_request_payload_dict: Dict[str, Any]) -> Dict[str, Any]:
        """
        Transform inbound request payload:
        - Injects compiled system instruction from Profile 2.0 with affective state
        - Runs BEJSON 105 Context Bubble assembly when bubble_context_dir & bubble_config_dir are present
        - Updates model parameters (temperature, max_output_tokens)
        - Records profile & context bubble telemetry in request payload
        """
        global_system_prefix_text = str(
            incoming_request_payload_dict.get("global_system_instruction_prefix") or ""
        ).strip()

        profile = (
            incoming_request_payload_dict.get("active_profile")
            or incoming_request_payload_dict.get("profile")
            or self.active_profile_dict
        )

        if not profile or not isinstance(profile, dict):
            if global_system_prefix_text:
                existing_sys_instruction = str(
                    incoming_request_payload_dict.get("system_instruction") or ""
                ).strip()
                incoming_request_payload_dict["system_instruction"] = (
                    f"=== [GLOBAL SYSTEM INSTRUCTIONS] ===\n{global_system_prefix_text}\n\n{existing_sys_instruction}".strip()
                    if existing_sys_instruction
                    else global_system_prefix_text
                )
            return incoming_request_payload_dict

        # Extract user input to evaluate triggers
        user_prompt = ""
        if "prompt" in incoming_request_payload_dict:
            user_prompt = str(incoming_request_payload_dict["prompt"])
        elif "messages" in incoming_request_payload_dict:
            msgs = incoming_request_payload_dict.get("messages", [])
            for m in reversed(msgs):
                if isinstance(m, dict) and m.get("role") == "user":
                    user_prompt = str(m.get("content", ""))
                    break

        profile_name = str(profile.get("Name", "Default"))
        starting_temper = int(profile.get("Starting_Temper") or 0)
        stability = int(profile.get("Stability") or 2)
        irritations = profile.get("Irritations") or []
        pleasures = profile.get("Pleasures") or []

        # Determine current temper
        requested_temper = incoming_request_payload_dict.get("current_temper")
        if requested_temper is not None:
            try:
                current_temper = int(requested_temper)
            except (ValueError, TypeError):
                current_temper = self.session_temper_cache.get(profile_name, starting_temper)
        else:
            current_temper = self.session_temper_cache.get(profile_name, starting_temper)

        affective_disabled = profile.get("Persona_Depth_Enabled") is not True
        if affective_disabled:
            delta_t = 0
            new_temper = 0
            state_title, state_behavior = ("Standard", "Neutral demeanor, direct execution.")
        else:
            delta_t = ProfileCompiler2.evaluate_temper_delta(
                user_input=user_prompt,
                irritations=irritations,
                pleasures=pleasures,
                stability=stability,
            )
            new_temper = ProfileCompiler2.step_temper(current_temper, delta_t, starting_temper)
            state_title, state_behavior = ProfileCompiler2.get_temper_descriptor(new_temper)

        self.session_temper_cache[profile_name] = new_temper

        url_context = incoming_request_payload_dict.get("url_context") or ""
        knowledge_context = incoming_request_payload_dict.get("knowledge_context") or ""
        author_override = incoming_request_payload_dict.get("author_override")

        bubble_ctx_dir = incoming_request_payload_dict.get("bubble_context_dir")
        bubble_cfg_dir = incoming_request_payload_dict.get("bubble_config_dir")

        if bubble_ctx_dir and bubble_cfg_dir:
            # Compile profile instruction without duplicating URL context (URL context has its own bubble allotment)
            compiled_profile_instruction = ProfileCompiler2.compile_payload(
                profile=profile,
                current_temper=new_temper,
                knowledge_context=knowledge_context if knowledge_context else None,
                author_override=author_override if author_override else None,
            )
            canvas_enabled_flag = bool(incoming_request_payload_dict.get("canvas_preview_enabled", False))
            bubble_extras = {
                "profile_instruction": compiled_profile_instruction,
                "url_context": url_context,
                "attached_file_ids": incoming_request_payload_dict.get("attached_file_ids"),
                "history": incoming_request_payload_dict.get("history") or [],
                "canvas_preview_enabled": canvas_enabled_flag,
            }
            interval_override = incoming_request_payload_dict.get("bubble_interval_override")
            bubble_skip = () if canvas_enabled_flag else ("canvas_preview",)
            bubble_result = ai_bubble_prepare(
                context_dir=Path(bubble_ctx_dir),
                config_dir=Path(bubble_cfg_dir),
                user_msg=user_prompt,
                extras=bubble_extras,
                skip=bubble_skip,
                interval_override=interval_override,
            )
            bubble_text = str(bubble_result.get("text") or "").strip()
            incoming_request_payload_dict["system_instruction"] = (
                bubble_text if bubble_text else compiled_profile_instruction
            )
            self.last_bubble = {
                "turn": bubble_result.get("turn", 1),
                "turns_since_rebuild": bubble_result.get("turns_since_rebuild", 0),
                "turns_until_rebuild": bubble_result.get("turns_until_rebuild", 0),
                "rebuild_interval": bubble_result.get("rebuild_interval", 7),
                "rebuilt": bubble_result.get("rebuilt", False),
                "reason": bubble_result.get("reason", ""),
                "used_tokens": bubble_result.get("used_tokens", 0),
                "max_context_tokens": bubble_result.get("max_context_tokens", 16000),
                "allotments": bubble_result.get("allotments", []),
            }
            incoming_request_payload_dict["_context_bubble"] = self.last_bubble
        else:
            if url_context:
                knowledge_context = (
                    f"{knowledge_context}\n\n=== [INJECTED URL CONTEXT] ===\n{url_context}".strip()
                )
            compiled_sys_instruction = ProfileCompiler2.compile_payload(
                profile=profile,
                current_temper=new_temper,
                knowledge_context=knowledge_context if knowledge_context else None,
                author_override=author_override if author_override else None,
            )
            incoming_request_payload_dict["system_instruction"] = compiled_sys_instruction
            self.last_bubble = {}

        if global_system_prefix_text:
            assembled_sys_instruction = str(
                incoming_request_payload_dict.get("system_instruction") or ""
            ).strip()
            incoming_request_payload_dict["system_instruction"] = (
                f"=== [GLOBAL SYSTEM INSTRUCTIONS] ===\n{global_system_prefix_text}\n\n{assembled_sys_instruction}".strip()
                if assembled_sys_instruction
                else global_system_prefix_text
            )
        self.last_system_instruction = str(incoming_request_payload_dict.get("system_instruction") or "")

        # Parameter governance from Core v3 profile
        temperature = profile.get("Temperature")
        if temperature is not None and "temperature" not in incoming_request_payload_dict:
            try:
                incoming_request_payload_dict["temperature"] = float(temperature)
            except (ValueError, TypeError):
                pass
        if profile.get("Top_P") is not None and "top_p" not in incoming_request_payload_dict:
            try:
                incoming_request_payload_dict["top_p"] = float(profile["Top_P"])
            except (ValueError, TypeError):
                pass
        if profile.get("Top_K") is not None and "top_k" not in incoming_request_payload_dict:
            try:
                incoming_request_payload_dict["top_k"] = int(profile["Top_K"])
            except (ValueError, TypeError):
                pass
        if isinstance(profile.get("Stop_Sequences"), list) and profile["Stop_Sequences"] and "stop_sequences" not in incoming_request_payload_dict:
            incoming_request_payload_dict["stop_sequences"] = list(profile["Stop_Sequences"])
        if profile.get("Thinking_Supported") is not None and "thinking_supported" not in incoming_request_payload_dict:
            incoming_request_payload_dict["thinking_supported"] = bool(profile["Thinking_Supported"])
        if profile.get("Thinking_Level") is not None and "thinking_level" not in incoming_request_payload_dict:
            incoming_request_payload_dict["thinking_level"] = str(profile["Thinking_Level"])
        if profile.get("Include_Thoughts") is not None and "include_thoughts" not in incoming_request_payload_dict:
            incoming_request_payload_dict["include_thoughts"] = bool(profile["Include_Thoughts"])
        if profile.get("Structured_Thoughts_Enabled") is not None and "structured_thoughts_enabled" not in incoming_request_payload_dict:
            incoming_request_payload_dict["structured_thoughts_enabled"] = bool(profile["Structured_Thoughts_Enabled"])
        if profile.get("Safety_Override_Enabled") is True and isinstance(profile.get("Safety_Settings"), list) and profile["Safety_Settings"]:
            incoming_request_payload_dict.setdefault("safety_settings", list(profile["Safety_Settings"]))
        if profile.get("Interactions_Extension_Enabled") is True and profile.get("Background_Execution") is True:
            incoming_request_payload_dict.setdefault("background", True)
        if profile.get("Tools_Enabled") is True and profile.get("Code_Execution_Enabled") is True:
            incoming_request_payload_dict.setdefault("code_execution", True)
        incoming_request_payload_dict.setdefault("include_generation_config", True)

        max_tokens = profile.get("Max_Response_Tokens")
        if max_tokens and "max_output_tokens" not in incoming_request_payload_dict:
            try:
                incoming_request_payload_dict["max_output_tokens"] = int(max_tokens)
            except (ValueError, TypeError):
                pass

        telemetry_payload: Dict[str, Any] = {
            "name": profile_name,
            "archetype": profile.get("Archetype", ""),
            "temper": new_temper,
            "delta_t": delta_t,
            "state_title": state_title,
            "state_behavior": state_behavior,
            "avatar_data": profile.get("Avatar_Data", "🤖"),
            "avatar_type": profile.get("Avatar_Type", "Emoji"),
            "avatar_url": profile.get("Avatar_Source_Url", ""),
            "context_bubble": self.last_bubble,
            "global_prefix_active": bool(global_system_prefix_text),
            "global_prefix_chars": len(global_system_prefix_text),
        }
        self.last_telemetry = telemetry_payload
        incoming_request_payload_dict["_profile_telemetry"] = telemetry_payload

        return incoming_request_payload_dict

    def parse_post(self, incoming_response_envelope_dict: Dict[str, Any]) -> Dict[str, Any]:
        """Pass-through for post-parser stage; forwards profile & bubble telemetry."""
        if hasattr(self, "last_telemetry") and self.last_telemetry:
            incoming_response_envelope_dict["_profile_telemetry"] = self.last_telemetry
        if hasattr(self, "last_bubble") and self.last_bubble:
            incoming_response_envelope_dict["_context_bubble"] = self.last_bubble
        return incoming_response_envelope_dict


class ProfileModularRenderer(BaseRenderer):
    """
    Tier 2 Modular Post-Processing Renderer for AI_Core.
    Converts post-processed assistant response text and structured data into rich,
    sanitized, interactive BEHTML / HTML presentation output.
    Features:
    - Thought block extraction & collapsible styled disclosure box
    - Structured <file_modification filename="..."> extraction & interactive modification cards
    - Fenced code block detection, syntax formatting & copy action
    - Markdown headings, quotes, bold, italic, lists, and tables
    """

    renderer_name: str = "profile_modular_renderer"
    output_format: str = "html"

    def __init__(self, pre_parser: Optional[ProfileModularPreParser] = None) -> None:
        self.pre_parser = pre_parser

    def render(self, cleaned_response_envelope_dict: Dict[str, Any]) -> Dict[str, Any]:
        """
        Renders cleaned response envelope into presentation HTML.
        Populates 'rendered_output', 'rendered_format', and 'file_modifications'.
        """
        raw_text = str(cleaned_response_envelope_dict.get("text", "") or "")
        thought_text = str(cleaned_response_envelope_dict.get("thought", "") or "")
        telemetry = (
            cleaned_response_envelope_dict.get("_profile_telemetry")
            or (self.pre_parser.last_telemetry if self.pre_parser else None)
            or {}
        )
        if telemetry and "_profile_telemetry" not in cleaned_response_envelope_dict:
            cleaned_response_envelope_dict["_profile_telemetry"] = telemetry

        # 1. Extract thought content from raw_text if embedded in <thought> or <think> tags
        extracted_thoughts: List[str] = []
        if thought_text:
            extracted_thoughts.append(thought_text)

        tag_pattern = re.compile(r"<(thought|think)>(.*?)</\1>", re.DOTALL | re.IGNORECASE)
        for match in tag_pattern.finditer(raw_text):
            t_content = match.group(2).strip()
            if t_content:
                extracted_thoughts.append(t_content)

        clean_body_text = tag_pattern.sub("", raw_text).strip()

        # 2. Extract structured <file_modification filename="...">...</file_modification> blocks
        file_modifications: List[Dict[str, str]] = []
        mod_cards_html_parts: List[str] = []
        mod_pattern = re.compile(
            r'<file_modification(?:\s+filename=["\']([^"\']+)["\']|\s+path=["\']([^"\']+)["\'])?\s*>(.*?)</file_modification>',
            re.DOTALL | re.IGNORECASE,
        )

        def _extract_file_mod(match: re.Match) -> str:
            fname = (match.group(1) or match.group(2) or "modified_file.txt").strip()
            mod_content = match.group(3)
            if mod_content.startswith("\n"):
                mod_content = mod_content[1:]
            if mod_content.endswith("\n"):
                mod_content = mod_content[:-1]
            # Strip wrapping markdown code fence if the model nested one inside <file_modification>
            fence_unwrap = re.match(r"^```[a-zA-Z0-9_\-\+]*\n(.*)\n```$", mod_content.strip(), re.DOTALL)
            if fence_unwrap:
                mod_content = fence_unwrap.group(1)
            file_modifications.append({"filename": fname, "content": mod_content})
            esc_fname = html.escape(fname)
            esc_content = html.escape(mod_content)
            card_html = (
                f'<div class="code-container file-mod-card" data-filename="{esc_fname}">'
                f'<div class="code-header">'
                f'<span class="code-lang">MODIFIED FILE · {esc_fname}</span>'
                f'<div style="display:flex;gap:6px;align-items:center;">'
                f'<button class="copy-btn" onclick="copyCode(this)" title="Copy Modified File">📋 Copy</button>'
                f'<button class="copy-btn" onclick="downloadModifiedFile(this)" title="Download File">⬇ Save</button>'
                f'<button class="copy-btn" onclick="applyModifiedAttachment(this)" title="Update Attachment in List">✓ Apply</button>'
                f'</div>'
                f'</div>'
                f'<pre class="code-pre"><code>{esc_content}</code></pre>'
                f'</div>'
            )
            mod_cards_html_parts.append(card_html)
            return ""

        clean_body_text = mod_pattern.sub(_extract_file_mod, clean_body_text).strip()
        cleaned_response_envelope_dict["file_modifications"] = file_modifications
        # Strip <canvas_preview> / <canvas_clear> / :::tool:*_canvas::: blocks from chat prose
        canvas_env = cleaned_response_envelope_dict.get("canvas_preview")
        if isinstance(canvas_env, dict) and canvas_env.get("enabled") and canvas_env.get("commands"):
            raw_text = strip_canvas_directives(raw_text)

        # 3. Render thought blocks into collapsible disclosure card
        thought_html = ""
        if extracted_thoughts:
            combined_thoughts = "\n\n".join(extracted_thoughts)
            escaped_thought = html.escape(combined_thoughts).replace("\n", "<br>")
            thought_html = (
                f'<details class="thought-card">'
                f'<summary class="thought-header">'
                f'<span class="thought-icon">💭</span>'
                f'<span class="thought-title">Internal Thought Process</span>'
                f'<span class="thought-arrow">▾</span>'
                f'</summary>'
                f'<div class="thought-body">{escaped_thought}</div>'
                f'</details>'
            )

        # 4. Render Markdown Body to HTML
        body_html = self._render_markdown(clean_body_text)
        mods_html = "\n".join(mod_cards_html_parts)

        # 5. Assemble final rendered output
        rendered_html = "\n".join(part for part in (thought_html, body_html, mods_html) if part).strip()

        cleaned_response_envelope_dict["rendered_output"] = rendered_html
        cleaned_response_envelope_dict["rendered_format"] = "html"
        return cleaned_response_envelope_dict

    def _render_markdown(self, text: str) -> str:
        """Lightweight zero-dependency Markdown to HTML compiler."""
        if not text:
            return ""

        # Protect fenced code blocks
        code_blocks: List[str] = []

        def _preserve_code_block(match: re.Match) -> str:
            lang = match.group(1) or "plaintext"
            code = match.group(2)
            code_id = f"__CODE_BLOCK_{len(code_blocks)}__"
            escaped_code = html.escape(code.strip())
            block_html = (
                f'<div class="code-container">'
                f'<div class="code-header">'
                f'<span class="code-lang">{html.escape(lang.strip())}</span>'
                f'<button class="copy-btn" onclick="copyCode(this)" title="Copy Code">'
                f'<span class="copy-icon">📋</span> Copy'
                f'</button>'
                f'</div>'
                f'<pre class="code-pre"><code class="language-{html.escape(lang.strip())}">{escaped_code}</code></pre>'
                f'</div>'
            )
            code_blocks.append(block_html)
            return code_id

        # Match ```lang ... ```
        fenced_pattern = re.compile(r"```([a-zA-Z0-9_\-\+]*)\n(.*?)```", re.DOTALL)
        processed = fenced_pattern.sub(_preserve_code_block, text)

        # Protect inline code `code`
        inline_codes: List[str] = []

        def _preserve_inline_code(match: re.Match) -> str:
            code_id = f"__INLINE_CODE_{len(inline_codes)}__"
            c = html.escape(match.group(1))
            inline_codes.append(f'<code class="inline-code">{c}</code>')
            return code_id

        inline_pattern = re.compile(r"`([^`\n]+)`")
        processed = inline_pattern.sub(_preserve_inline_code, processed)

        # HTML escape remainder
        lines = processed.split("\n")
        output_lines: List[str] = []
        in_list = False

        for raw_line in lines:
            line = raw_line.strip()
            if not line:
                if in_list:
                    output_lines.append("</ul>")
                    in_list = False
                output_lines.append("")
                continue

            # Check if this line is a code block placeholder
            if line.startswith("__CODE_BLOCK_") and line.endswith("__"):
                if in_list:
                    output_lines.append("</ul>")
                    in_list = False
                output_lines.append(line)
                continue

            # Headings
            if line.startswith("### "):
                if in_list:
                    output_lines.append("</ul>")
                    in_list = False
                h = html.escape(line[4:].strip())
                output_lines.append(f'<h3 class="chat-h3">{h}</h3>')
            elif line.startswith("## "):
                if in_list:
                    output_lines.append("</ul>")
                    in_list = False
                h = html.escape(line[3:].strip())
                output_lines.append(f'<h2 class="chat-h2">{h}</h2>')
            elif line.startswith("# "):
                if in_list:
                    output_lines.append("</ul>")
                    in_list = False
                h = html.escape(line[2:].strip())
                output_lines.append(f'<h1 class="chat-h1">{h}</h1>')
            elif line.startswith("> "):
                if in_list:
                    output_lines.append("</ul>")
                    in_list = False
                q = html.escape(line[2:].strip())
                output_lines.append(f'<blockquote class="chat-quote">{q}</blockquote>')
            elif line.startswith("- ") or line.startswith("* "):
                if not in_list:
                    output_lines.append('<ul class="chat-list">')
                    in_list = True
                item = html.escape(line[2:].strip())
                output_lines.append(f"<li>{item}</li>")
            elif re.match(r"^\d+\.\s+", line):
                if in_list:
                    output_lines.append("</ul>")
                    in_list = False
                item = html.escape(re.sub(r"^\d+\.\s+", "", line).strip())
                output_lines.append(f'<div class="chat-ol-item">{item}</div>')
            elif line.startswith("---") or line.startswith("***"):
                if in_list:
                    output_lines.append("</ul>")
                    in_list = False
                output_lines.append('<hr class="chat-divider">')
            else:
                if in_list:
                    output_lines.append("</ul>")
                    in_list = False
                p = html.escape(line)
                output_lines.append(f'<p class="chat-p">{p}</p>')

        if in_list:
            output_lines.append("</ul>")

        joined = "\n".join(output_lines)

        # Restore inline codes
        for i, code_markup in enumerate(inline_codes):
            joined = joined.replace(f"__INLINE_CODE_{i}__", code_markup)

        # Inline formatting: bold **text**, italic *text*
        joined = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", joined)
        joined = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", joined)

        # Restore code blocks
        for i, block_markup in enumerate(code_blocks):
            joined = joined.replace(f"__CODE_BLOCK_{i}__", block_markup)

        return joined
