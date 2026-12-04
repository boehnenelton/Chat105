#!/usr/bin/env python3
"""
validate_profile.py | AI_Profile_v3 Schema Validator Tool for Chat105
Version: 1.0.0 | Date Created: 2026-12-04
Author Credit: Elton Boehnen · boehnenelton2024@gmail.com
License: PolyForm-Noncommercial-1.0.0
"""

import argparse
import json
import sys
from pathlib import Path

CHAT105_ROOT = Path(__file__).resolve().parents[2]
LIB_AI_CORE = CHAT105_ROOT / "lib" / "AI_Core"
if str(LIB_AI_CORE) not in sys.path:
    sys.path.insert(0, str(LIB_AI_CORE))

from lib_bejson_AI_Core_core_bridge import core_load  # noqa: E402
from lib_bejson_AI_Core_profiles import ai_profiles_problems  # noqa: E402
from lib_bejson_AI_Core_profile_extensions import ai_profile_ext_validate  # noqa: E402
from lib_bejson_AI_Core_profiles_agents import ai_profile_agents_validate  # noqa: E402


def validate_profile_file(profile_path: str) -> dict:
    """Validate an AI_Profile_v3 BEJSON 105 file across Core, Extensions, and Agents."""
    target_path = Path(profile_path)
    if not target_path.is_file():
        return {"valid": False, "errors": [f"File not found: {profile_path}"]}
    profile_doc = core_load(target_path)
    problems = (
        ai_profiles_problems(profile_doc)
        + ai_profile_ext_validate(profile_doc)
        + ai_profile_agents_validate(profile_doc)
    )
    return {"valid": len(problems) == 0, "errors": problems}


def main() -> int:
    cli_parser = argparse.ArgumentParser(description="Validate AI_Profile_v3 BEJSON 105 file")
    cli_parser.add_argument("--profile-path", required=True, help="Path to .105.bejson profile")
    cli_args = cli_parser.parse_args()
    validation_result = validate_profile_file(cli_args.profile_path)
    print(json.dumps(validation_result, indent=2))
    return 0 if validation_result["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
