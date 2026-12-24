"""
Library:         lib_bejson_Pulsator_schemas.py
Family:          Pulsator
Module Purpose:  Canonical BEJSON 105SF control-plane bus schema (6 entities, strict 4+2N keys)
                 and BEJSON 105a fail-closed killswitch schema (primitive-only fields).
Format_Scope:    105SF | 105a
Version:         1.0.0
Release_Version: 320
Date:            2026-12-15
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   063602e0-1d53-4cff-8ca1-3cbee27eaa41
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, FrozenSet, Tuple

from lib_bejson_Pulsator_errors import E_PULSATOR_CORE_NOT_FOUND, PulsatorError

VERSION = "2.3.1"

BUS_ENTITIES: Tuple[str, ...] = (
    "PulseChannel",
    "SessionRecord",
    "SignalDispatch",
    "TaskQueue",
    "PausedTask",
    "HeartbeatLog",
)

KILLSWITCH_RECORD_TYPE = "KillswitchRule"

KILLSWITCH_MODES: FrozenSet[str] = frozenset({"RUN", "PAUSE", "HALT"})
CHANNEL_STATUSES: FrozenSet[str] = frozenset({"IDLE", "ACTIVE", "PAUSED", "ERROR", "DISABLED"})
SESSION_STATES: FrozenSet[str] = frozenset({"ACTIVE", "PAUSED", "EXPIRED", "CLOSED"})
SIGNAL_STATUSES: FrozenSet[str] = frozenset({"PENDING", "DELIVERED", "PROCESSED", "FAILED"})
TASK_STATUSES: FrozenSet[str] = frozenset({"PENDING", "IN_PROGRESS", "PAUSED", "COMPLETED", "FAILED", "CANCELLED"})
HEARTBEAT_OUTCOMES: FrozenSet[str] = frozenset({"OK", "SKIPPED_PAUSED", "SKIPPED_HALTED", "IDLE", "ERROR"})


def resolve_core_dir() -> Path:
    """Locate sibling Lib_PY/Core or ADMIN_LIBRARIES_105/Lib_PY/Core."""
    sibling = Path(__file__).resolve().parent.parent / "Core"
    if (sibling / "lib_bejson_Core_bejson_core.py").is_file():
        return sibling
    env_root = os.environ.get("ADMIN_LIBRARIES_105", "").strip()
    if env_root:
        candidate = Path(env_root) / "Lib_PY" / "Core"
        if (candidate / "lib_bejson_Core_bejson_core.py").is_file():
            return candidate
    raise PulsatorError(E_PULSATOR_CORE_NOT_FOUND, "Unable to locate Lib_PY/Core")


def _import_core():
    core_dir = resolve_core_dir()
    if str(core_dir) not in sys.path:
        sys.path.insert(0, str(core_dir))
    import lib_bejson_Core_bejson_core as core  # type: ignore

    return core


def utc_now_iso() -> str:
    """Return canonical UTC ISO-8601 timestamp string."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def create_pulsator_bus_105sf() -> Dict[str, Any]:
    """Create an empty, validated BEJSON 105SF Pulsator control-plane document.

    All field_uuids are freshly stamped via sf_core_define_field().
    """
    core = _import_core()
    df = core.sf_core_define_field

    entities: Dict[str, list] = {
        "PulseChannel": [
            df("channel_key", "string"),
            df("domain", "string"),
            df("interval_sec", "integer"),
            df("status", "string"),
            df("last_tick_utc", "string"),
            df("last_error", "string"),
        ],
        "SessionRecord": [
            df("session_key", "string"),
            df("channel_fk", "string", fk_target_entity="PulseChannel", fk_on_delete="cascade"),
            df("owner_pid", "integer"),
            df("started_utc", "string"),
            df("expires_utc", "string"),
            df("state", "string"),
        ],
        "SignalDispatch": [
            df("signal_key", "string"),
            df("source_channel_fk", "string", fk_target_entity="PulseChannel", fk_on_delete="restrict"),
            df("target_channel_fk", "string", fk_target_entity="PulseChannel", fk_on_delete="null"),
            df("signal_type", "string"),
            df("payload", "object"),
            df("status", "string"),
            df("dispatched_utc", "string"),
        ],
        "TaskQueue": [
            df("task_key", "string"),
            df("signal_fk", "string", fk_target_entity="SignalDispatch", fk_on_delete="null"),
            df("channel_fk", "string", fk_target_entity="PulseChannel", fk_on_delete="null"),
            df("priority", "integer"),
            df("task_spec", "object"),
            df("status", "string"),
            df("updated_utc", "string"),
        ],
        "PausedTask": [
            df("pause_key", "string"),
            df("task_fk", "string", fk_target_entity="TaskQueue", fk_on_delete="cascade"),
            df("reason", "string"),
            df("resume_after_utc", "string"),
            df("checkpoint", "object"),
        ],
        "HeartbeatLog": [
            df("channel_fk", "string", fk_target_entity="PulseChannel", fk_on_delete="cascade"),
            df("tick_utc", "string"),
            df("outcome", "string"),
            df("duration_ms", "integer"),
            df("summary", "string"),
        ],
    }
    return core.sf_core_create_document(entities, format_version="105SF", validate=True)


def create_killswitch_105a(
    *,
    default_mode: str = "RUN",
    updated_by: str = "system_init",
    reason: str = "Initial killswitch baseline",
) -> Dict[str, Any]:
    """Create a validated BEJSON 105a killswitch document (primitive fields only)."""
    if default_mode not in KILLSWITCH_MODES:
        raise ValueError(f"Invalid killswitch mode: {default_mode}")
    core = _import_core()
    doc = core.bejson_core_create_105a(
        KILLSWITCH_RECORD_TYPE,
        fields=[],
        values=[],
        Schema_Name="Pulsator_Killswitch",
        Schema_Version="1.0.0",
        Fail_Closed=True,
    )
    core.bejson_core_define_field(doc, "scope", "string")
    core.bejson_core_define_field(doc, "armed", "boolean")
    core.bejson_core_define_field(doc, "mode", "string")
    core.bejson_core_define_field(doc, "reason", "string")
    core.bejson_core_define_field(doc, "updated_utc", "string")
    core.bejson_core_define_field(doc, "updated_by", "string")

    core.bejson_core_add_record_105(
        doc,
        ["GLOBAL", default_mode != "RUN", default_mode, reason, utc_now_iso(), updated_by],
    )
    return doc
