# @bejson:mod id=ai_core_tool_generator deps=ai_core_core_bridge,ai_core_errors,ai_core_interactions_session,ai_core_local_guard,ai_core_profile_generator,ai_core_profiles
"""
Library: lib_bejson_AI_Core_tool_generator.py
Family: AI_Core
Description: Embedded AI_Core Tool Generator library with built-in 31-field AI_Profile_v2 context forcing Chunked-105a (105_Chunk) tool delivery, built through the Core bridge and restored into Chat105 Tools/ by CLI_Chunker_105.
Version: 1.2.0
Date: 2026-11-28
Author: Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
License: PolyForm-Noncommercial-1.0.0
RELATIONAL_ID: 9d4b2e3f-5c6a-4f7e-8b9c-2d3e4f5a6b7c
Release_Version: 310
"""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import tempfile
import time
from pathlib import Path
from types import ModuleType
from typing import Any, Dict, List, Optional, Tuple

from lib_bejson_AI_Core_core_bridge import (
    core_add_record,
    core_chunk_hash_bytes,
    core_new_document,
    core_save,
    core_validate,
)
from lib_bejson_AI_Core_errors import (
    AIException,
    ERR_AI_DOCUMENT_INVALID,
)
from lib_bejson_AI_Core_interactions_session import (
    InteractionsSessionCoordinator,
    strip_unsupported_schema_keys,
)
from lib_bejson_AI_Core_local_guard import (
    slugify_filename_stem,
    validate_simple_filename,
)
from lib_bejson_AI_Core_profile_generator import extract_json_object_from_text
from lib_bejson_AI_Core_profiles import (
    ai_profiles_create,
    ai_profiles_row,
)

VERSION = "1.2.0"
_MODULE_LOGGER = logging.getLogger("lib_bejson_AI_Core_tool_generator")

CHUNK_RECORD_TYPE_105 = "105_Chunk"
CLI_CHUNKER_DIR_ENV_VAR = "CLI_CHUNKER_105_DIR"
CLI_CHUNKER_DIRNAME = "CLI_Chunker_105"

CHUNKED_105_FIELD_SPECS: List[Tuple[str, str]] = [
    ("File_Name", "string"),
    ("File_Extension", "string"),
    ("File_Content", "string"),
    ("File_Version", "string"),
    ("File_Hash", "string"),
    ("Relative_Path", "string"),
    ("Is_Binary", "boolean"),
    ("Is_Mounted", "boolean"),
]

TOOL_GENERATOR_KNOWLEDGE_BASE: List[str] = [
    (
        "Chat105 client tools are discovered by InteractionsSessionCoordinator in 'Tools/<tool_slug>/'. "
        "Each tool directory MUST contain two files: '<tool_slug>/tool_def.json' and '<tool_slug>/system_instruction.md'."
    ),
    (
        "1. '<tool_slug>/tool_def.json' schema: "
        '{"name": "<tool_slug>", "description": "<Detailed description of tool purpose, process, and output deliverables>", '
        '"parameters": {"type": "object", "properties": {"<param_name>": {"type": "string|integer|number|boolean|array|object", '
        '"description": "<parameter description>"}}, "required": ["<required_param>"]}}. '
        "Rules for tool_def.json: 'name' MUST be lowercase snake_case and MUST NOT be 'google_search'. "
        "Never include unsupported Gemini JSON-Schema keys ('additionalProperties', '$schema', '$id', 'examples')."
    ),
    (
        "2. '<tool_slug>/system_instruction.md' format: "
        "Starts with the header block:\n"
        "[SYSTEM_Bypass_Preambles]: TRUE\n"
        "[Output_Mode]: STRUCTURED_ARTIFACTS\n"
        "[Silence_Mandate]: ABSOLUTE_NO_FILLER\n\n"
        "Followed by the operational engine role title, STEP 1 - INTAKE, STEP 2 - PROCESSING / ANALYSIS, "
        "STEP 3 - OUTPUT ARTIFACT STRUCTURE, and a verification checklist. Zero conversational filler."
    ),
    (
        "3. Chunked-105a delivery container (CLI_Chunker_105): every generated tool is delivered as ONE flat "
        "BEJSON 105a chunk archive with Format='BEJSON', Format_Version='105a', Format_Creator='Elton Boehnen', "
        "Records_Type=['105_Chunk'], Schema_Name='Chunked-105a', and exactly these 8 Fields in order: "
        "File_Name (string), File_Extension (string), File_Content (string), File_Version (string), "
        "File_Hash (string), Relative_Path (string), Is_Binary (boolean), Is_Mounted (boolean). "
        "Each Values row is one file with exactly 8 cells in that order (record_uuid and field_uuid are minted "
        "by the generator; never write them). Rows: '<tool_slug>/tool_def.json' and '<tool_slug>/system_instruction.md'. "
        "File_Content holds the full file text as a JSON string. Relative_Path is '<tool_slug>/<File_Name>'."
    ),
]

