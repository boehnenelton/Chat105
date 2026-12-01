# @bejson:mod id=ai_extensions_pre_cognitive_hydrate deps=ai_core_plugin_base,ai_extensions_cognitive_adapter
"""
Library:         lib_bejson_AI_Extensions_pre_cognitive_hydrate.py
Family:          AI_Extensions
Module Purpose:  Pre-stage plugin (priority 20): flips active agent status to Active, prunes expired WorkingMemory,
                 and logs an out-of-band AuditLog READ entry when cognitive_core_gate is enabled.
Version:         1.0.0
Release_Version: 310
Date:            2026-11-30
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   7a1b4c2d-9e3f-4a12-8b56-1c2d3e4f5a04
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict

_EXT_ROOT = Path(__file__).resolve().parent.parent
for _p in (_EXT_ROOT / "cognitive_core_adapter", _EXT_ROOT.parent / "AI_Core"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from lib_bejson_AI_Core_plugin_base import BasePlugin  # noqa: E402
from lib_bejson_AI_Extensions_cognitive_adapter import (  # noqa: E402
    CognitiveMFDB105Adapter,
    load_cognitive_gate,
)

VERSION = "1.0.0"


class PreCognitiveHydratePlugin(BasePlugin):
    plugin_id = "pre_cognitive_hydrate"
    stage = "pre"

    def process(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        config_dir = payload.get("config_dir")
        if not config_dir:
            return payload
        gate = load_cognitive_gate(config_dir)
        if not gate["enabled"]:
            return payload
        adapter = CognitiveMFDB105Adapter.from_gate(gate, base_dir=payload.get("context_dir"))
        if adapter is None:
            return payload
        agent_alias = str(payload.get("agent_id") or gate["active_agent_id"]).strip()
        agent_uuid = adapter.uuid_of("AgentProfile", agent_alias)
        if not agent_uuid:
            return payload
        adapter.update_cell_105("AgentProfile", agent_uuid, "status", "Active")
        if gate["enforce_working_ttl"] and gate["write_working_memory"]:
            for row in adapter.read_entity_105("WorkingMemory"):
                if row.get("agent_id_fk") == agent_uuid and adapter.is_expired_utc(row.get("expires_at")):
                    adapter.delete_record_105("WorkingMemory", row["record_uuid"])
        if gate["write_audit_log"]:
            adapter.append_audit_log(agent_uuid, "READ", "Agentic_Cognitive_Core")
        return payload
