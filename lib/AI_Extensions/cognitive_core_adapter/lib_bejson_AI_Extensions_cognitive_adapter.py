# @bejson:mod id=ai_extensions_cognitive_adapter deps=ai_core_core_bridge,mfdb_core
"""
Library:         lib_bejson_AI_Extensions_cognitive_adapter.py
Family:          AI_Extensions
Module Purpose:  Native BEJSON 105 Agentic_Cognitive_Core MFDB adapter with UUIDAliasIndex, F14 object coercion,
                 ConnectionGraph orphan-edge cleanup, prompt-injection sanitization, and fail-closed gate loader.
Version:         2.1.0
Release_Version: 310
Date:            2026-11-30
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   7a1b4c2d-9e3f-4a12-8b56-1c2d3e4f5a02
"""
from __future__ import annotations

import json
import logging
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

_AI_CORE = Path(__file__).resolve().parent.parent.parent / "AI_Core"
if str(_AI_CORE) not in sys.path:
    sys.path.insert(0, str(_AI_CORE))

from lib_bejson_AI_Core_core_bridge import (  # noqa: E402
    core_directory,
    core_load,
    core_load_json,
    core_rows_as_dicts,
)

_CORE_DIR = core_directory()
if str(_CORE_DIR) not in sys.path:
    sys.path.insert(0, str(_CORE_DIR))

# ai-core: allow core-bridge -- MFDB Phase 6 Ref_Integrity writes require mfdb_core
from lib_bejson_Core_mfdb_core import (  # noqa: E402
    _get_entity_path,
    mfdb_core_add_entity_record_105,
    mfdb_core_delete_entity_record_105,
    mfdb_core_update_entity_record_105,
)

VERSION = "2.1.0"
_LOGGER = logging.getLogger("lib_bejson_AI_Extensions_cognitive_adapter")
_INJECTION_TAG_RE = re.compile(r"</?(?:cognitive_[a-z_]+|file_modification)\b[^>]*>", re.IGNORECASE)
_SECRET_RE = re.compile(r"AIza[0-9A-Za-z_\-]{20,}")

COGNITIVE_GATE_FILENAMES: Tuple[str, ...] = (
    "cognitive_core_gate.105a.bejson",
    "cognitive_core_gate.104a.bejson",
)

ENTITY_ALIAS_FIELDS: Dict[str, str] = {
    "AgentProfile": "agent_id",
    "EpisodicMemory": "memory_id",
    "SemanticMemory": "concept_id",
    "WorkingMemory": "session_id",
    "SignalDispatch": "signal_id",
    "TaskQueue": "task_id",
    "StateSnapshot": "snapshot_id",
    "FeedbackLoop": "feedback_id",
    "ConnectionGraph": "edge_id",
    "AuditLog": "log_id",
}

COGNITIVE_GATE_DEFAULTS: Dict[str, Any] = {
    "enabled": False,
    "manifest_path": "data/cognitive/104a.mfdb.bejson",
    "active_agent_id": "AGT-001",
    "strict_fk_writes": True,
    "strict_object_schema": True,
    "debug_drift_check": False,
    "longterm_pct": 12.0,
    "working_pct": 8.0,
    "read_agent_profile": True,
    "read_episodic_memory": True,
    "write_episodic_memory": False,
    "episodic_top_k": 8,
    "episodic_min_importance": 0.50,
    "read_semantic_memory": True,
    "write_semantic_memory": False,
    "semantic_min_confidence": 0.75,
    "read_working_memory": True,
    "write_working_memory": True,
    "enforce_working_ttl": True,
    "read_signal_dispatch": True,
    "write_signal_dispatch": False,
    "read_task_queue": True,
    "write_task_queue": False,
    "task_queue_max_items": 10,
    "enable_state_snapshot": False,
    "snapshot_on_rebuild": True,
    "read_feedback_loop": True,
    "write_feedback_loop": False,
    "read_connection_graph": True,
    "graph_max_hops": 1,
    "graph_min_weight": 0.40,
    "write_audit_log": True,
    "audit_log_max_rows": 5000,
    "max_longterm_chars": 12000,
    "max_working_chars": 8000,
}