TOOL_GENERATOR_SYSTEM_INSTRUCTION: str = (
    "[SYSTEM_Bypass_Preambles]: TRUE\n"
    "[Output_Mode]: CHUNKED_105A_BEJSON_TOOL\n"
    "[Silence_Mandate]: ABSOLUTE_NO_FILLER\n\n"
    "You are Tool_Generator, the embedded AI_Core Chunked-105a Tool Architect for Chat105.\n"
    "When given a user prompt describing a desired Chat105 tool, you MUST package the complete multi-file "
    "Chat105 tool ('<tool_slug>/tool_def.json' and '<tool_slug>/system_instruction.md') inside a single "
    "Chunked-105a chunk archive (Records_Type ['105_Chunk']) so the generator can validate it and restore it "
    "into 'Tools/<tool_slug>/' with CLI_Chunker_105.\n\n"
    "### EXACT OUTPUT CONTRACT (Chunked-105a chunk)\n"
    "Output ONLY the following JSON document (no prose before or after, no markdown fence required):\n"
    "{\n"
    '  "Format": "BEJSON",\n'
    '  "Format_Version": "105a",\n'
    '  "Format_Creator": "Elton Boehnen",\n'
    '  "Records_Type": ["105_Chunk"],\n'
    '  "Schema_Name": "Chunked-105a",\n'
    '  "Fields": [\n'
    '    {"name": "File_Name", "type": "string"},\n'
    '    {"name": "File_Extension", "type": "string"},\n'
    '    {"name": "File_Content", "type": "string"},\n'
    '    {"name": "File_Version", "type": "string"},\n'
    '    {"name": "File_Hash", "type": "string"},\n'
    '    {"name": "Relative_Path", "type": "string"},\n'
    '    {"name": "Is_Binary", "type": "boolean"},\n'
    '    {"name": "Is_Mounted", "type": "boolean"}\n'
    "  ],\n"
    '  "Values": [\n'
    "    [\n"
    '      "tool_def.json",\n'
    '      ".json",\n'
    '      "{\\"name\\": \\"<tool_slug>\\", \\"description\\": \\"<detailed description>\\", \\"parameters\\": {\\"type\\": \\"object\\", \\"properties\\": {...}, \\"required\\": [...]}}",\n'
    '      "1.0.0",\n'
    '      "",\n'
    '      "<tool_slug>/tool_def.json",\n'
    "      false,\n"
    "      false\n"
    "    ],\n"
    "    [\n"
    '      "system_instruction.md",\n'
    '      ".md",\n'
    '      "[SYSTEM_Bypass_Preambles]: TRUE\\n[Output_Mode]: STRUCTURED_ARTIFACTS\\n[Silence_Mandate]: ABSOLUTE_NO_FILLER\\n\\n# YOU ARE ...\\n## STEP 1 - INTAKE\\n...\\n## STEP 2 - PROCESS\\n...\\n## STEP 3 - OUTPUT CONTRACT\\n...",\n'
    '      "1.0.0",\n'
    '      "",\n'
    '      "<tool_slug>/system_instruction.md",\n'
    "      false,\n"
    "      false\n"
    "    ]\n"
    "  ]\n"
    "}\n\n"
    "### MANDATORY RULES\n"
    "- Each Values row has exactly 8 cells matching Fields order. Never add record_uuid or field_uuid.\n"
    "- Row 1 MUST be '<tool_slug>/tool_def.json' whose File_Content is a valid JSON string with 'name', 'description', and 'parameters'.\n"
    "- 'parameters' MUST be {'type': 'object', 'properties': {...}, 'required': [...]} with NO 'additionalProperties', '$schema', '$id', or 'examples'.\n"
    "- Row 2 MUST be '<tool_slug>/system_instruction.md' whose File_Content is a comprehensive step-by-step operational markdown specification.\n"
    "- '<tool_slug>' is lowercase snake_case and never 'google_search'.\n"
    "- Leave File_Hash as an empty string; the generator computes SHA-256.\n"
    "- Output ONLY the valid Chunked-105a JSON document."
)


