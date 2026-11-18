"""
Library:         chat_profile_bridge.py
Family:          TestChat105
Module Purpose:  Modular Pre-Parser and Renderer Bridge connecting BEJSON 105 Profiles to AI_Core Dispatcher
Architecture:    BEJSON 105 Modular Architecture (Pre-Parse & Post-Process Rendering)
Version:         1.0.0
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

from lib_bejson_AI_Core_parser_base import BaseModularParser
from lib_bejson_AI_Core_renderer_base import BaseRenderer
from lib_bejson_AI_Extensions_profile_compiler import ProfileCompiler2

logger = logging.getLogger("chat_profile_bridge")


class ProfileModularPreParser(BaseModularParser):
    """
    Tier 2 Modular Pre-Parser acting on inbound AI_Core request payloads.
    Evaluates dynamic affective temper delta from user prompt against active profile triggers,
    steps temper state bounded [0, 100], compiles supreme Job-contract system instructions,
    and configures provider temperature and token limits before dispatch.
    """

    parser_name: str = "profile_modular_pre_parser"

    def __init__(self, fallback_profile_dict: Optional[Dict[str, Any]] = None) -> None:
        self.active_profile_dict: Optional[Dict[str, Any]] = fallback_profile_dict
        self.session_temper_cache: Dict[str, int] = {}

    def set_active_profile(self, profile_dict: Dict[str, Any]) -> None:
        self.active_profile_dict = profile_dict

    def parse_pre(self, incoming_request_payload_dict: Dict[str, Any]) -> Dict[str, Any]:
        """
        Transform inbound request payload:
        - Injects compiled system instruction from Profile 2.0 with affective state
        - Updates model parameters (temperature, max_output_tokens)
        - Records profile telemetry in request payload
        """
        profile = (
            incoming_request_payload_dict.get("active_profile")
            or incoming_request_payload_dict.get("profile")
            or self.active_profile_dict
        )

        if not profile or not isinstance(profile, dict):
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

        # Affective temper shift
        delta_t = ProfileCompiler2.evaluate_temper_delta(
            user_input=user_prompt,
            irritations=irritations,
            pleasures=pleasures,
            stability=stability,
        )
        new_temper = ProfileCompiler2.step_temper(current_temper, delta_t, starting_temper)
        self.session_temper_cache[profile_name] = new_temper

        state_title, state_behavior = ProfileCompiler2.get_temper_descriptor(new_temper)

        # Knowledge or URL context passed in request
        url_context = incoming_request_payload_dict.get("url_context") or ""
        knowledge_context = incoming_request_payload_dict.get("knowledge_context") or ""
        if url_context:
            knowledge_context = (
                f"{knowledge_context}\n\n=== [INJECTED URL CONTEXT] ===\n{url_context}".strip()
            )

        author_override = incoming_request_payload_dict.get("author_override")

        # Compile supreme Job Contract system instruction
        compiled_sys_instruction = ProfileCompiler2.compile_payload(
            profile=profile,
            current_temper=new_temper,
            knowledge_context=knowledge_context if knowledge_context else None,
            author_override=author_override if author_override else None,
        )

        incoming_request_payload_dict["system_instruction"] = compiled_sys_instruction

        # Parameter governance from profile
        creativity = profile.get("Creativity")
        if creativity is not None and "temperature" not in incoming_request_payload_dict:
            try:
                incoming_request_payload_dict["temperature"] = float(creativity)
            except (ValueError, TypeError):
                pass

        max_tokens = profile.get("Max_Response_Tokens")
        if max_tokens and "max_output_tokens" not in incoming_request_payload_dict:
            try:
                incoming_request_payload_dict["max_output_tokens"] = int(max_tokens)
            except (ValueError, TypeError):
                pass

        telemetry_payload = {
            "name": profile_name,
            "archetype": profile.get("Archetype", ""),
            "job": profile.get("Job", "Chat"),
            "temper": new_temper,
            "delta_t": delta_t,
            "state_title": state_title,
            "state_behavior": state_behavior,
            "avatar_data": profile.get("Avatar_Data", "🤖"),
            "avatar_type": profile.get("Avatar_Type", "Emoji"),
            "avatar_url": profile.get("Avatar_Source_Url", ""),
        }
        self.last_telemetry = telemetry_payload
        incoming_request_payload_dict["_profile_telemetry"] = telemetry_payload

        return incoming_request_payload_dict

    def parse_post(self, incoming_response_envelope_dict: Dict[str, Any]) -> Dict[str, Any]:
        """Pass-through for post-parser stage; forwards profile telemetry."""
        if hasattr(self, "last_telemetry") and self.last_telemetry:
            incoming_response_envelope_dict["_profile_telemetry"] = self.last_telemetry
        return incoming_response_envelope_dict


class ProfileModularRenderer(BaseRenderer):
    """
    Tier 2 Modular Post-Processing Renderer for AI_Core.
    Converts post-processed assistant response text and structured data into rich,
    sanitized, interactive BEHTML / HTML presentation output.
    Features:
    - Thought block extraction & collapsible styled disclosure box
    - Fenced code block detection, syntax formatting & copy action
    - Markdown headings, quotes, bold, italic, lists, and tables
    - Profile avatar & temper badge integration
    """

    renderer_name: str = "profile_modular_renderer"
    output_format: str = "html"

    def __init__(self, pre_parser: Optional[ProfileModularPreParser] = None) -> None:
        self.pre_parser = pre_parser

    def render(self, cleaned_response_envelope_dict: Dict[str, Any]) -> Dict[str, Any]:
        """
        Renders cleaned response envelope into presentation HTML.
        Populates 'rendered_output' and 'rendered_format'.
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

        # 2. Render thought blocks into collapsible disclosure card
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

        # 3. Render Markdown Body to HTML
        body_html = self._render_markdown(clean_body_text)

        # 4. Assemble final rendered output
        rendered_html = f"{thought_html}\n{body_html}".strip()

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
