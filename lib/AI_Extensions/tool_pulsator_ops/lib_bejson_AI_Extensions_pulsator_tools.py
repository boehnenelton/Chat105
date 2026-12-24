"""
Library:         lib_bejson_AI_Extensions_pulsator_tools.py
Family:          AI_Extensions
Module Purpose:  Flat /v1beta/interactions Pulsator tool declarations and handlers wired to
                 Lib_PY/Pulsator (105SF bus + read-only 105a killswitch inspection).
Version:         1.0.0
Release_Version: 320
Date:            2026-12-15
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   063602e0-1d53-4cff-8ca1-3cbee27eaa41
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List

VERSION = "2.3.1"
_LOGGER = logging.getLogger("lib_bejson_AI_Extensions_pulsator_tools")

PULSATOR_TOOL_NAMES = frozenset({
    "pulsator_status",
    "pulsator_dispatch_signal",
    "pulsator_enqueue_task",
    "pulsator_list_tasks",
})


def build_pulsator_tool_declarations() -> List[Dict[str, Any]]:
    """Return flat /v1beta/interactions function tool declarations for Pulsator."""
    return [
        {
            "type": "function",
            "name": "pulsator_status",
            "description": "Read current Pulsator 105SF bus status, active channels, pending queues, and killswitch mode.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
        {
            "type": "function",
            "name": "pulsator_dispatch_signal",
            "description": "Dispatch a signal on the Pulsator 105SF bus to a target channel such as ai_core or automation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_channel": {"type": "string"},
                    "signal_type": {"type": "string"},
                    "message": {"type": "string"},
                },
                "required": ["target_channel", "signal_type", "message"],
            },
        },
        {
            "type": "function",
            "name": "pulsator_enqueue_task",
            "description": "Enqueue a prioritized task on the Pulsator 105SF TaskQueue for a target channel.",
            "parameters": {
                "type": "object",
                "properties": {
                    "channel_key": {"type": "string"},
                    "action": {"type": "string"},
                    "summary": {"type": "string"},
                    "priority": {"type": "integer"},
                },
                "required": ["channel_key", "action", "summary"],
            },
        },
        {
            "type": "function",
            "name": "pulsator_list_tasks",
            "description": "List Pulsator TaskQueue and PausedTask records, optionally filtered by channel or status.",
            "parameters": {
                "type": "object",
                "properties": {
                    "channel_key": {"type": "string"},
                    "status": {"type": "string"},
                },
            },
        },
    ]


def handle_pulsator_tool_call(
    tool_name: str,
    arguments: Dict[str, Any],
    *,
    bus: Any,
    killswitch: Any,
    default_source_channel: str = "chat105",
) -> Dict[str, Any]:
    """Execute a flat Pulsator tool call safely against PulsatorBus + KillswitchGuard."""
    args = arguments if isinstance(arguments, dict) else {}
    try:
        if tool_name == "pulsator_status":
            return {"ok": True, "snapshot": bus.status_snapshot(killswitch)}

        if tool_name == "pulsator_dispatch_signal":
            target = str(args.get("target_channel") or "").strip()
            sig_type = str(args.get("signal_type") or "CHAT_SIGNAL").strip()
            message = str(args.get("message") or "").strip()
            if not target or not message:
                return {"ok": False, "error": "target_channel and message are required"}
            if bus.get_channel(default_source_channel) is None:
                bus.register_channel(default_source_channel, "chat", interval_sec=10, status="ACTIVE")
            sig_uuid = bus.dispatch_signal(
                default_source_channel,
                sig_type,
                {"message": message, "origin": default_source_channel},
                target_channel_key=target,
            )
            return {"ok": True, "signal_uuid": sig_uuid, "target_channel": target}

        if tool_name == "pulsator_enqueue_task":
            channel = str(args.get("channel_key") or "").strip()
            action = str(args.get("action") or "").strip()
            summary = str(args.get("summary") or "").strip()
            priority = int(args.get("priority", 5))
            if not channel or not action:
                return {"ok": False, "error": "channel_key and action are required"}
            task_uuid = bus.enqueue_task(
                {"action": action, "summary": summary, "origin": default_source_channel},
                channel_key=channel,
                priority=priority,
            )
            return {"ok": True, "task_uuid": task_uuid, "channel_key": channel}

        if tool_name == "pulsator_list_tasks":
            ch = str(args.get("channel_key") or "").strip() or None
            st = str(args.get("status") or "").strip() or None
            return {
                "ok": True,
                "tasks": bus.list_tasks(channel_key=ch, status=st, limit=25),
                "paused_tasks": bus.list_paused_tasks(),
            }

        return {"ok": False, "error": f"Unknown pulsator tool: {tool_name}"}
    except Exception as exc:
        _LOGGER.warning("Pulsator tool %s failed: %s", tool_name, exc)
        out: Dict[str, Any] = {"ok": False, "error": str(exc)}
        if hasattr(exc, "code"):
            out["error_code"] = getattr(exc, "code")
        return out
