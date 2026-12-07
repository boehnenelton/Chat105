"""
Library:         chat_session_logger.py
Family:          Chat105
Module Purpose:  Thin Chat105 facade re-exporting the AI_Core physical BEJSON 105a session
                 logger (lib_bejson_AI_Core_session_logger.py) to maintain separation of concerns.
Architecture:    BEJSON 105a Integrity Era (ResilientPIDLock + bejson_core_add_record_105 + atomic_write).
Version:         2.0.0
Release_Version: 311
Date Created:    2026-12-04
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
License:         PolyForm-Noncommercial-1.0.0
RELATIONAL_ID:   a6e4c19d-3f8b-42d1-9e6a-7b1c2d3e4f5a
"""
from __future__ import annotations

import sys
from pathlib import Path

_CURRENT_DIR = Path(__file__).resolve().parent
_AI_CORE_DIR = _CURRENT_DIR / "AI_Core"
if str(_AI_CORE_DIR) not in sys.path:
    sys.path.insert(0, str(_AI_CORE_DIR))

from lib_bejson_AI_Core_session_logger import (  # noqa: E402, F401
    CHAT_LOG_RECORDS_TYPE,
    CHAT_LOG_SCHEMA_FIELDS,
    SessionLogExtensionParser,
    append_session_chat_log,
    create_session_chat_log_document,
    list_history_scopes,
    list_history_sessions,
    profile_slug_from_filename,
    read_session_chat_logs,
    resolve_session_dir,
    resolve_session_log_path,
    sanitize_path_segment,
)
