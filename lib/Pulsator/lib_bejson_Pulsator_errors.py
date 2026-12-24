"""
Library:         lib_bejson_Pulsator_errors.py
Family:          Pulsator
Module Purpose:  Pulsator family numeric error codes (670-699), named constants, and PulsatorError.
Architecture:    BEJSON 105SF/105a control-plane library tier. Zero dependency on AI_Core or Automation.
Version:         1.0.0
Release_Version: 320
Date:            2026-12-15
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   063602e0-1d53-4cff-8ca1-3cbee27eaa41

Range claim: 670-699 (free per libraries_105 AGENTS.md section 6.9: free = 190-199, 670+).
"""
from __future__ import annotations

from typing import Dict, Optional

VERSION = "2.3.1"

# ---------------------------------------------------------------------------
# Pulsator family error codes (670-699)
# ---------------------------------------------------------------------------
E_PULSATOR_KILLSWITCH_HALTED = 670      # killswitch mode is HALT or PAUSE for requested scope
E_PULSATOR_KILLSWITCH_CORRUPT = 671     # killswitch file missing, unreadable, or failed 105a validation (fail-closed)
E_PULSATOR_BUS_INVALID = 672            # 105SF bus document failed structural or domain validation
E_PULSATOR_CHANNEL_NOT_FOUND = 673      # requested PulseChannel key or UUID does not exist
E_PULSATOR_LOCK_TIMEOUT = 674           # ResilientPIDLock could not be acquired in time
E_PULSATOR_HANDLER_FAILED = 675         # registered tick/signal handler raised an exception
E_PULSATOR_TASK_NOT_FOUND = 676         # requested TaskQueue record not found
E_PULSATOR_PAUSED_TASK_NOT_FOUND = 677  # requested PausedTask record not found
E_PULSATOR_SIGNAL_INVALID = 678         # invalid signal payload, status, or target channel
E_PULSATOR_WRITE_FAILED = 679           # atomic write failed to commit
E_PULSATOR_CORE_NOT_FOUND = 680         # Lib_PY/Core could not be resolved
# 681-699 reserved for future Pulsator family expansion.

ERROR_NAMES: Dict[int, str] = {
    670: "E_PULSATOR_KILLSWITCH_HALTED",
    671: "E_PULSATOR_KILLSWITCH_CORRUPT",
    672: "E_PULSATOR_BUS_INVALID",
    673: "E_PULSATOR_CHANNEL_NOT_FOUND",
    674: "E_PULSATOR_LOCK_TIMEOUT",
    675: "E_PULSATOR_HANDLER_FAILED",
    676: "E_PULSATOR_TASK_NOT_FOUND",
    677: "E_PULSATOR_PAUSED_TASK_NOT_FOUND",
    678: "E_PULSATOR_SIGNAL_INVALID",
    679: "E_PULSATOR_WRITE_FAILED",
    680: "E_PULSATOR_CORE_NOT_FOUND",
}


class PulsatorError(RuntimeError):
    """Structured exception carrying a Pulsator numeric error code (670-699)."""

    def __init__(self, code: int, message: str, *, detail: Optional[str] = None) -> None:
        self.code = int(code)
        self.name = ERROR_NAMES.get(self.code, f"E_PULSATOR_{self.code}")
        self.detail = detail
        full = f"[{self.code} {self.name}] {message}"
        if detail:
            full = f"{full} ({detail})"
        super().__init__(full)