def build_embedded_tool_generator_doc() -> Dict[str, Any]:
    """Construct the canonical 31-field BEJSON 105 AI_Profile_v2 document for Tool_Generator."""
    profile_document_dict = ai_profiles_create(
        name="Tool_Generator",
        archetype="Chunked-105a Tool Architect",
        persona=(
            "Deterministic Chat105 tool architect that packages complete Tools/<tool_slug>/ definitions "
            "(tool_def.json + system_instruction.md) as validated Chunked-105a BEJSON chunk archives."
        ),
        instruction=TOOL_GENERATOR_SYSTEM_INSTRUCTION,
        v2=True,
        Job="Architect",
        Specialty=[
            "Chunked-105a Packaging",
            "Gemini Interactions Tool Declarations",
            "Chat105 Tools/ Architecture",
            "System Instruction Engineering",
        ],
        Starting_Temper=10,
        Stability=1,
        Irritations=[
            "unsupported schema keys",
            "missing system_instruction.md",
            "conversational filler",
            "invalid tool_def.json",
        ],
        Pleasures=[
            "Chunked-105a BEJSON containers",
            "clean OpenAPI parameter schemas",
            "structured system instructions",
            "zero-filler tool artifacts",
        ],
        Knowledge_Base=list(TOOL_GENERATOR_KNOWLEDGE_BASE),
        Knowledge_Directive=(
            "Deliver every generated Chat105 tool as a complete Chunked-105a chunk archive containing "
            "<tool_slug>/tool_def.json and <tool_slug>/system_instruction.md."
        ),
        Forbidden_Topics=[
            "Conversational filler outside JSON",
            "google_search tool name collision",
            "additionalProperties or $schema in Gemini tool parameters",
        ],
        Active=True,
        Max_Response_Tokens=8192,
        Creativity=0.2,
        Tone=["Technical", "Structured", "Direct"],
        Formality="Technical",
        Verbosity="Concise",
        Emotional_Expression_Enabled=False,
        Emotional_Expression_Intensity=0.0,
        Thinking_Supported=True,
        Code_Interpreter_Enabled=False,
        Ephemeral_Memory=True,
        Code_Parsing_Mode="Strict",
        Code_Parsing_Languages=["json", "markdown"],
        Code_Parsing_Structure_Validation=True,
        Code_Parsing_Version_Control=True,
        Avatar_Type="Emoji",
        Avatar_Source_Url="",
        Avatar_Data="🧰",
    )
    return profile_document_dict


EMBEDDED_TOOL_GENERATOR_PROFILE: Dict[str, Any] = build_embedded_tool_generator_doc()


def get_embedded_tool_generator_row() -> Dict[str, Any]:
    """Return the 31-field embedded Tool_Generator AI_Profile_v2 row dictionary."""
    return ai_profiles_row(EMBEDDED_TOOL_GENERATOR_PROFILE)


