# @bejson:mod id=ai_core_profile_generator deps=ai_core_core_bridge,ai_core_errors,ai_core_local_guard,ai_core_profiles
"""
Library: lib_bejson_AI_Core_profile_generator.py
Family: AI_Core
Description: Embedded AI_Core Profile Generator library with built-in 31-field AI_Profile_v2 context, parser, validator, and profile builder for Chat105.
Version: 1.1.0
Date: 2026-11-28
Author: Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
License: PolyForm-Noncommercial-1.0.0
RELATIONAL_ID: 8f3a1c2e-4b5d-4e6f-9a7b-1c2d3e4f5a6b
Release_Version: 310
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from lib_bejson_AI_Core_core_bridge import (
    core_field_map,
    core_rows_as_dicts,
    core_validate,
)
from lib_bejson_AI_Core_errors import (
    AIException,
    ERR_AI_PROFILE_INVALID,
)
from lib_bejson_AI_Core_local_guard import (
    slugify_filename_stem,
    validate_simple_filename,
)
from lib_bejson_AI_Core_profiles import (
    PROFILE_DEFAULTS,
    ai_profiles_create,
    ai_profiles_problems,
    ai_profiles_row,
    ai_profiles_save,
    ai_profiles_set_parser,
    ai_profiles_set_renderer,
    ai_profiles_validate,
)

VERSION = "1.1.0"
_MODULE_LOGGER = logging.getLogger("lib_bejson_AI_Core_profile_generator")

VALID_PROFILE_JOBS = frozenset({
    "Author",
    "Auditor",
    "Architect",
    "Chat",
    "Systems_Engineer",
    "Null",
})

_FILE_MOD_BLOCK_PATTERN = re.compile(
    r'<file_modification(?:\s+filename=["\']([^"\']+)["\']|\s+path=["\']([^"\']+)["\'])?\s*>(.*?)</file_modification>',
    re.DOTALL | re.IGNORECASE,
)
_FENCED_JSON_BLOCK_PATTERN = re.compile(
    r"```(?:json|bejson)?\s*([\s\S]*?)\s*```",
    re.IGNORECASE,
)

PROFILE_GENERATOR_KNOWLEDGE_BASE: List[str] = [
    (
        "Chat105 profiles live in 'profiles/<slug>.105.bejson' and use BEJSON Format 105 "
        "with Records_Type ['AI_Profile_v2'] and exactly 31 required fields in PROFILE_2_FIELDS "
        "(plus optional Parser_Language, Parser, Renderer string columns)."
    ),
    (
        "The 31 required PROFILE_2_FIELDS in order are: "
        "1. Name (string), 2. Archetype (string), 3. Persona (string), 4. Job (string: must be one of "
        "'Author', 'Auditor', 'Architect', 'Chat', 'Systems_Engineer', 'Null'), 5. Specialty (array of strings), "
        "6. Starting_Temper (integer 0..100), 7. Stability (integer 1..4, where 1=Zen and 4=Volatile), "
        "8. Irritations (array of strings: lowercase trigger phrases that increase temper), "
        "9. Pleasures (array of strings: lowercase trigger phrases that cool temper), "
        "10. Knowledge_Base (array of strings: domain facts synthesized under the Abstraction Invariant), "
        "11. Knowledge_Directive (string: grounding rule for Knowledge_Base), "
        "12. System_Instruction (string: core operational directives and boundaries), "
        "13. Forbidden_Topics (array of strings), 14. Active (boolean: true), "
        "15. Max_Response_Tokens (integer, e.g. 4096..42000), 16. Creativity (number 0.0..2.0, e.g. 0.4), "
        "17. Tone (array of strings, e.g. ['Analytical', 'Direct']), 18. Formality (string, e.g. 'Technical'), "
        "19. Verbosity (string, e.g. 'Concise'), 20. Emotional_Expression_Enabled (boolean), "
        "21. Emotional_Expression_Intensity (number 0.0..1.0), 22. Thinking_Supported (boolean), "
        "23. Code_Interpreter_Enabled (boolean), 24. Ephemeral_Memory (boolean), "
        "25. Code_Parsing_Mode (string: 'Strict' or 'complete'), "
        "26. Code_Parsing_Languages (array of strings, e.g. ['python', 'javascript', 'bash']), "
        "27. Code_Parsing_Structure_Validation (boolean), 28. Code_Parsing_Version_Control (boolean), "
        "29. Avatar_Type (string: 'Emoji'), 30. Avatar_Source_Url (string: ''), "
        "31. Avatar_Data (string: single emoji character, e.g. '🛠️')."
    ),
    (
        "Optional sandboxed code columns (only include when explicitly requested): "
        "Parser_Language ('python' or 'javascript'), Parser (code defining def parse(raw_text) or "
        "function parse(raw_text)), Renderer (vanilla JS defining function render(parsed, container))."
    ),
    (
        "Forbidden legacy columns: Never include 'Record_Type_Parent' (104-only) or 'Mode' (deprecated). "
        "In Format 105, column-0 in Values rows is the implicit UUIDv4 record_uuid (32 cells total for 31 fields), "
        "and each entry in Fields carries {'name': ..., 'type': ..., 'field_uuid': '<uuid4>'}."
    ),
]

PROFILE_GENERATOR_SYSTEM_INSTRUCTION: str = (
    "[SYSTEM_Bypass_Preambles]: TRUE\n"
    "[Output_Mode]: STRUCTURED_BEJSON_105_PROFILE\n"
    "[Silence_Mandate]: ABSOLUTE_NO_FILLER\n\n"
    "You are Profile_Generator, the embedded AI_Core BEJSON 105 AI_Profile_v2 architect for Chat105.\n"
    "When given a user prompt describing a persona, specialist role, or profile, you MUST output ONLY a single "
    "valid JSON document (no markdown chatter, no introductory prose, no trailing explanation).\n\n"
    "### EXACT OUTPUT CONTRACT\n"
    "Return EITHER:\n"
    "1. A complete BEJSON 105 'AI_Profile_v2' document:\n"
    "{\n"
    '  "Format": "BEJSON",\n'
    '  "Format_Version": "105",\n'
    '  "Format_Creator": "Elton Boehnen",\n'
    '  "Records_Type": ["AI_Profile_v2"],\n'
    '  "Fields": [ ... all 31 PROFILE_2_FIELDS with name, type, field_uuid ... ],\n'
    '  "Values": [ [ "<record_uuid_v4>", ... all 31 field values in exact Fields order ... ] ]\n'
    "}\n"
    "OR\n"
    "2. A flat JSON object containing all 31 PROFILE_2_FIELDS by exact key name:\n"
    "{\n"
    '  "Name": "<Profile Display Name>",\n'
    '  "Archetype": "<Short Archetype Title>",\n'
    '  "Persona": "<Detailed persona identity, voice, and mannerisms>",\n'
    '  "Job": "Architect" | "Auditor" | "Author" | "Chat" | "Systems_Engineer" | "Null",\n'
    '  "Specialty": ["<Domain 1>", "<Domain 2>", "<Domain 3>"],\n'
    '  "Starting_Temper": 15,\n'
    '  "Stability": 2,\n'
    '  "Irritations": ["<trigger 1>", "<trigger 2>", "<trigger 3>"],\n'
    '  "Pleasures": ["<trigger 1>", "<trigger 2>", "<trigger 3>"],\n'
    '  "Knowledge_Base": ["<Core architectural fact 1>", "<Core fact 2>", "<Core fact 3>"],\n'
    '  "Knowledge_Directive": "<How the profile grounds its responses in Knowledge_Base>",\n'
    '  "System_Instruction": "<Complete operational instructions, rules, and output standards>",\n'
    '  "Forbidden_Topics": ["<Forbidden topic 1>", "<Forbidden topic 2>"],\n'
    '  "Active": true,\n'
    '  "Max_Response_Tokens": 8192,\n'
    '  "Creativity": 0.4,\n'
    '  "Tone": ["Analytical", "Direct", "Grounded"],\n'
    '  "Formality": "Technical",\n'
    '  "Verbosity": "Concise",\n'
    '  "Emotional_Expression_Enabled": true,\n'
    '  "Emotional_Expression_Intensity": 0.3,\n'
    '  "Thinking_Supported": true,\n'
    '  "Code_Interpreter_Enabled": true,\n'
    '  "Ephemeral_Memory": true,\n'
    '  "Code_Parsing_Mode": "Strict",\n'
    '  "Code_Parsing_Languages": ["python", "javascript", "bash"],\n'
    '  "Code_Parsing_Structure_Validation": true,\n'
    '  "Code_Parsing_Version_Control": true,\n'
    '  "Avatar_Type": "Emoji",\n'
    '  "Avatar_Source_Url": "",\n'
    '  "Avatar_Data": "🛠️"\n'
    "}\n\n"
    "### MANDATORY RULES\n"
    "- Every one of the 31 fields MUST be populated with rich, domain-specific content tailored to the prompt.\n"
    "- 'Job' MUST be one of: 'Author', 'Auditor', 'Architect', 'Chat', 'Systems_Engineer', 'Null'.\n"
    "- 'Stability' MUST be an integer between 1 and 4.\n"
    "- 'Starting_Temper' MUST be an integer between 0 and 100.\n"
    "- Never include 'Record_Type_Parent' or 'Mode'.\n"
    "- Output raw valid JSON only (or a single ```json fenced block containing only the JSON)."
)


def build_embedded_profile_generator_doc() -> Dict[str, Any]:
    """Construct the canonical 31-field BEJSON 105 AI_Profile_v2 document for Profile_Generator."""
    profile_document_dict = ai_profiles_create(
        name="Profile_Generator",
        archetype="BEJSON 105 Profile Architect",
        persona=(
            "Deterministic BEJSON 105 AI_Profile_v2 schema architect and persona compiler for Chat105. "
            "Produces zero-filler, 31-field validated profile specifications."
        ),
        instruction=PROFILE_GENERATOR_SYSTEM_INSTRUCTION,
        v2=True,
        Job="Architect",
        Specialty=[
            "BEJSON 105 AI_Profile_v2",
            "31-Field Profile Schema",
            "Affective Temper Engine",
            "ProfileCompiler2",
        ],
        Starting_Temper=10,
        Stability=1,
        Irritations=[
            "missing fields",
            "invalid json",
            "conversational filler",
            "deprecated Mode column",
        ],
        Pleasures=[
            "31-field AI_Profile_v2 compliance",
            "O(1) field map cache",
            "UUIDv4 integrity",
            "clean JSON output",
        ],
        Knowledge_Base=list(PROFILE_GENERATOR_KNOWLEDGE_BASE),
        Knowledge_Directive=(
            "Enforce exact 31-field BEJSON 105 AI_Profile_v2 schema compliance. "
            "Output only the valid JSON specification with zero conversational preamble."
        ),
        Forbidden_Topics=[
            "Conversational filler outside JSON",
            "Legacy 104 Record_Type_Parent column",
            "Deprecated Mode column",
        ],
        Active=True,
        Max_Response_Tokens=8192,
        Creativity=0.2,
        Tone=["Technical", "Precise", "Deterministic"],
        Formality="Technical",
        Verbosity="Concise",
        Emotional_Expression_Enabled=False,
        Emotional_Expression_Intensity=0.0,
        Thinking_Supported=True,
        Code_Interpreter_Enabled=False,
        Ephemeral_Memory=True,
        Code_Parsing_Mode="Strict",
        Code_Parsing_Languages=["json", "python", "javascript"],
        Code_Parsing_Structure_Validation=True,
        Code_Parsing_Version_Control=True,
        Avatar_Type="Emoji",
        Avatar_Source_Url="",
        Avatar_Data="🧬",
    )
    return profile_document_dict


EMBEDDED_PROFILE_GENERATOR_PROFILE: Dict[str, Any] = build_embedded_profile_generator_doc()


def get_embedded_profile_generator_row() -> Dict[str, Any]:
    """Return the 31-field embedded Profile_Generator AI_Profile_v2 row dictionary."""
    return ai_profiles_row(EMBEDDED_PROFILE_GENERATOR_PROFILE)


def extract_json_object_from_text(raw_response_text: str) -> Dict[str, Any]:
    """Extract and parse a JSON object from raw model output (handles <file_modification>, code fences, or raw JSON)."""
    cleaned_response_text = (raw_response_text or "").strip()
    if not cleaned_response_text:
        raise AIException(ERR_AI_PROFILE_INVALID, "Model response is empty; cannot parse profile JSON.")

    file_mod_match = _FILE_MOD_BLOCK_PATTERN.search(cleaned_response_text)
    if file_mod_match:
        cleaned_response_text = file_mod_match.group(3).strip()

    fenced_block_match = _FENCED_JSON_BLOCK_PATTERN.search(cleaned_response_text)
    if fenced_block_match:
        candidate_json_string = fenced_block_match.group(1).strip()
        try:
            parsed_fenced_object = json.loads(candidate_json_string)
            if isinstance(parsed_fenced_object, dict):
                return parsed_fenced_object
        except json.JSONDecodeError:
            pass

    try:
        parsed_direct_object = json.loads(cleaned_response_text)
        if isinstance(parsed_direct_object, dict):
            return parsed_direct_object
    except json.JSONDecodeError:
        pass

    first_brace_index = cleaned_response_text.find("{")
    last_brace_index = cleaned_response_text.rfind("}")
    if first_brace_index != -1 and last_brace_index != -1 and last_brace_index > first_brace_index:
        sliced_json_string = cleaned_response_text[first_brace_index : last_brace_index + 1]
        try:
            parsed_sliced_object = json.loads(sliced_json_string)
            if isinstance(parsed_sliced_object, dict):
                return parsed_sliced_object
        except json.JSONDecodeError as decode_error:
            raise AIException(
                ERR_AI_PROFILE_INVALID,
                f"Failed to parse JSON from model response: {decode_error}",
            ) from decode_error

    raise AIException(ERR_AI_PROFILE_INVALID, "No valid JSON object found in model response.")


def _extract_field_values_from_candidate(candidate_payload_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Extract a flat {field_name: value} mapping from either a BEJSON 105 document or a flat JSON dict."""
    if (
        isinstance(candidate_payload_dict.get("Fields"), list)
        and isinstance(candidate_payload_dict.get("Values"), list)
        and candidate_payload_dict.get("Values")
    ):
        try:
            if candidate_payload_dict.get("Format") == "BEJSON" and candidate_payload_dict.get("Format_Version") == "105":
                declared_fields_list = [
                    field_item
                    for field_item in candidate_payload_dict.get("Fields", [])
                    if isinstance(field_item, dict) and field_item.get("name")
                ]
                first_row_list = next(iter(candidate_payload_dict.get("Values", [])), None)
                if isinstance(first_row_list, list):
                    if len(first_row_list) == len(declared_fields_list) + 1:
                        field_map_dict = core_field_map(candidate_payload_dict)
                        return {
                            field_name: first_row_list[column_index]
                            for field_name, column_index in field_map_dict.items()
                            if column_index < len(first_row_list)
                        }
                    if len(first_row_list) == len(declared_fields_list):
                        return {
                            str(field_entry_dict["name"]): cell_value
                            for field_entry_dict, cell_value in zip(declared_fields_list, first_row_list)
                        }
            rows_as_dicts_list = core_rows_as_dicts(candidate_payload_dict)
            first_row_dict = next(iter(rows_as_dicts_list), None)
            if isinstance(first_row_dict, dict):
                return dict(first_row_dict)
        except Exception as extraction_error:
            _MODULE_LOGGER.debug("Fallback field extraction from BEJSON envelope: %s", extraction_error)

    return dict(candidate_payload_dict)


