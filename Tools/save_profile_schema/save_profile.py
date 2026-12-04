#!/usr/bin/env python3
"""
save_profile.py | Create, Validate, and Save AI_Profile_v3 into Chat105/profiles/
Version: 1.0.0 | Date Created: 2026-12-04
Author Credit: Elton Boehnen · boehnenelton2024@gmail.com
License: PolyForm-Noncommercial-1.0.0
"""

import argparse
import json
import sys
from pathlib import Path

CHAT105_ROOT = Path(__file__).resolve().parents[2]
PROFILES_DIR = CHAT105_ROOT / "profiles"
LIB_AI_CORE = CHAT105_ROOT / "lib" / "AI_Core"
if str(LIB_AI_CORE) not in sys.path:
    sys.path.insert(0, str(LIB_AI_CORE))

from lib_bejson_AI_Core_profiles import ai_profiles_create, ai_profiles_save  # noqa: E402


def save_profile_file(
    filename: str,
    name: str,
    archetype: str,
    persona: str,
    system_instruction: str,
    temperature: float = 0.7,
    structured_thoughts_enabled: bool = False,
) -> dict:
    """Create, validate, and atomically save an AI_Profile_v3 file into Chat105/profiles/."""
    safe_name = Path(filename).name
    if not safe_name.endswith(".105.bejson"):
        safe_name = f"{safe_name}.105.bejson"
    target_path = PROFILES_DIR / safe_name
    profile_doc = ai_profiles_create(
        name,
        archetype,
        persona,
        system_instruction,
        Temperature=temperature,
        Structured_Thoughts_Enabled=structured_thoughts_enabled,
    )
    ai_profiles_save(profile_doc, target_path)
    return {"saved": True, "path": str(target_path)}


def main() -> int:
    cli_parser = argparse.ArgumentParser(description="Save AI_Profile_v3 to Chat105/profiles/")
    cli_parser.add_argument("--filename", required=True)
    cli_parser.add_argument("--name", required=True)
    cli_parser.add_argument("--archetype", required=True)
    cli_parser.add_argument("--persona", required=True)
    cli_parser.add_argument("--system-instruction", required=True)
    cli_parser.add_argument("--temperature", type=float, default=0.7)
    cli_parser.add_argument("--structured-thoughts", action="store_true")
    cli_args = cli_parser.parse_args()

    save_result = save_profile_file(
        cli_args.filename,
        cli_args.name,
        cli_args.archetype,
        cli_args.persona,
        cli_args.system_instruction,
        temperature=cli_args.temperature,
        structured_thoughts_enabled=cli_args.structured_thoughts,
    )
    print(json.dumps(save_result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
