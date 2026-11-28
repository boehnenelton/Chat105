"""
Library:         lib_bejson_AI_Extensions_errors.py
Family:          AI_Extensions
Description:     Canonical error-code registry (760-769) for the AI_Extensions 105 library family.
Version:         1.0.0
Release_Version: 301
Date:            2026-11-24
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
RELATIONAL_ID:   8203bb84-a1d5-437d-a0aa-34e111834f43
License:         PolyForm-Noncommercial-1.0.0
"""
from __future__ import annotations
from typing import Dict

VERSION = "1.3.2"

E_AI_EXT_PROFILE_INVALID = 760  # AI profile extension failed schema or v2 contract validation
E_AI_EXT_PARSER_REJECTED = 761  # Embedded profile parser failed static AST/regex security validation
E_AI_EXT_FINGERPRINT_UNAPPROVED = 762  # Embedded parser/renderer SHA-256 fingerprint not in approved list
E_AI_EXT_RUNTIME_TIMEOUT = 763  # Isolated parser execution exceeded wall-clock timeout
E_AI_EXT_SANDBOX_BUILD_FAILED = 764  # Browser iframe sandbox srcdoc generation failed

ERROR_NAMES: Dict[int, str] = {
    760: "E_AI_EXT_PROFILE_INVALID",
    761: "E_AI_EXT_PARSER_REJECTED",
    762: "E_AI_EXT_FINGERPRINT_UNAPPROVED",
    763: "E_AI_EXT_RUNTIME_TIMEOUT",
    764: "E_AI_EXT_SANDBOX_BUILD_FAILED",
}
