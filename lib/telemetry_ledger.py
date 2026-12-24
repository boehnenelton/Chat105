"""
Library:         telemetry_ledger.py
Family:          Chat105
Module Purpose:  Pure BEJSON 105a Turn Telemetry, AI Perception Snapshot, Token Usage
                 Aggregator, and Error Tracking Ledger for Chat105.
Architecture:    BEJSON 105a Integrity Era (ResilientPIDLock + bejson_core_add_record_105 + atomic_write).
Version:         1.0.0
Release_Version: 320
Date:            2026-12-24
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
License:         PolyForm-Noncommercial-1.0.0
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

_CURRENT_DIR = Path(__file__).resolve().parent
_CORE_DIR = _CURRENT_DIR / "Core"
_AI_CORE_DIR = _CURRENT_DIR / "AI_Core"

for _p in (_CORE_DIR, _AI_CORE_DIR):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from lib_bejson_Core_bejson_core import (  # noqa: E402
    ResilientPIDLock,
    bejson_core_add_record_105,
    bejson_core_atomic_write,
    bejson_core_define_field,
    bejson_core_get_field_map,
)
from lib_bejson_Core_bejson_validator import validate_bejson  # noqa: E402

VERSION = "1.0.0"
_LOGGER = logging.getLogger("telemetry_ledger")
_SNAPSHOT_NAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{1,120}\.json$")
DEFAULT_MAX_ROWS = 500
DEFAULT_MAX_SNAPSHOTS = 40

TURN_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("timestamp_utc", "string"),
    ("session_id", "string"),
    ("profile_name", "string"),
    ("provider", "string"),
    ("model", "string"),
    ("thinking_level", "string"),
    ("status", "string"),
    ("latency_ms", "integer"),
    ("prompt_chars", "integer"),
    ("system_chars", "integer"),
    ("response_chars", "integer"),
    ("thought_chars", "integer"),
    ("input_tokens", "integer"),
    ("output_tokens", "integer"),
    ("thought_tokens", "integer"),
    ("cached_tokens", "integer"),
    ("total_tokens", "integer"),
    ("bubble_turn", "integer"),
    ("bubble_used_tokens", "integer"),
    ("bubble_max_tokens", "integer"),
    ("bubble_rebuilt", "boolean"),
    ("skipped_allotments", "string"),
    ("canvas_enabled", "boolean"),
    ("canvas_action", "string"),
    ("tool_count", "integer"),
    ("tool_names", "string"),
    ("tool_calls_count", "integer"),
    ("previous_interaction_id", "string"),
    ("interaction_id", "string"),
    ("system_sha256", "string"),
    ("snapshot_file", "string"),
    ("error_code", "string"),
    ("error_summary", "string"),
)

ERROR_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("timestamp_utc", "string"),
    ("session_id", "string"),
    ("profile_name", "string"),
    ("provider", "string"),
    ("model", "string"),
    ("stage", "string"),
    ("error_type", "string"),
    ("error_code", "string"),
    ("http_status", "integer"),
    ("recovered", "boolean"),
    ("latency_ms", "integer"),
    ("message_redacted", "string"),
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _new_105a_doc(record_type: str, schema_name: str, fields: Sequence[Tuple[str, str]]) -> Dict[str, Any]:
    doc: Dict[str, Any] = {
        "Format": "BEJSON",
        "Format_Version": "105a",
        "Format_Creator": "Elton Boehnen",
        "Records_Type": [record_type],
        "Schema_Name": schema_name,
        "Fields": [],
        "Values": [],
    }
    for fname, ftype in fields:
        bejson_core_define_field(doc, fname, ftype)
    return doc


def _row_to_dict(doc: Dict[str, Any], row: List[Any]) -> Dict[str, Any]:
    fmap = bejson_core_get_field_map(doc)
    out: Dict[str, Any] = {"record_uuid": row[0] if row else ""}
    for name, idx in fmap.items():
        if idx < len(row):
            out[name] = row[idx]
    return out


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        if val is None or isinstance(val, bool):
            return default
        return int(val)
    except (TypeError, ValueError):
        return default


def normalize_token_usage(usage: Optional[Dict[str, Any]]) -> Dict[str, int]:
    """Normalize token usage dictionaries across Gemini REST, Interactions, and Agents envelopes."""
    u = usage if isinstance(usage, dict) else {}
    in_tok = _safe_int(
        u.get("input_tokens")
        or u.get("prompt_tokens")
        or u.get("promptTokenCount")
        or u.get("total_input_tokens"),
        0,
    )
    out_tok = _safe_int(
        u.get("output_tokens")
        or u.get("completion_tokens")
        or u.get("candidatesTokenCount")
        or u.get("total_output_tokens"),
        0,
    )
    thought_tok = _safe_int(
        u.get("thought_tokens")
        or u.get("thoughts_tokens")
        or u.get("thoughtsTokenCount")
        or u.get("total_thought_tokens"),
        0,
    )
    cached_tok = _safe_int(
        u.get("cached_tokens")
        or u.get("cachedContentTokenCount")
        or u.get("total_cached_tokens"),
        0,
    )
    total_tok = _safe_int(
        u.get("total_tokens") or u.get("totalTokenCount"),
        in_tok + out_tok + thought_tok,
    )
    if total_tok == 0 and (in_tok or out_tok or thought_tok):
        total_tok = in_tok + out_tok + thought_tok
    return {
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "thought_tokens": thought_tok,
        "cached_tokens": cached_tok,
        "total_tokens": total_tok,
    }


class TelemetryLedger:
    """
    Pure BEJSON 105a telemetry and error tracking store with per-turn redacted
    perception snapshots (exact system_instruction, prompt, allotments, response).
    """

    def __init__(
        self,
        telemetry_dir: Path | str,
        *,
        max_rows: int = DEFAULT_MAX_ROWS,
        max_snapshots: int = DEFAULT_MAX_SNAPSHOTS,
        redactor: Optional[Callable[[str], str]] = None,
    ) -> None:
        self.telemetry_dir = Path(telemetry_dir)
        self.snapshots_dir = self.telemetry_dir / "snapshots"
        self.turns_path = self.telemetry_dir / "turn_telemetry.105a.bejson"
        self.errors_path = self.telemetry_dir / "error_ledger.105a.bejson"
        self.max_rows = max(10, int(max_rows))
        self.max_snapshots = max(1, int(max_snapshots))
        self._redactor = redactor

        self.telemetry_dir.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)

    def _redact(self, text: Any) -> str:
        s = str(text or "")
        if self._redactor is not None:
            try:
                return str(self._redactor(s))
            except Exception as exc:
                _LOGGER.warning("Redactor failed; falling back to truncated text: %s", exc)
        return s

    def _load_or_create(
        self,
        path: Path,
        record_type: str,
        schema_name: str,
        fields: Sequence[Tuple[str, str]],
    ) -> Dict[str, Any]:
        if path.is_file():
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
                res = validate_bejson(doc)
                if res.valid and len(doc.get("Fields", [])) == len(fields):
                    return doc
                _LOGGER.warning("Telemetry ledger %s invalid or schema-drifted; reinitializing.", path.name)
            except Exception as exc:
                _LOGGER.warning("Failed reading telemetry ledger %s (%s); reinitializing.", path.name, exc)
        return _new_105a_doc(record_type, schema_name, fields)

    def _save_doc(self, path: Path, doc: Dict[str, Any]) -> None:
        res = validate_bejson(doc)
        if not res.valid:
            raise ValueError(f"Refusing to write invalid 105a telemetry ledger {path.name}: {res.errors}")
        bejson_core_atomic_write(path, doc)

    def _prune_old_snapshots(self, active_snapshot_names: Optional[set[str]] = None) -> None:
        """Keep at most self.max_snapshots newest snapshot files (and only active ones when given)."""
        if not self.snapshots_dir.is_dir():
            return
        files = sorted(self.snapshots_dir.glob("*.json"), key=lambda p: p.stat().st_mtime)
        if active_snapshot_names is not None:
            for p in list(files):
                if p.name not in active_snapshot_names:
                    try:
                        p.unlink()
                        files.remove(p)
                    except OSError as exc:
                        _LOGGER.warning("Failed pruning inactive snapshot %s: %s", p.name, exc)
        while len(files) > self.max_snapshots:
            oldest = files.pop(0)
            try:
                oldest.unlink()
            except OSError as exc:
                _LOGGER.warning("Failed pruning oldest snapshot %s: %s", oldest.name, exc)

    def record_turn(
        self,
        *,
        session_id: str,
        profile_name: str,
        provider: str,
        model: str,
        status: str,
        latency_ms: int,
        prompt: str,
        system_instruction: str,
        response_text: str = "",
        thought_text: str = "",
        usage: Optional[Dict[str, Any]] = None,
        bubble: Optional[Dict[str, Any]] = None,
        canvas_enabled: bool = False,
        canvas_action: str = "none",
        tool_names: Optional[Sequence[str]] = None,
        tool_calls: Optional[Sequence[Dict[str, Any]]] = None,
        thinking_level: str = "",
        previous_interaction_id: str = "",
        interaction_id: str = "",
        error_code: str = "",
        error_summary: str = "",
        save_bubble_snapshot: bool = False,
        message_key: str = "",
    ) -> Dict[str, Any]:
        """
        Record a turn telemetry row in 105a.
        Only writes a raw bubble perception snapshot (ring-buffered to max_snapshots,
        keyed to the message) when save_bubble_snapshot=True (i.e. debug_logging is ON).
        """
        ts = _utc_now_iso()
        norm_usage = normalize_token_usage(usage)
        b = bubble if isinstance(bubble, dict) else {}
        t_names = [str(x) for x in (tool_names or []) if str(x).strip()]
        t_calls = list(tool_calls or [])
        skipped = [] if canvas_enabled else ["canvas_preview"]

        redacted_prompt = self._redact(prompt)
        redacted_sys = self._redact(system_instruction)
        redacted_resp = self._redact(response_text)
        redacted_thought = self._redact(thought_text)
        redacted_err = self._redact(error_summary)[:500]
        sys_sha = hashlib.sha256(redacted_sys.encode("utf-8")).hexdigest()[:16] if redacted_sys else ""

        snap_name = ""
        if save_bubble_snapshot:
            key_token = re.sub(r"[^a-zA-Z0-9_-]+", "", str(message_key or interaction_id or ""))[:24]
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%f")
            snap_name = f"bubble_{stamp}_{key_token}.json" if key_token else f"bubble_{stamp}.json"
            snap_payload = {
                "timestamp_utc": ts,
                "message_key": str(message_key or interaction_id or stamp),
                "session_id": str(session_id or "default"),
                "profile_name": str(profile_name or "Assistant"),
                "provider": str(provider or ""),
                "model": str(model or ""),
                "thinking_level": str(thinking_level or ""),
                "status": str(status or "OK"),
                "latency_ms": max(0, int(latency_ms or 0)),
                "usage": norm_usage,
                "canvas_enabled": bool(canvas_enabled),
                "canvas_action": str(canvas_action or "none"),
                "skipped_allotments": skipped,
                "tool_names": t_names,
                "tool_calls": t_calls,
                "bubble": b,
                "system_sha256": sys_sha,
                "perceived_system_instruction": redacted_sys,
                "perceived_prompt": redacted_prompt,
                "response_text": redacted_resp,
                "thought_text": redacted_thought,
                "error_code": str(error_code or ""),
                "error_summary": redacted_err,
            }
            try:
                (self.snapshots_dir / snap_name).write_text(
                    json.dumps(snap_payload, ensure_ascii=False, indent=2, default=str),
                    encoding="utf-8",
                )
                self._prune_old_snapshots()
            except OSError as exc:
                _LOGGER.warning("Failed writing turn perception snapshot %s: %s", snap_name, exc)
                snap_name = ""

        row_values = [
            ts,
            str(session_id or "default")[:120],
            str(profile_name or "Assistant")[:120],
            str(provider or "")[:60],
            str(model or "")[:120],
            str(thinking_level or "")[:40],
            str(status or "OK")[:40],
            max(0, int(latency_ms or 0)),
            len(redacted_prompt),
            len(redacted_sys),
            len(redacted_resp),
            len(redacted_thought),
            norm_usage["input_tokens"],
            norm_usage["output_tokens"],
            norm_usage["thought_tokens"],
            norm_usage["cached_tokens"],
            norm_usage["total_tokens"],
            _safe_int(b.get("turn"), 0),
            _safe_int(b.get("used_tokens"), 0),
            _safe_int(b.get("max_context_tokens"), 0),
            bool(b.get("rebuilt", False)),
            ",".join(skipped),
            bool(canvas_enabled),
            str(canvas_action or "none")[:40],
            len(t_names),
            ",".join(t_names)[:500],
            len(t_calls),
            str(previous_interaction_id or "")[:120],
            str(interaction_id or "")[:120],
            sys_sha,
            snap_name,
            str(error_code or "")[:60],
            redacted_err,
        ]

        with ResilientPIDLock(self.turns_path, timeout_seconds=10):
            doc = self._load_or_create(self.turns_path, "Turn_Telemetry", "Chat105_Turn_Telemetry", TURN_FIELDS)
            rec_uuid = bejson_core_add_record_105(doc, row_values)
            if len(doc["Values"]) > self.max_rows:
                doc["Values"] = doc["Values"][-self.max_rows :]
                fmap = bejson_core_get_field_map(doc)
                snap_idx = fmap["snapshot_file"]
                active_snaps = {str(r[snap_idx]) for r in doc["Values"] if snap_idx < len(r) and r[snap_idx]}
                self._prune_old_snapshots(active_snaps)
            self._save_doc(self.turns_path, doc)

        return {"record_uuid": rec_uuid, "snapshot_file": snap_name, "usage": norm_usage}

    def record_error(
        self,
        *,
        session_id: str,
        profile_name: str,
        provider: str,
        model: str,
        stage: str,
        error_type: str,
        message: str,
        error_code: str = "",
        http_status: int = 0,
        recovered: bool = False,
        latency_ms: int = 0,
    ) -> str:
        """Record a structured error row in error_ledger.105a.bejson."""
        ts = _utc_now_iso()
        row_values = [
            ts,
            str(session_id or "default")[:120],
            str(profile_name or "Assistant")[:120],
            str(provider or "")[:60],
            str(model or "")[:120],
            str(stage or "dispatch")[:60],
            str(error_type or "Exception")[:80],
            str(error_code or "")[:60],
            _safe_int(http_status, 0),
            bool(recovered),
            max(0, int(latency_ms or 0)),
            self._redact(message)[:800],
        ]
        with ResilientPIDLock(self.errors_path, timeout_seconds=10):
            doc = self._load_or_create(self.errors_path, "Error_Telemetry", "Chat105_Error_Ledger", ERROR_FIELDS)
            rec_uuid = bejson_core_add_record_105(doc, row_values)
            if len(doc["Values"]) > self.max_rows:
                doc["Values"] = doc["Values"][-self.max_rows :]
            self._save_doc(self.errors_path, doc)
        return rec_uuid

    def get_summary(self, *, limit: int = 50) -> Dict[str, Any]:
        """Compute aggregate token, latency, model/profile breakdowns, and recent turns/errors."""
        cap = max(1, min(200, int(limit)))
        turns: List[Dict[str, Any]] = []
        errors: List[Dict[str, Any]] = []

        if self.turns_path.is_file():
            try:
                t_doc = json.loads(self.turns_path.read_text(encoding="utf-8"))
                turns = [_row_to_dict(t_doc, r) for r in t_doc.get("Values", [])]
            except Exception as exc:
                _LOGGER.warning("Failed reading turn telemetry summary: %s", exc)

        if self.errors_path.is_file():
            try:
                e_doc = json.loads(self.errors_path.read_text(encoding="utf-8"))
                errors = [_row_to_dict(e_doc, r) for r in e_doc.get("Values", [])]
            except Exception as exc:
                _LOGGER.warning("Failed reading error ledger summary: %s", exc)

        totals = {
            "turns": len(turns),
            "ok_turns": 0,
            "fallback_turns": 0,
            "error_turns": 0,
            "error_events": len(errors),
            "input_tokens": 0,
            "output_tokens": 0,
            "thought_tokens": 0,
            "cached_tokens": 0,
            "total_tokens": 0,
            "avg_latency_ms": 0,
        }
        by_model: Dict[str, Dict[str, int]] = {}
        by_profile: Dict[str, Dict[str, int]] = {}
        latency_sum = 0

        for t in turns:
            st = str(t.get("status") or "OK")
            if st == "ERROR":
                totals["error_turns"] += 1
            elif st == "FALLBACK_OK":
                totals["fallback_turns"] += 1
                totals["ok_turns"] += 1
            else:
                totals["ok_turns"] += 1

            in_t = _safe_int(t.get("input_tokens"))
            out_t = _safe_int(t.get("output_tokens"))
            th_t = _safe_int(t.get("thought_tokens"))
            ca_t = _safe_int(t.get("cached_tokens"))
            tot_t = _safe_int(t.get("total_tokens"))
            lat = _safe_int(t.get("latency_ms"))
            latency_sum += lat

            totals["input_tokens"] += in_t
            totals["output_tokens"] += out_t
            totals["thought_tokens"] += th_t
            totals["cached_tokens"] += ca_t
            totals["total_tokens"] += tot_t

            m_key = str(t.get("model") or "unknown")
            mb = by_model.setdefault(m_key, {"turns": 0, "input_tokens": 0, "output_tokens": 0, "thought_tokens": 0, "total_tokens": 0, "errors": 0})
            mb["turns"] += 1
            mb["input_tokens"] += in_t
            mb["output_tokens"] += out_t
            mb["thought_tokens"] += th_t
            mb["total_tokens"] += tot_t
            if st == "ERROR":
                mb["errors"] += 1

            p_key = str(t.get("profile_name") or "Assistant")
            pb = by_profile.setdefault(p_key, {"turns": 0, "total_tokens": 0, "errors": 0})
            pb["turns"] += 1
            pb["total_tokens"] += tot_t
            if st == "ERROR":
                pb["errors"] += 1

        if turns:
            totals["avg_latency_ms"] = int(latency_sum / len(turns))

        return {
            "ok": True,
            "version": VERSION,
            "totals": totals,
            "by_model": by_model,
            "by_profile": by_profile,
            "recent_turns": list(reversed(turns[-cap:])),
            "recent_errors": list(reversed(errors[-cap:])),
        }

    def read_snapshot(self, snapshot_name: str) -> Dict[str, Any]:
        """Read a stored redacted perception snapshot by safe filename."""
        clean = str(snapshot_name or "").strip()
        if not _SNAPSHOT_NAME_RE.fullmatch(clean):
            raise ValueError(f"Invalid snapshot name: {snapshot_name!r}")
        target = (self.snapshots_dir / clean).resolve()
        if target.parent != self.snapshots_dir.resolve() or not target.is_file():
            raise FileNotFoundError(f"Snapshot not found: {clean}")
        return json.loads(target.read_text(encoding="utf-8"))

    def clear(self) -> Dict[str, Any]:
        """Reset both 105a telemetry ledgers and remove stored snapshots."""
        with ResilientPIDLock(self.turns_path, timeout_seconds=10):
            self._save_doc(self.turns_path, _new_105a_doc("Turn_Telemetry", "Chat105_Turn_Telemetry", TURN_FIELDS))
        with ResilientPIDLock(self.errors_path, timeout_seconds=10):
            self._save_doc(self.errors_path, _new_105a_doc("Error_Telemetry", "Chat105_Error_Ledger", ERROR_FIELDS))
        self._prune_old_snapshots(set())
        return {"ok": True, "cleared": True}
