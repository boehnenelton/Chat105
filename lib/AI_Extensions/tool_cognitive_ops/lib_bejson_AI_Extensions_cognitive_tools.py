# @bejson:mod id=ai_extensions_cognitive_tools deps=ai_extensions_cognitive_adapter
"""
Library:         lib_bejson_AI_Extensions_cognitive_tools.py
Family:          AI_Extensions
Module Purpose:  Flat /v1beta/interactions cognitive tool declarations and alias-translating handlers
                 with exact F14 parameter-to-column mapping and Format 105 object coercion.
Version:         1.0.0
Release_Version: 310
Date:            2026-11-30
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   7a1b4c2d-9e3f-4a12-8b56-1c2d3e4f5a06
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List

_EXT_ROOT = Path(__file__).resolve().parent.parent
for _p in (_EXT_ROOT / "cognitive_core_adapter", _EXT_ROOT.parent / "AI_Core"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from lib_bejson_AI_Extensions_cognitive_adapter import (  # noqa: E402
    CognitiveMFDB105Adapter,
    coerce_bejson_object,
    sanitize_cognitive_text,
)

VERSION = "1.0.0"

COGNITIVE_TOOL_NAMES = frozenset({
    "cognitive_recall_memory",
    "cognitive_store_fact",
    "cognitive_dispatch_signal",
    "cognitive_update_task",
    "cognitive_record_feedback",
})


def build_cognitive_tool_declarations() -> List[Dict[str, Any]]:
    """Flat /v1beta/interactions tool schemas (no additionalProperties/$schema/$id/examples)."""
    return [
        {
            "name": "cognitive_recall_memory",
            "description": "Recall scored episodic and semantic memory content for an agent alias.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "agent_id": {"type": "string"},
                    "top_k": {"type": "integer"},
                },
                "required": ["query", "agent_id"],
            },
        },
        {
            "name": "cognitive_store_fact",
            "description": "Upsert a Format 105 SemanticMemory fact (concept_value must be a JSON object).",
            "parameters": {
                "type": "object",
                "properties": {
                    "agent_id": {"type": "string"},
                    "concept_key": {"type": "string"},
                    "concept_value": {"type": "object"},
                    "confidence": {"type": "number"},
                },
                "required": ["agent_id", "concept_key", "concept_value", "confidence"],
            },
        },
        {
            "name": "cognitive_dispatch_signal",
            "description": "Dispatch a Format 105 SignalDispatch row (maps from/to aliases to sender/receiver FKs).",
            "parameters": {
                "type": "object",
                "properties": {
                    "from_agent_id": {"type": "string"},
                    "to_agent_id": {"type": "string"},
                    "signal_type": {"type": "string"},
                    "payload": {"type": "object"},
                },
                "required": ["from_agent_id", "to_agent_id", "signal_type", "payload"],
            },
        },
        {
            "name": "cognitive_update_task",
            "description": "Update an existing TaskQueue row or create a new task with optional signal_id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string"},
                    "completion_status": {"type": "string"},
                    "assigned_to": {"type": "string"},
                    "signal_id": {"type": "string"},
                    "priority": {"type": "integer"},
                    "task_definition": {"type": "string"},
                },
                "required": ["task_id", "completion_status"],
            },
        },
        {
            "name": "cognitive_record_feedback",
            "description": "Record a Format 105 FeedbackLoop row (maps notes -> adjustment_notes).",
            "parameters": {
                "type": "object",
                "properties": {
                    "memory_id": {"type": "string"},
                    "evaluator_id": {"type": "string"},
                    "outcome_score": {"type": "number"},
                    "notes": {"type": "string"},
                },
                "required": ["memory_id", "evaluator_id", "outcome_score", "notes"],
            },
        },
    ]


def execute_cognitive_tool(
    tool_name: str,
    args: Dict[str, Any],
    adapter: CognitiveMFDB105Adapter,
    gate: Dict[str, Any],
) -> Dict[str, Any]:
    """Execute one cognitive_* tool with fail-closed gate checks and real Format 105 reads/writes."""
    if not gate.get("enabled", False):
        return {"ok": False, "error": "gate_disabled", "gate": "enabled"}
    strict_obj = bool(gate.get("strict_object_schema", True))

    if tool_name == "cognitive_recall_memory":
        if not (gate.get("read_episodic_memory") or gate.get("read_semantic_memory")):
            return {"ok": False, "error": "gate_disabled", "gate": "read_memory"}
        agent_uuid = adapter.uuid_of("AgentProfile", args.get("agent_id") or gate.get("active_agent_id"))
        if not agent_uuid:
            return {"ok": False, "error": "unknown_agent_id"}
        q = str(args.get("query") or "")
        top_k = int(args.get("top_k", gate.get("episodic_top_k", 5)))
        episodes = adapter.render_episodic_memory(
            agent_uuid, query_text=q, top_k=top_k, min_importance=gate.get("episodic_min_importance", 0.5)
        ) if gate.get("read_episodic_memory") else ""
        facts, _ = adapter.render_semantic_memory(
            agent_uuid, min_confidence=gate.get("semantic_min_confidence", 0.75)
        ) if gate.get("read_semantic_memory") else ("", [])
        if gate.get("write_audit_log"):
            adapter.append_audit_log(agent_uuid, "READ", "cognitive_recall_memory")
        return {"ok": True, "episodes": episodes, "facts": facts}

    if tool_name == "cognitive_store_fact":
        if not gate.get("write_semantic_memory"):
            return {"ok": False, "error": "gate_disabled", "gate": "write_semantic_memory"}
        agent_uuid = adapter.uuid_of("AgentProfile", args.get("agent_id"))
        if not agent_uuid:
            return {"ok": False, "error": "unknown_agent_id"}
        concept_key = sanitize_cognitive_text(args.get("concept_key"))
        concept_val = coerce_bejson_object(args.get("concept_value"), strict=strict_obj)
        conf = float(args.get("confidence", 0.8))
        now = adapter.now_iso_utc()
        rows = adapter.read_entity_105("SemanticMemory")
        for row in rows:
            if row.get("agent_id_fk") == agent_uuid and row.get("concept_key") == concept_key:
                adapter.update_cell_105("SemanticMemory", row["record_uuid"], "concept_value", concept_val)
                adapter.update_cell_105("SemanticMemory", row["record_uuid"], "confidence", conf)
                adapter.update_cell_105("SemanticMemory", row["record_uuid"], "last_updated", now)
                if gate.get("write_audit_log"):
                    adapter.append_audit_log(agent_uuid, "WRITE", "data/semantic_memory.bejson")
                return {"ok": True, "action": "updated", "concept_id": row["concept_id"], "record_uuid": row["record_uuid"]}
        concept_id = f"SEM-{len(rows) + 501}"
        rec_uuid = adapter.add_record_105("SemanticMemory", [concept_id, agent_uuid, concept_key, concept_val, conf, now])
        if gate.get("write_audit_log"):
            adapter.append_audit_log(agent_uuid, "WRITE", "data/semantic_memory.bejson")
        return {"ok": True, "action": "created", "concept_id": concept_id, "record_uuid": rec_uuid}

    if tool_name == "cognitive_dispatch_signal":
        if not gate.get("write_signal_dispatch"):
            return {"ok": False, "error": "gate_disabled", "gate": "write_signal_dispatch"}
        sender_uuid = adapter.uuid_of("AgentProfile", args.get("from_agent_id"))
        receiver_uuid = adapter.uuid_of("AgentProfile", args.get("to_agent_id")) if args.get("to_agent_id") else None
        if not sender_uuid:
            return {"ok": False, "error": "unknown_sender_id"}
        payload_obj = coerce_bejson_object(args.get("payload"), strict=strict_obj)
        sig_type = sanitize_cognitive_text(args.get("signal_type") or "NOTICE")
        rows = adapter.read_entity_105("SignalDispatch")
        sig_id = f"SIG-{len(rows) + 1:04d}"
        # Exact live-verified order: signal_id, sender_id_fk, receiver_id_fk, signal_type, payload, status, dispatched_at
        rec_uuid = adapter.add_record_105(
            "SignalDispatch",
            [sig_id, sender_uuid, receiver_uuid, sig_type, payload_obj, "PENDING", adapter.now_iso_utc()],
        )
        if gate.get("write_audit_log"):
            adapter.append_audit_log(sender_uuid, "WRITE", "data/signal_dispatch.bejson")
        return {"ok": True, "signal_id": sig_id, "record_uuid": rec_uuid}

    if tool_name == "cognitive_update_task":
        if not gate.get("write_task_queue"):
            return {"ok": False, "error": "gate_disabled", "gate": "write_task_queue"}
        task_id = sanitize_cognitive_text(args.get("task_id"))
        status = sanitize_cognitive_text(args.get("completion_status")).upper()
        existing_uuid = adapter.uuid_of("TaskQueue", task_id)
        if existing_uuid:
            adapter.update_cell_105("TaskQueue", existing_uuid, "completion_status", status)
            return {"ok": True, "action": "updated", "task_id": task_id, "record_uuid": existing_uuid}
        sig_uuid = adapter.uuid_of("SignalDispatch", args.get("signal_id")) if args.get("signal_id") else None
        assignee_uuid = adapter.uuid_of("AgentProfile", args.get("assigned_to")) if args.get("assigned_to") else None
        priority = int(args.get("priority", 5))
        task_def = sanitize_cognitive_text(args.get("task_definition") or task_id)
        # Exact live-verified order: task_id, signal_id_fk, assigned_to_fk, priority, task_definition, completion_status
        rec_uuid = adapter.add_record_105(
            "TaskQueue",
            [task_id, sig_uuid, assignee_uuid, priority, task_def, status],
        )
        return {"ok": True, "action": "created", "task_id": task_id, "record_uuid": rec_uuid}

    if tool_name == "cognitive_record_feedback":
        if not gate.get("write_feedback_loop"):
            return {"ok": False, "error": "gate_disabled", "gate": "write_feedback_loop"}
        mem_uuid = adapter.uuid_of("EpisodicMemory", args.get("memory_id"))
        eval_uuid = adapter.uuid_of("AgentProfile", args.get("evaluator_id")) if args.get("evaluator_id") else None
        if not mem_uuid:
            return {"ok": False, "error": "unknown_memory_id"}
        score = float(args.get("outcome_score", 0.5))
        notes = sanitize_cognitive_text(args.get("notes") or "")
        rows = adapter.read_entity_105("FeedbackLoop")
        fb_id = f"FB-{len(rows) + 901}"
        # Exact live-verified order (5 fields, NO timestamp): feedback_id, memory_id_fk, evaluator_id_fk, outcome_score, adjustment_notes
        rec_uuid = adapter.add_record_105("FeedbackLoop", [fb_id, mem_uuid, eval_uuid, score, notes])
        if gate.get("write_audit_log") and eval_uuid:
            adapter.append_audit_log(eval_uuid, "WRITE", "data/feedback_loop.bejson")
        return {"ok": True, "feedback_id": fb_id, "record_uuid": rec_uuid}

    return {"ok": False, "error": f"unknown_cognitive_tool:{tool_name}"}
