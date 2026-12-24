"""
Library:         __init__.py
Family:          Pulsator
Module Purpose:  Public exports for the BEJSON 105SF/105a Pulsator heartbeat, signal bus,
                 and fail-closed killswitch library family.
Version:         1.0.0
Release_Version: 320
Date:            2026-12-15
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   063602e0-1d53-4cff-8ca1-3cbee27eaa41
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from lib_bejson_Pulsator_errors import (  # noqa: E402, F401
    ERROR_NAMES,
    E_PULSATOR_BUS_INVALID,
    E_PULSATOR_CHANNEL_NOT_FOUND,
    E_PULSATOR_CORE_NOT_FOUND,
    E_PULSATOR_HANDLER_FAILED,
    E_PULSATOR_KILLSWITCH_CORRUPT,
    E_PULSATOR_KILLSWITCH_HALTED,
    E_PULSATOR_LOCK_TIMEOUT,
    E_PULSATOR_PAUSED_TASK_NOT_FOUND,
    E_PULSATOR_SIGNAL_INVALID,
    E_PULSATOR_TASK_NOT_FOUND,
    E_PULSATOR_WRITE_FAILED,
    PulsatorError,
)
from lib_bejson_Pulsator_schemas import (  # noqa: E402, F401
    BUS_ENTITIES,
    CHANNEL_STATUSES,
    HEARTBEAT_OUTCOMES,
    KILLSWITCH_MODES,
    SESSION_STATES,
    SIGNAL_STATUSES,
    TASK_STATUSES,
    create_killswitch_105a,
    create_pulsator_bus_105sf,
)
from lib_bejson_Pulsator_validator import (  # noqa: E402, F401
    validate_killswitch_doc,
    validate_killswitch_file,
    validate_pulsator_bus_doc,
    validate_pulsator_bus_file,
)
from lib_bejson_Pulsator_core import (  # noqa: E402, F401
    KillswitchGuard,
    PulsatorBus,
    PulseRunner,
    PulseTickResult,
)

VERSION = "2.3.1"

__all__ = [
    "VERSION",
    "ERROR_NAMES",
    "PulsatorError",
    "E_PULSATOR_KILLSWITCH_HALTED",
    "E_PULSATOR_KILLSWITCH_CORRUPT",
    "E_PULSATOR_BUS_INVALID",
    "E_PULSATOR_CHANNEL_NOT_FOUND",
    "E_PULSATOR_LOCK_TIMEOUT",
    "E_PULSATOR_HANDLER_FAILED",
    "E_PULSATOR_TASK_NOT_FOUND",
    "E_PULSATOR_PAUSED_TASK_NOT_FOUND",
    "E_PULSATOR_SIGNAL_INVALID",
    "E_PULSATOR_WRITE_FAILED",
    "E_PULSATOR_CORE_NOT_FOUND",
    "BUS_ENTITIES",
    "KILLSWITCH_MODES",
    "CHANNEL_STATUSES",
    "SESSION_STATES",
    "SIGNAL_STATUSES",
    "TASK_STATUSES",
    "HEARTBEAT_OUTCOMES",
    "create_pulsator_bus_105sf",
    "create_killswitch_105a",
    "validate_pulsator_bus_doc",
    "validate_pulsator_bus_file",
    "validate_killswitch_doc",
    "validate_killswitch_file",
    "KillswitchGuard",
    "PulsatorBus",
    "PulseRunner",
    "PulseTickResult",
]
