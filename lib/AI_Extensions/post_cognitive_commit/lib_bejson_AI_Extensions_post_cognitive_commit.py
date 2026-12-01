# @bejson:mod id=ai_extensions_post_cognitive_commit deps=ai_core_plugin_base,ai_extensions_cognitive_adapter
"""
Library:         lib_bejson_AI_Extensions_post_cognitive_commit.py
Family:          AI_Extensions
Module Purpose:  Post-stage plugin (priority 60, after post_think_stripper at 50): commits <cognitive_episode>
                 tags via mfdb_core_add_entity_record_105 and appends an AuditLog WRITE entry.
Version:         1.0.0
Release_Version: 310
Date:            2026-11-30
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   7a1b4c2d-9e3f-4a12-8b56-1c2d3e4f5a05
"""
from __future__ import annotations

import re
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
    sanitize_cognitive_text,
)

VERSION = "1.0.0"
_EPISODE_RE = re.compile(r"<cognitive_episode>(.*?)</cognitive_episode>", re.DOTALL | re.IGNORECASE)


class PostCognitiveCommitPlugin(BasePlugin):
    plugin_id = "post_cognitive_commit"
    stage = "post"

    def process(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        text = payload.get("text")
        config_dir = payload.get("config_dir")
        if not isinstance(text, str) or not config_dir:
            return payload
        gate = load_cognitive_gate(config_dir)
        if not gate["enabled"] or not gate["write_episodic_memory"]:
            return payload
        matches = _EPISODE_RE.findall(text)
        if not matches:
            return payload
        adapter = CognitiveMFDB105Adapter.from_gate(gate, base_dir=payload.get("context_dir"))
        if adapter is None:
            return payload
        agent_alias = str(payload.get("agent_id") or gate["active_agent_id"]).strip()
        agent_uuid = adapter.uuid_of("AgentProfile", agent_alias)
        if not agent_uuid:
            return payload
        existing = adapter.read_entity_105("EpisodicMemory")
        next_num = len(existing) + 1001
        for idx, body in enumerate(matches):
            desc = sanitize_cognitive_text(body)
            if not desc:
                continue
            mem_id = f"EP-{next_num + idx}"
            # Exact live-verified column order: memory_id, agent_id_fk, timestamp, event_description, importance_score, embedding_vector
            adapter.add_record_105(
                "EpisodicMemory",
                [mem_id, agent_uuid, adapter.now_iso_utc(), desc, 0.80, []],
            )
        if gate["write_audit_log"]:
            adapter.append_audit_log(agent_uuid, "WRITE", "data/episodic_memory.bejson")
        cleaned = _EPISODE_RE.sub("", text).strip()
        return {**payload, "text": cleaned}