def sanitize_cognitive_text(raw: Any) -> str:
    """Strip prompt-injection XML directives and redact provider keys before rendering."""
    cleaned = _INJECTION_TAG_RE.sub("", str(raw or ""))
    return _SECRET_RE.sub("[REDACTED_KEY]", cleaned).strip()


def coerce_bejson_object(value: Any, *, strict: bool = True) -> Dict[str, Any]:
    """Enforce Format 105 object type for concept_value, payload, ephemeral_state, state_dump."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("{") and text.endswith("}"):
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        if not strict:
            return {"value": text}
    raise ValueError(f"Format 105 object column requires dict/JSON object, got {type(value).__name__}")


def load_cognitive_gate(config_dir: Path | str) -> Dict[str, Any]:
    """Load cognitive_core_gate.105a.bejson with strict type coercion and fail-closed defaults."""
    gate = dict(COGNITIVE_GATE_DEFAULTS)
    cfg_root = Path(config_dir)
    doc = None
    for fname in COGNITIVE_GATE_FILENAMES:
        candidate = cfg_root / fname
        if candidate.is_file():
            doc = core_load_json(candidate)
            if isinstance(doc, dict):
                break
    if not isinstance(doc, dict):
        return gate
    try:
        offset = 1 if str(doc.get("Format_Version", "")).startswith("105") else 0
        fmap = {str(f.get("name", "")).strip(): i + offset for i, f in enumerate(doc.get("Fields", []))}
        i_name, i_val = fmap["setting_name"], fmap["setting_value"]
        for row in doc.get("Values", []):
            key = str(row[i_name]).strip()
            if key not in gate:
                continue
            raw, default = row[i_val], gate[key]
            if isinstance(default, bool):
                gate[key] = raw if isinstance(raw, bool) else str(raw).strip().lower() in ("true", "1", "yes", "on")
            elif isinstance(default, int):
                gate[key] = max(0, int(raw))
            elif isinstance(default, float):
                val = float(raw)
                if math.isfinite(val):
                    gate[key] = val
            elif isinstance(raw, str) and raw.strip():
                gate[key] = raw.strip()
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        _LOGGER.warning("[CognitiveGate] Unreadable config (%s); falling back to disabled.", exc)
        gate["enabled"] = False
    return gate


class UUIDAliasIndex:
    """Bidirectional O(1) map between Format 105 record_uuids and human-readable aliases across all 10 tables."""

    def __init__(self) -> None:
        self._uuid_to_alias: Dict[str, str] = {}
        self._alias_to_uuid: Dict[Tuple[str, str], str] = {}

    def index_entity(self, entity_name: str, rows: List[Dict[str, Any]]) -> None:
        pk_field = ENTITY_ALIAS_FIELDS.get(entity_name)
        if not pk_field:
            return
        for row in rows:
            rec_uuid = str(row.get("record_uuid") or "").strip()
            alias = str(row.get(pk_field) or "").strip()
            if rec_uuid and alias:
                self._uuid_to_alias[rec_uuid] = alias
                self._alias_to_uuid[(entity_name, alias)] = rec_uuid

    def alias_of(self, record_uuid: Optional[str], fallback: str = "direct") -> str:
        if not record_uuid:
            return fallback
        return self._uuid_to_alias.get(str(record_uuid), str(record_uuid))

    def uuid_of(self, entity_name: str, alias_or_uuid: Optional[str]) -> Optional[str]:
        if not alias_or_uuid:
            return None
        token = str(alias_or_uuid).strip()
        if token in self._uuid_to_alias:
            return token
        return self._alias_to_uuid.get((entity_name, token))


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(float(x) * float(y) for x, y in zip(a, b))
    na = math.sqrt(sum(float(x) * float(x) for x in a))
    nb = math.sqrt(sum(float(y) * float(y) for y in b))
    return (dot / (na * nb)) if (na > 0.0 and nb > 0.0) else 0.0


def _jaccard(q: str, text: str) -> float:
    qa = set(re.findall(r"[a-z0-9]+", (q or "").lower()))
    tb = set(re.findall(r"[a-z0-9]+", (text or "").lower()))
    if not qa or not tb:
        return 0.0
    return len(qa & tb) / float(len(qa | tb))


class CognitiveMFDB105Adapter:
    """Native BEJSON 105 MFDB adapter using core_rows_as_dicts() and Phase 6 Ref_Integrity writes."""

    def __init__(self, manifest_path: Path) -> None:
        self.manifest_path = Path(manifest_path).resolve()
        self.aliases = UUIDAliasIndex()

    @classmethod
    def from_gate(cls, gate: Dict[str, Any], base_dir: Optional[Path] = None) -> Optional["CognitiveMFDB105Adapter"]:
        raw = Path(str(gate.get("manifest_path") or ""))
        if not raw.is_absolute() and base_dir is not None:
            raw = (Path(base_dir) / raw).resolve()
        if not raw.is_file():
            _LOGGER.warning("[CognitiveMFDB105] Manifest not found: %s", raw)
            return None
        return cls(raw)

    def read_entity_105(self, entity_name: str) -> List[Dict[str, Any]]:
        try:
            entity_path = Path(_get_entity_path(str(self.manifest_path), entity_name))
            doc = core_load(entity_path, validate=False)
            rows = core_rows_as_dicts(doc)
            self.aliases.index_entity(entity_name, rows)
            return rows
        except Exception as exc:
            _LOGGER.warning("[CognitiveMFDB105] Failed reading %r: %s", entity_name, exc)
            return []

    def prime_all_aliases(self) -> None:
        for entity_name in ENTITY_ALIAS_FIELDS:
            self.read_entity_105(entity_name)

    def uuid_of(self, entity_name: str, alias_or_uuid: Optional[str]) -> Optional[str]:
        found = self.aliases.uuid_of(entity_name, alias_or_uuid)
        if found is None and alias_or_uuid:
            self.read_entity_105(entity_name)
            found = self.aliases.uuid_of(entity_name, alias_or_uuid)
        return found

    def add_record_105(self, entity_name: str, ordered_values: List[Any]) -> str:
        doc = mfdb_core_add_entity_record_105(str(self.manifest_path), entity_name, ordered_values)
        self.read_entity_105(entity_name)
        return str(doc["Values"][-1][0]) if isinstance(doc, dict) else str(doc)

    def update_cell_105(self, entity_name: str, record_uuid: str, field_name: str, value: Any) -> None:
        mfdb_core_update_entity_record_105(str(self.manifest_path), entity_name, record_uuid, field_name, value)
        self.read_entity_105(entity_name)

    def delete_record_105(self, entity_name: str, alias_or_uuid: str) -> int:
        target_uuid = self.uuid_of(entity_name, alias_or_uuid)
        if not target_uuid:
            raise ValueError(f"Unknown {entity_name} identifier: {alias_or_uuid!r}")
        mfdb_core_delete_entity_record_105(str(self.manifest_path), entity_name, target_uuid)
        pruned = 0
        if entity_name != "ConnectionGraph":
            for edge in self.read_entity_105("ConnectionGraph"):
                if edge.get("source_node") == target_uuid or edge.get("target_node") == target_uuid:
                    mfdb_core_delete_entity_record_105(str(self.manifest_path), "ConnectionGraph", edge["record_uuid"])
                    pruned += 1
        return pruned

    @staticmethod
    def is_expired_utc(iso_ts: Optional[str]) -> bool:
        if not iso_ts:
            return False
        try:
            dt = datetime.fromisoformat(str(iso_ts).replace("Z", "+00:00"))
            return datetime.now(timezone.utc) >= dt
        except ValueError:
            return False

    @staticmethod
    def now_iso_utc() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def get_active_context_tags(self, agent_uuid: str, enforce_ttl: bool = True) -> List[str]:
        tags: List[str] = []
        for row in self.read_entity_105("WorkingMemory"):
            if row.get("agent_id_fk") != agent_uuid:
                continue
            if enforce_ttl and self.is_expired_utc(row.get("expires_at")):
                continue
            for t in (row.get("active_context_tags") or []):
                s = str(t).strip()
                if s and s not in tags:
                    tags.append(s)
        return tags

    def load_feedback_multipliers(self) -> Dict[str, float]:
        buckets: Dict[str, List[float]] = {}
        for row in self.read_entity_105("FeedbackLoop"):
            mid = str(row.get("memory_id_fk") or "").strip()
            if not mid:
                continue
            try:
                buckets.setdefault(mid, []).append(float(row.get("outcome_score", 0.5)))
            except (TypeError, ValueError):
                continue
        return {mid: max(0.5, min(1.5, 0.5 + sum(vals) / len(vals))) for mid, vals in buckets.items() if vals}

    def render_agent_profile(self, agent_uuid: str) -> str:
        for row in self.read_entity_105("AgentProfile"):
            if row.get("record_uuid") == agent_uuid:
                return (
                    f"[AGENT PROFILE] {row.get('agent_id')} | name={sanitize_cognitive_text(row.get('name'))} "
                    f"| role={sanitize_cognitive_text(row.get('role'))} | status={sanitize_cognitive_text(row.get('status'))}"
                )
        return ""

    def render_semantic_memory(
        self,
        agent_uuid: str,
        min_confidence: float = 0.75,
        context_tags: Optional[Sequence[str]] = None,
    ) -> Tuple[str, List[str]]:
        tag_set = {str(t).lower() for t in (context_tags or [])}
        scored: List[Tuple[float, Dict[str, Any]]] = []
        for row in self.read_entity_105("SemanticMemory"):
            owner = row.get("agent_id_fk")
            if owner not in (agent_uuid, None):
                continue
            conf = float(row.get("confidence", 0.0) or 0.0)
            if conf < min_confidence:
                continue
            key_l = str(row.get("concept_key", "")).lower()
            boost = 0.2 if any(t in key_l for t in tag_set) else 0.0
            scored.append((conf + boost, row))
        scored.sort(key=lambda item: item[0], reverse=True)
        lines: List[str] = []
        uuids: List[str] = []
        for _, row in scored:
            uuids.append(str(row["record_uuid"]))
            val_compact = json.dumps(row.get("concept_value"), separators=(",", ":"), sort_keys=True)
            lines.append(
                f"- {row.get('concept_id')} ({row.get('concept_key')}, conf={row.get('confidence')}): "
                f"{sanitize_cognitive_text(val_compact)}"
            )
        return (("[SEMANTIC MEMORY]\n" + "\n".join(lines)) if lines else "", uuids)

    def render_connection_graph(
        self,
        seed_uuids: Sequence[str],
        max_hops: int = 1,
        min_weight: float = 0.40,
    ) -> str:
        self.prime_all_aliases()
        frontier = set(u for u in seed_uuids if u)
        edges = self.read_entity_105("ConnectionGraph")
        lines: List[str] = []
        seen: set[str] = set()
        for _ in range(max(1, int(max_hops))):
            next_frontier: set[str] = set()
            for edge in edges:
                eid = str(edge.get("record_uuid") or "")
                weight = float(edge.get("weight", 0.0) or 0.0)
                src, dst = str(edge.get("source_node") or ""), str(edge.get("target_node") or "")
                if eid in seen or weight < min_weight:
                    continue
                if src in frontier or dst in frontier:
                    seen.add(eid)
                    next_frontier.update((src, dst))
                    rel = sanitize_cognitive_text(edge.get("relationship_type") or "LINKED")
                    lines.append(
                        f"- {self.aliases.alias_of(src)} --[{rel} ({weight:.2f})]--> {self.aliases.alias_of(dst)}"
                    )
            frontier = next_frontier
            if not frontier:
                break
        return ("[CONNECTION GRAPH]\n" + "\n".join(lines)) if lines else ""

    def render_episodic_memory(
        self,
        agent_uuid: str,
        query_text: str = "",
        query_vector: Optional[Sequence[float]] = None,
        top_k: int = 8,
        min_importance: float = 0.50,
        feedback_multipliers: Optional[Dict[str, float]] = None,
    ) -> str:
        fb = feedback_multipliers or {}
        scored: List[Tuple[float, Dict[str, Any]]] = []
        for row in self.read_entity_105("EpisodicMemory"):
            if row.get("agent_id_fk") != agent_uuid:
                continue
            imp = float(row.get("importance_score", 0.0) or 0.0)
            if imp < min_importance:
                continue
            desc = sanitize_cognitive_text(row.get("event_description"))
            vec = row.get("embedding_vector")
            sim = max(0.0, _cosine(query_vector, vec)) if (query_vector and isinstance(vec, list)) else _jaccard(query_text, desc)
            mult = float(fb.get(str(row.get("record_uuid")), 1.0))
            score = (0.45 * imp + 0.40 * sim + 0.15) * mult
            scored.append((score, row))
        scored.sort(key=lambda item: item[0], reverse=True)
        lines: List[str] = []
        for _, row in scored[: max(1, int(top_k))]:
            lines.append(
                f"- {row.get('memory_id')} [{row.get('timestamp')}] (imp={row.get('importance_score')}): "
                f"{sanitize_cognitive_text(row.get('event_description'))}"
            )
        return ("[EPISODIC MEMORY]\n" + "\n".join(lines)) if lines else ""

    def render_working_memory(self, agent_uuid: str, session_id: str = "", enforce_ttl: bool = True) -> str:
        lines: List[str] = []
        for row in self.read_entity_105("WorkingMemory"):
            if row.get("agent_id_fk") != agent_uuid:
                continue
            if session_id and row.get("session_id") != session_id:
                continue
            if enforce_ttl and self.is_expired_utc(row.get("expires_at")):
                continue
            tags = ",".join(str(t) for t in (row.get("active_context_tags") or []))
            state_compact = json.dumps(row.get("ephemeral_state"), separators=(",", ":"), sort_keys=True)
            lines.append(
                f"- {row.get('session_id')} tags=[{sanitize_cognitive_text(tags)}] "
                f"state={sanitize_cognitive_text(state_compact)} expires={row.get('expires_at')}"
            )
        return ("[WORKING MEMORY]\n" + "\n".join(lines)) if lines else ""

    def render_task_queue(self, agent_uuid: str, max_items: int = 10) -> str:
        self.read_entity_105("SignalDispatch")
        active: List[Dict[str, Any]] = []
        for row in self.read_entity_105("TaskQueue"):
            if row.get("assigned_to_fk") != agent_uuid:
                continue
            if str(row.get("completion_status") or "").upper() not in ("PENDING", "IN_PROGRESS", "BLOCKED"):
                continue
            active.append(row)
        active.sort(key=lambda r: (int(r.get("priority", 99)), str(r.get("task_id", ""))))
        lines: List[str] = []
        for row in active[: max(1, int(max_items))]:
            src = self.aliases.alias_of(row.get("signal_id_fk"), fallback="direct")
            lines.append(
                f"- {row.get('task_id')} [P{row.get('priority')} {row.get('completion_status')} src={src}]: "
                f"{sanitize_cognitive_text(row.get('task_definition'))}"
            )
        return ("[TASK QUEUE]\n" + "\n".join(lines)) if lines else ""

    def render_signal_inbox(self, agent_uuid: str) -> str:
        self.read_entity_105("AgentProfile")
        lines: List[str] = []
        for row in self.read_entity_105("SignalDispatch"):
            if row.get("receiver_id_fk") != agent_uuid:
                continue
            if str(row.get("status") or "").upper() not in ("PENDING", "DELIVERED"):
                continue
            sender = self.aliases.alias_of(row.get("sender_id_fk"), fallback="unknown")
            payload_compact = json.dumps(row.get("payload"), separators=(",", ":"), sort_keys=True)
            lines.append(
                f"- {row.get('signal_id')} from {sender} [{row.get('signal_type')} {row.get('status')} @ {row.get('dispatched_at')}]: "
                f"{sanitize_cognitive_text(payload_compact)}"
            )
        return ("[SIGNAL INBOX]\n" + "\n".join(lines)) if lines else ""

    def append_audit_log(self, agent_alias_or_uuid: str, action: str, resource_accessed: str) -> str:
        agent_uuid = self.uuid_of("AgentProfile", agent_alias_or_uuid)
        if not agent_uuid:
            raise ValueError(f"Unknown AgentProfile for AuditLog: {agent_alias_or_uuid!r}")
        existing = self.read_entity_105("AuditLog")
        log_id = f"LOG-{len(existing) + 1:03d}"
        return self.add_record_105(
            "AuditLog",
            [log_id, agent_uuid, str(action).upper(), sanitize_cognitive_text(resource_accessed), self.now_iso_utc()],
        )