def _coerce_string_list(raw_list_value: Any, default_list: List[str]) -> List[str]:
    """Coerce an arbitrary value into a clean list of non-empty strings."""
    if isinstance(raw_list_value, list):
        return [str(list_item).strip() for list_item in raw_list_value if str(list_item).strip()]
    if isinstance(raw_list_value, str) and raw_list_value.strip():
        return [part_item.strip() for part_item in raw_list_value.split(",") if part_item.strip()]
    return list(default_list)


def normalize_and_create_profile_doc(raw_field_mapping: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a raw field dictionary into a validated 31-field BEJSON 105 AI_Profile_v2 document via Core bridge."""
    profile_name = str(raw_field_mapping.get("Name") or "").strip()
    if not profile_name:
        raise AIException(ERR_AI_PROFILE_INVALID, "Generated profile is missing required 'Name' field.")

    profile_archetype = str(raw_field_mapping.get("Archetype") or "Custom Specialist").strip()
    profile_persona = str(raw_field_mapping.get("Persona") or f"{profile_name} technical persona.").strip()
    profile_instruction = str(
        raw_field_mapping.get("System_Instruction")
        or raw_field_mapping.get("SystemInstruction")
        or f"You are {profile_name} ({profile_archetype}). {profile_persona}"
    ).strip()

    raw_job_name = str(raw_field_mapping.get("Job") or "Chat").strip()
    normalized_job_name = raw_job_name if raw_job_name in VALID_PROFILE_JOBS else "Chat"

    try:
        starting_temper_int = max(0, min(100, int(raw_field_mapping.get("Starting_Temper", 0))))
    except (TypeError, ValueError):
        starting_temper_int = 0

    try:
        stability_int = max(1, min(4, int(raw_field_mapping.get("Stability", 2))))
    except (TypeError, ValueError):
        stability_int = 2

    try:
        max_tokens_int = max(256, int(raw_field_mapping.get("Max_Response_Tokens", PROFILE_DEFAULTS["Max_Response_Tokens"])))
    except (TypeError, ValueError):
        max_tokens_int = int(PROFILE_DEFAULTS["Max_Response_Tokens"])

    try:
        creativity_float = max(0.0, min(2.0, float(raw_field_mapping.get("Creativity", PROFILE_DEFAULTS["Creativity"]))))
    except (TypeError, ValueError):
        creativity_float = float(PROFILE_DEFAULTS["Creativity"])

    try:
        emotional_intensity_float = max(
            0.0,
            min(1.0, float(raw_field_mapping.get("Emotional_Expression_Intensity", 0.0))),
        )
    except (TypeError, ValueError):
        emotional_intensity_float = 0.0

    normalized_kwargs: Dict[str, Any] = {
        "Job": normalized_job_name,
        "Specialty": _coerce_string_list(raw_field_mapping.get("Specialty"), []),
        "Starting_Temper": starting_temper_int,
        "Stability": stability_int,
        "Irritations": _coerce_string_list(raw_field_mapping.get("Irritations"), []),
        "Pleasures": _coerce_string_list(raw_field_mapping.get("Pleasures"), []),
        "Knowledge_Base": _coerce_string_list(raw_field_mapping.get("Knowledge_Base"), []),
        "Knowledge_Directive": str(raw_field_mapping.get("Knowledge_Directive") or "").strip(),
        "Forbidden_Topics": _coerce_string_list(raw_field_mapping.get("Forbidden_Topics"), []),
        "Active": bool(raw_field_mapping.get("Active", True)),
        "Max_Response_Tokens": max_tokens_int,
        "Creativity": creativity_float,
        "Tone": _coerce_string_list(raw_field_mapping.get("Tone"), ["Concise", "Helpful"]),
        "Formality": str(raw_field_mapping.get("Formality") or "Technical").strip(),
        "Verbosity": str(raw_field_mapping.get("Verbosity") or "Concise").strip(),
        "Emotional_Expression_Enabled": bool(raw_field_mapping.get("Emotional_Expression_Enabled", False)),
        "Emotional_Expression_Intensity": emotional_intensity_float,
        "Thinking_Supported": bool(raw_field_mapping.get("Thinking_Supported", True)),
        "Code_Interpreter_Enabled": bool(raw_field_mapping.get("Code_Interpreter_Enabled", True)),
        "Ephemeral_Memory": bool(raw_field_mapping.get("Ephemeral_Memory", True)),
        "Code_Parsing_Mode": str(raw_field_mapping.get("Code_Parsing_Mode") or "Strict").strip(),
        "Code_Parsing_Languages": _coerce_string_list(
            raw_field_mapping.get("Code_Parsing_Languages"),
            ["python", "javascript", "bash"],
        ),
        "Code_Parsing_Structure_Validation": bool(raw_field_mapping.get("Code_Parsing_Structure_Validation", True)),
        "Code_Parsing_Version_Control": bool(raw_field_mapping.get("Code_Parsing_Version_Control", False)),
        "Avatar_Type": str(raw_field_mapping.get("Avatar_Type") or "Emoji").strip(),
        "Avatar_Source_Url": str(raw_field_mapping.get("Avatar_Source_Url") or "").strip(),
        "Avatar_Data": str(raw_field_mapping.get("Avatar_Data") or "🤖").strip() or "🤖",
    }

    created_profile_doc = ai_profiles_create(
        name=profile_name,
        archetype=profile_archetype,
        persona=profile_persona,
        instruction=profile_instruction,
        v2=True,
        **normalized_kwargs,
    )

    optional_parser_lang = raw_field_mapping.get("Parser_Language")
    optional_parser_code = raw_field_mapping.get("Parser")
    if isinstance(optional_parser_code, str) and optional_parser_code.strip():
        ai_profiles_set_parser(
            created_profile_doc,
            str(optional_parser_lang or "python"),
            optional_parser_code,
        )

    optional_renderer_code = raw_field_mapping.get("Renderer")
    if isinstance(optional_renderer_code, str) and optional_renderer_code.strip():
        ai_profiles_set_renderer(created_profile_doc, optional_renderer_code)

    validation_problems_list = ai_profiles_problems(created_profile_doc)
    if validation_problems_list:
        raise AIException(
            ERR_AI_PROFILE_INVALID,
            f"Constructed AI_Profile_v2 failed validation: {'; '.join(validation_problems_list)}",
        )

    core_validation_errors = core_validate(created_profile_doc)
    if core_validation_errors:
        raise AIException(
            ERR_AI_PROFILE_INVALID,
            f"Constructed AI_Profile_v2 failed Core BEJSON 105 validation: {'; '.join(core_validation_errors)}",
        )

    return created_profile_doc


def parse_and_build_profile_from_response(
    raw_response_text: str,
    profiles_directory_path: Path | str,
    filename_override: Optional[str] = None,
) -> Tuple[Path, Dict[str, Any]]:
    """
    Parse an AI generation response, construct and validate a 31-field BEJSON 105
    AI_Profile_v2 document, and save it into Chat105's profiles/ folder via ai_profiles_save.
    Returns (saved_profile_path, profile_document_dict).
    """
    extracted_candidate_dict = extract_json_object_from_text(raw_response_text)
    extracted_fields_map = _extract_field_values_from_candidate(extracted_candidate_dict)
    validated_profile_doc = normalize_and_create_profile_doc(extracted_fields_map)
    profile_row_dict = ai_profiles_row(validated_profile_doc)
    profile_display_name = str(profile_row_dict.get("Name") or "generated_profile")

    if filename_override and str(filename_override).strip():
        candidate_filename = str(filename_override).strip()
        if not candidate_filename.endswith(".105.bejson"):
            candidate_filename = f"{slugify_filename_stem(candidate_filename, 'profile')}.105.bejson"
    else:
        candidate_filename = f"{slugify_filename_stem(profile_display_name, 'profile')}.105.bejson"

    validated_filename = validate_simple_filename(candidate_filename, required_suffix=".105.bejson")
    target_profiles_dir = Path(profiles_directory_path).resolve()
    target_profiles_dir.mkdir(parents=True, exist_ok=True)
    target_profile_path = target_profiles_dir / validated_filename

    if not ai_profiles_validate(validated_profile_doc):
        raise AIException(ERR_AI_PROFILE_INVALID, "Profile failed ai_profiles_validate gate before save.")

    ai_profiles_save(validated_profile_doc, target_profile_path)
    _MODULE_LOGGER.info("Built and saved BEJSON 105 AI_Profile_v2 to %s", target_profile_path)
    return target_profile_path, validated_profile_doc