def _validate_and_normalize_tool_def(
    raw_tool_def: Dict[str, Any],
    tool_name_override: Optional[str] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Validate and sanitize a tool_def.json dictionary for Chat105's InteractionsSessionCoordinator."""
    candidate_name = str(tool_name_override or raw_tool_def.get("name") or "").strip()
    tool_slug = slugify_filename_stem(candidate_name, "generated_tool").lower()
    if tool_slug == "google_search":
        raise AIException(ERR_AI_DOCUMENT_INVALID, "Tool name 'google_search' is reserved and cannot be used.")

    tool_description = str(raw_tool_def.get("description") or "").strip()
    if not tool_description:
        tool_description = f"Chat105 structured tool: {tool_slug}"

    raw_parameters = raw_tool_def.get("parameters")
    if not isinstance(raw_parameters, dict):
        raw_parameters = {"type": "object", "properties": {}}

    cleaned_parameters = strip_unsupported_schema_keys(raw_parameters)
    if not isinstance(cleaned_parameters, dict):
        cleaned_parameters = {"type": "object", "properties": {}}
    cleaned_parameters["type"] = "object"
    if not isinstance(cleaned_parameters.get("properties"), dict):
        cleaned_parameters["properties"] = {}
    if isinstance(cleaned_parameters.get("required"), list):
        declared_property_names = set(cleaned_parameters["properties"].keys())
        cleaned_parameters["required"] = [
            str(required_name)
            for required_name in cleaned_parameters["required"]
            if str(required_name) in declared_property_names
        ]

    normalized_tool_def: Dict[str, Any] = {
        "name": tool_slug,
        "description": tool_description,
        "parameters": cleaned_parameters,
    }
    return tool_slug, normalized_tool_def


def build_chunked_105a_tool_document(
    tool_def_dict: Dict[str, Any],
    system_instruction_markdown: str,
    tool_name_override: Optional[str] = None,
    extra_files_list: Optional[List[Tuple[str, str]]] = None,
) -> Tuple[str, Dict[str, Any]]:
    """
    Build a canonical Chunked-105a ('105_Chunk') BEJSON document for a Chat105 tool, using the
    exact CLI_Chunker_105 schema. Fields and rows are minted through the Core bridge so every
    field carries a field_uuid and every row a record_uuid. Returns (tool_slug, chunk_document).
    """
    tool_slug, normalized_tool_def = _validate_and_normalize_tool_def(
        tool_def_dict,
        tool_name_override=tool_name_override,
    )
    cleaned_system_instruction = (system_instruction_markdown or "").strip()
    if not cleaned_system_instruction:
        cleaned_system_instruction = (
            "[SYSTEM_Bypass_Preambles]: TRUE\n"
            "[Output_Mode]: STRUCTURED_ARTIFACTS\n"
            "[Silence_Mandate]: ABSOLUTE_NO_FILLER\n\n"
            f"# {tool_slug.upper()} EXECUTION ENGINE\n"
            f"{normalized_tool_def['description']}\n"
        )

    file_entries_to_pack: List[Tuple[str, str]] = [
        ("tool_def.json", json.dumps(normalized_tool_def, indent=2, ensure_ascii=False) + "\n"),
        ("system_instruction.md", cleaned_system_instruction + "\n"),
    ]
    reserved_names = {"tool_def.json", "system_instruction.md"}
    for extra_filename, extra_content in extra_files_list or []:
        safe_extra_name = validate_simple_filename(extra_filename)
        if safe_extra_name not in reserved_names:
            file_entries_to_pack.append((safe_extra_name, str(extra_content)))

    chunk_document = core_new_document(
        "105a",
        CHUNK_RECORD_TYPE_105,
        CHUNKED_105_FIELD_SPECS,
        Schema_Name="Chunked-105a",
        Schema_Version="1.0.5",
        Schema_Description="Integrity Era BEJSON 105a schema for chunking single projects.",
        Chunk_Date=time.strftime("%Y-%m-%d", time.gmtime()),
        Session_Is_Mounted=False,
        Mount_Path="",
        Package_Version="1",
    )

    for target_filename, target_file_content in file_entries_to_pack:
        safe_filename = validate_simple_filename(target_filename)
        core_add_record(
            chunk_document,
            {
                "File_Name": safe_filename,
                "File_Extension": Path(safe_filename).suffix,
                "File_Content": target_file_content,
                "File_Version": "1.0.0",
                "File_Hash": core_chunk_hash_bytes(target_file_content.encode("utf-8")),
                "Relative_Path": f"{tool_slug}/{safe_filename}",
                "Is_Binary": False,
                "Is_Mounted": False,
            },
        )

    validation_errors = core_validate(chunk_document)
    if validation_errors:
        raise AIException(
            ERR_AI_DOCUMENT_INVALID,
            f"Chunked-105a tool document failed BEJSON validation: {'; '.join(validation_errors)}",
        )

    return tool_slug, chunk_document


def _extract_tool_components_from_candidate(
    candidate_json_dict: Dict[str, Any],
) -> Tuple[Dict[str, Any], str, List[Tuple[str, str]]]:
    """
    Extract (tool_def_dict, system_instruction_markdown, extra_files) from either:
      1. A chunk archive (105a / 105 / 104a / 104) whose rows carry the 8 Chunked schema columns, or
      2. A flat {"tool_def": {...}, "system_instruction": "..."} JSON object, or
      3. A direct tool_def dictionary with an embedded "system_instruction" field.
    Chunk rows are read by field name; a leading record_uuid cell is detected by row length.
    """
    declared_fields = candidate_json_dict.get("Fields")
    declared_rows = candidate_json_dict.get("Values")
    if isinstance(declared_fields, list) and isinstance(declared_rows, list):
        declared_field_names = [
            str(field_entry.get("name"))
            for field_entry in declared_fields
            if isinstance(field_entry, dict) and field_entry.get("name")
        ]
        field_name_to_column = {
            field_name: column_position
            for column_position, field_name in enumerate(declared_field_names)
        }
        content_column = field_name_to_column.get("File_Content")
        name_column = field_name_to_column.get("File_Name")
        path_column = field_name_to_column.get("Relative_Path")
        if content_column is None or (name_column is None and path_column is None):
            raise AIException(
                ERR_AI_DOCUMENT_INVALID,
                "Chunk document is missing required File_Name/Relative_Path or File_Content fields.",
            )

        extracted_tool_def: Optional[Dict[str, Any]] = None
        extracted_system_instruction = ""
        extra_files_found: List[Tuple[str, str]] = []

        for record_row in declared_rows:
            if not isinstance(record_row, list):
                continue
            column_offset = 1 if len(record_row) == len(declared_field_names) + 1 else 0

            def _read_cell(column_position: Optional[int]) -> Any:
                if column_position is None:
                    return None
                shifted_position = column_position + column_offset
                return record_row[shifted_position] if shifted_position < len(record_row) else None

            raw_file_name = str(_read_cell(name_column) or "").strip()
            if not raw_file_name:
                raw_file_name = Path(str(_read_cell(path_column) or "")).name
            base_file_name = Path(raw_file_name).name
            raw_content_value = _read_cell(content_column)

            if base_file_name == "tool_def.json":
                if isinstance(raw_content_value, dict):
                    extracted_tool_def = raw_content_value
                elif isinstance(raw_content_value, str) and raw_content_value.strip():
                    extracted_tool_def = extract_json_object_from_text(raw_content_value)
            elif base_file_name == "system_instruction.md":
                extracted_system_instruction = str(raw_content_value or "").strip()
            elif base_file_name:
                extra_files_found.append((base_file_name, str(raw_content_value or "")))

        if not isinstance(extracted_tool_def, dict):
            raise AIException(
                ERR_AI_DOCUMENT_INVALID,
                "Chunk document does not contain a valid 'tool_def.json' row.",
            )
        return extracted_tool_def, extracted_system_instruction, extra_files_found

    if isinstance(candidate_json_dict.get("tool_def"), dict):
        tool_def_part = dict(candidate_json_dict["tool_def"])
        system_instruction_part = str(
            candidate_json_dict.get("system_instruction")
            or candidate_json_dict.get("system_instruction_md")
            or tool_def_part.pop("system_instruction", "")
            or ""
        ).strip()
        return tool_def_part, system_instruction_part, []

    if "name" in candidate_json_dict and ("parameters" in candidate_json_dict or "description" in candidate_json_dict):
        copied_candidate = dict(candidate_json_dict)
        embedded_system_instruction = str(
            copied_candidate.pop("system_instruction", "")
            or copied_candidate.pop("system_instruction_md", "")
            or ""
        ).strip()
        return copied_candidate, embedded_system_instruction, []

    raise AIException(
        ERR_AI_DOCUMENT_INVALID,
        "Model response is neither a chunk archive nor a valid tool_def payload.",
    )


def locate_cli_chunker_directory(explicit_chunker_dir: Optional[Path | str] = None) -> Path:
    """
    Resolve the CLI_Chunker_105 directory: explicit argument, then $CLI_CHUNKER_105_DIR,
    then a sibling 'CLI_Chunker_105' folder next to the Chat105 repository root.
    """
    repository_root = Path(__file__).resolve().parent.parent.parent
    candidate_directories: List[Path] = []
    if explicit_chunker_dir:
        candidate_directories.append(Path(explicit_chunker_dir).expanduser())
    environment_override = os.environ.get(CLI_CHUNKER_DIR_ENV_VAR)
    if environment_override:
        candidate_directories.append(Path(environment_override).expanduser())
    candidate_directories.append(repository_root.parent / CLI_CHUNKER_DIRNAME)

    for candidate_directory in candidate_directories:
        if (candidate_directory / "CLI_Chunker.py").is_file() and (candidate_directory / "lib").is_dir():
            return candidate_directory.resolve()
    raise AIException(
        ERR_AI_DOCUMENT_INVALID,
        "CLI_Chunker_105 not found; searched: "
        + ", ".join(str(searched_directory) for searched_directory in candidate_directories),
    )


def load_cli_chunker_module(explicit_chunker_dir: Optional[Path | str] = None) -> ModuleType:
    """Load CLI_Chunker.py from CLI_Chunker_105 by file path (its own ./lib is used for Core)."""
    chunker_directory = locate_cli_chunker_directory(explicit_chunker_dir)
    module_spec = importlib.util.spec_from_file_location(
        "cli_chunker_105_runtime",
        chunker_directory / "CLI_Chunker.py",
    )
    if module_spec is None or module_spec.loader is None:
        raise AIException(ERR_AI_DOCUMENT_INVALID, f"Cannot load CLI_Chunker.py from {chunker_directory}")
    chunker_module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(chunker_module)
    return chunker_module


def parse_and_build_tool_from_response(
    raw_response_text: str,
    tools_directory_path: Path | str,
    tool_name_override: Optional[str] = None,
    save_chunk_path: Optional[Path | str] = None,
    chunker_dir: Optional[Path | str] = None,
) -> Tuple[Path, Dict[str, Any], Dict[str, Any]]:
    """
    Parse an AI tool response into a canonical Chunked-105a document, save it as a chunk archive,
    restore it into Chat105's Tools/<tool_slug>/ with CLI_Chunker_105's run_unchunk, and verify
    discovery with InteractionsSessionCoordinator.
    Returns (tool_folder_path, chunk_document, discovered_tool_entry).
    """
    parsed_json_candidate = extract_json_object_from_text(raw_response_text)
    tool_def_dict, system_instruction_markdown, extra_files_list = _extract_tool_components_from_candidate(
        parsed_json_candidate
    )
    tool_slug, canonical_chunk_doc = build_chunked_105a_tool_document(
        tool_def_dict=tool_def_dict,
        system_instruction_markdown=system_instruction_markdown,
        tool_name_override=tool_name_override,
        extra_files_list=extra_files_list,
    )

    chunker_module = load_cli_chunker_module(chunker_dir)
    target_tools_root = Path(tools_directory_path).resolve()
    target_tools_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="chat105_tool_chunk_") as scratch_directory:
        if save_chunk_path is not None:
            chunk_file_path = Path(save_chunk_path).resolve()
            chunk_file_path.parent.mkdir(parents=True, exist_ok=True)
        else:
            chunk_file_path = Path(scratch_directory) / f"Chunked_{tool_slug}.105a.bejson"
        core_save(chunk_file_path, canonical_chunk_doc)
        _MODULE_LOGGER.info("Saved Chunked-105a tool archive to %s", chunk_file_path)

        restored_output_path = chunker_module.run_unchunk(
            str(chunk_file_path),
            destination=str(target_tools_root),
        )

    if restored_output_path is None:
        raise AIException(ERR_AI_DOCUMENT_INVALID, f"CLI_Chunker_105 failed to restore tool '{tool_slug}'.")

    tool_folder_path = target_tools_root / tool_slug
    for required_file_name in ("tool_def.json", "system_instruction.md"):
        if not (tool_folder_path / required_file_name).is_file():
            raise AIException(
                ERR_AI_DOCUMENT_INVALID,
                f"Restored tool '{tool_slug}' is missing {required_file_name} in {tool_folder_path}.",
            )

    session_coordinator = InteractionsSessionCoordinator(target_tools_root)
    discovered_tool_entry = session_coordinator.get_tool(tool_slug)
    if not discovered_tool_entry:
        raise AIException(
            ERR_AI_DOCUMENT_INVALID,
            f"Restored tool '{tool_slug}' was not discovered by InteractionsSessionCoordinator in {target_tools_root}.",
        )

    _MODULE_LOGGER.info("Restored and verified Chat105 tool '%s' in %s", tool_slug, tool_folder_path)
    return tool_folder_path, canonical_chunk_doc, discovered_tool_entry
