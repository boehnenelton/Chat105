"""
Library:         lib_bejson_AI_Extensions_pre_pulsator_inbox.py
Family:          AI_Extensions
Module Purpose:  Pre-stage plugin (priority 25): hydrates pending Pulsator 105SF SignalDispatch
                 items targeted at the active chat channel into payload['pulsator_inbox'].
Version:         1.0.0
Release_Version: 320
Date:            2026-12-15
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   063602e0-1d53-4cff-8ca1-3cbee27eaa41
"""
from __future__ import annotations

import importlib
import logging
import sys
from pathlib import Path
from typing import Any, Dict

_LIB_PY = Path(__file__).resolve().parent.parent.parent
_AI_CORE = _LIB_PY / "AI_Core"
if str(_AI_CORE) not in sys.path:
    sys.path.insert(0, str(_AI_CORE))

from lib_bejson_AI_Core_plugin_base import BasePlugin  # noqa: E402

VERSION = "2.3.1"
_LOGGER = logging.getLogger("lib_bejson_AI_Extensions_pre_pulsator_inbox")


def _load_pulsator_core() -> Any:
    pulsator_dir = _LIB_PY / "Pulsator"
    if str(pulsator_dir) not in sys.path:
        sys.path.insert(0, str(pulsator_dir))
    return importlib.import_module("lib_bejson_Pulsator_core")


class PrePulsatorInboxPlugin(BasePlugin):
    plugin_id = "pre_pulsator_inbox"
    stage = "pre"

    def process(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        bus_path = payload.get("pulsator_bus_path")
        if not bus_path:
            return payload
        p_bus = Path(bus_path)
        if not p_bus.is_file():
            return payload

        channel_key = str(payload.get("pulsator_channel") or "chat105").strip()
        try:
            pcore = _load_pulsator_core()
            bus = pcore.PulsatorBus(p_bus)
            pending = bus.list_signals(target_channel_key=channel_key, status="PENDING", limit=10)

            ks_mode = "UNKNOWN"
            ks_path = payload.get("pulsator_killswitch_path")
            if ks_path:
                ks_mode, _ = pcore.KillswitchGuard(ks_path).check(channel_key)

            payload["pulsator_inbox"] = {
                "channel_key": channel_key,
                "killswitch_mode": ks_mode,
                "pending_signals": pending,
                "pending_count": len(pending),
            }
        except Exception as exc:
            _LOGGER.warning("pre_pulsator_inbox skipped due to error: %s", exc)
        return payload
