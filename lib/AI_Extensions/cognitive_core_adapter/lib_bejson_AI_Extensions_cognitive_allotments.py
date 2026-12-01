# @bejson:mod id=ai_extensions_cognitive_allotments deps=ai_core_context_bubble,ai_extensions_cognitive_adapter
"""
Library:         lib_bejson_AI_Extensions_cognitive_allotments.py
Family:          AI_Extensions
Module Purpose:  Registers Slots 8 (cognitive_longterm) and 9 (cognitive_working) under BUBBLE_MAX_ALLOTMENTS=12
                 without colliding with Modern_Agent Rank 7 (core_necessity_instructions).
Version:         2.1.0
Release_Version: 310
Date:            2026-11-30
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   7a1b4c2d-9e3f-4a12-8b56-1c2d3e4f5a03
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, List

_SELF_DIR = Path(__file__).resolve().parent
_AI_CORE = _SELF_DIR.parent.parent / "AI_Core"
for _p in (_SELF_DIR, _AI_CORE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from lib_bejson_AI_Core_context_bubble import (  # noqa: E402
    BubbleContext,
    KEEP_END,
    KEEP_START,
    REFRESH_STABLE,
    REFRESH_TURN,
    ai_bubble_register_allotment,
)
from lib_bejson_AI_Extensions_cognitive_adapter import (  # noqa: E402
    CognitiveMFDB105Adapter,
    load_cognitive_gate,
)

VERSION = "2.1.0"

COGNITIVE_DIRECTIVES: Dict[str, str] = {
    "cognitive_longterm": (
        "COGNITIVE LONG-TERM MEMORY -- verified agent identity, high-confidence semantic facts, "
        "graph-linked context, and feedback-weighted episodic recalls. Use as authoritative state."
    ),
    "cognitive_working": (
        "COGNITIVE WORKING STATE -- active session tags, ephemeral state, priority tasks, and "
        "unread inter-agent signals for this turn. Prioritize PENDING/IN_PROGRESS items by rank."
    ),
}


def build_cognitive_longterm(ctx: BubbleContext) -> str:
    gate = load_cognitive_gate(ctx.config_dir)
    if not gate["enabled"]:
        return ""
    adapter = CognitiveMFDB105Adapter.from_gate(gate, base_dir=ctx.context_dir)
    if adapter is None:
        return ""
    agent_alias = str(ctx.extras.get("agent_id") or gate["active_agent_id"]).strip()
    agent_uuid = adapter.uuid_of("AgentProfile", agent_alias)
    if not agent_uuid:
        return ""

    sections: List[str] = []
    if gate["read_agent_profile"]:
        block = adapter.render_agent_profile(agent_uuid)
        if block:
            sections.append(block)
    if gate["read_semantic_memory"]:
        active_tags = (
            adapter.get_active_context_tags(agent_uuid, enforce_ttl=gate["enforce_working_ttl"])
            if gate["read_working_memory"]
            else []
        )
        block, seed_concept_uuids = adapter.render_semantic_memory(
            agent_uuid=agent_uuid,
            min_confidence=gate["semantic_min_confidence"],
            context_tags=active_tags,
        )
        if block:
            sections.append(block)
        if gate["read_connection_graph"]:
            graph_block = adapter.render_connection_graph(
                seed_uuids=[agent_uuid, *seed_concept_uuids],
                max_hops=gate["graph_max_hops"],
                min_weight=gate["graph_min_weight"],
            )
            if graph_block:
                sections.append(graph_block)
    if gate["read_episodic_memory"]:
        fb_map = adapter.load_feedback_multipliers() if gate["read_feedback_loop"] else {}
        ep_block = adapter.render_episodic_memory(
            agent_uuid=agent_uuid,
            query_text=ctx.user_msg,
            query_vector=ctx.extras.get("query_embedding"),
            top_k=gate["episodic_top_k"],
            min_importance=gate["episodic_min_importance"],
            feedback_multipliers=fb_map,
        )
        if ep_block:
            sections.append(ep_block)
    return "\n\n".join(sections).strip()[: gate["max_longterm_chars"]]


def build_cognitive_working(ctx: BubbleContext) -> str:
    gate = load_cognitive_gate(ctx.config_dir)
    if not gate["enabled"]:
        return ""
    adapter = CognitiveMFDB105Adapter.from_gate(gate, base_dir=ctx.context_dir)
    if adapter is None:
        return ""
    agent_alias = str(ctx.extras.get("agent_id") or gate["active_agent_id"]).strip()
    agent_uuid = adapter.uuid_of("AgentProfile", agent_alias)
    if not agent_uuid:
        return ""
    session_alias = str(ctx.extras.get("session_id") or "").strip()

    sections: List[str] = []
    if gate["read_working_memory"]:
        wm_block = adapter.render_working_memory(
            agent_uuid=agent_uuid,
            session_id=session_alias,
            enforce_ttl=gate["enforce_working_ttl"],
        )
        if wm_block:
            sections.append(wm_block)
    if gate["read_task_queue"]:
        tq_block = adapter.render_task_queue(
            agent_uuid=agent_uuid,
            max_items=gate["task_queue_max_items"],
        )
        if tq_block:
            sections.append(tq_block)
    if gate["read_signal_dispatch"]:
        sig_block = adapter.render_signal_inbox(agent_uuid=agent_uuid)
        if sig_block:
            sections.append(sig_block)
    return "\n\n".join(sections).strip()[: gate["max_working_chars"]]


def register_cognitive_allotments(longterm_pct: float = 12.0, working_pct: float = 8.0) -> List[str]:
    """Register cognitive allotments at Ranks 8 & 9 (preserving Rank 7 core_necessity_instructions)."""
    registered: List[str] = []
    if ai_bubble_register_allotment(
        "cognitive_longterm",
        build_cognitive_longterm,
        label="Cognitive Long-Term Memory",
        rank=8,
        pct=float(longterm_pct),
        enabled=True,
        refresh=REFRESH_STABLE,
        keep=KEEP_START,
        directive=COGNITIVE_DIRECTIVES["cognitive_longterm"],
        group="cognitive",
    ):
        registered.append("cognitive_longterm")
    if ai_bubble_register_allotment(
        "cognitive_working",
        build_cognitive_working,
        label="Cognitive Working State",
        rank=9,
        pct=float(working_pct),
        enabled=True,
        refresh=REFRESH_TURN,
        keep=KEEP_END,
        directive=COGNITIVE_DIRECTIVES["cognitive_working"],
        group="cognitive",
    ):
        registered.append("cognitive_working")
    return registered
