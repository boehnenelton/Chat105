"""
Library:         lib_bejson_Pulsator_core.py
Family:          Pulsator
Module Purpose:  BEJSON 105SF Pulsator control-plane bus, fail-closed 105a KillswitchGuard,
                 and domain-agnostic PulseRunner with ResilientPIDLock and atomic writes.
Format_Scope:    105SF | 105a
Version:         1.0.0
Release_Version: 320
Date:            2026-12-15
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   063602e0-1d53-4cff-8ca1-3cbee27eaa41
"""
from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from lib_bejson_Pulsator_errors import (
    E_PULSATOR_BUS_INVALID,
    E_PULSATOR_CHANNEL_NOT_FOUND,
    E_PULSATOR_HANDLER_FAILED,
    E_PULSATOR_KILLSWITCH_CORRUPT,
    E_PULSATOR_LOCK_TIMEOUT,
    E_PULSATOR_PAUSED_TASK_NOT_FOUND,
    E_PULSATOR_SIGNAL_INVALID,
    E_PULSATOR_TASK_NOT_FOUND,
    E_PULSATOR_WRITE_FAILED,
    PulsatorError,
)
from lib_bejson_Pulsator_schemas import (
    CHANNEL_STATUSES,
    HEARTBEAT_OUTCOMES,
    KILLSWITCH_MODES,
    SIGNAL_STATUSES,
    TASK_STATUSES,
    create_killswitch_105a,
    create_pulsator_bus_105sf,
    resolve_core_dir,
    utc_now_iso,
)
from lib_bejson_Pulsator_validator import (
    validate_killswitch_doc,
    validate_pulsator_bus_doc,
)

VERSION = "2.3.1"
_LOGGER = logging.getLogger("lib_bejson_Pulsator_core")


def _import_core():
    core_dir = resolve_core_dir()
    if str(core_dir) not in sys.path:
        sys.path.insert(0, str(core_dir))
    import lib_bejson_Core_bejson_core as core  # type: ignore

    return core


def _row_to_dict(row: List[Any], fields: List[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {"record_uuid": row[0]}
    for i, fdef in enumerate(fields):
        out[fdef["name"]] = row[i + 1] if (i + 1) < len(row) else None
    return out


class KillswitchGuard:
    """Fail-closed 105a killswitch controller backed by ResilientPIDLock + atomic writes."""

    def __init__(self, path: str | Path, *, lock_timeout: int = 10) -> None:
        self.path = Path(path)
        self.lock_timeout = int(lock_timeout)
        self._core = _import_core()

    def ensure_initialized(
        self,
        *,
        default_mode: str = "RUN",
        updated_by: str = "system_init",
        reason: str = "Initial killswitch baseline",
    ) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._acquire_lock():
            if not self.path.is_file():
                doc = create_killswitch_105a(
                    default_mode=default_mode,
                    updated_by=updated_by,
                    reason=reason,
                )
                self._commit(doc)
        return self.path

    def _acquire_lock(self):
        try:
            return self._core.ResilientPIDLock(self.path, timeout_seconds=self.lock_timeout)
        except Exception as exc:
            raise PulsatorError(E_PULSATOR_LOCK_TIMEOUT, f"Killswitch lock failed: {self.path}", detail=str(exc)) from exc

    def _commit(self, doc: Dict[str, Any]) -> None:
        ok, errs = validate_killswitch_doc(doc)
        if not ok:
            raise PulsatorError(E_PULSATOR_KILLSWITCH_CORRUPT, "Refusing to write invalid killswitch", detail="; ".join(errs))
        wrote = self._core.bejson_core_atomic_write(str(self.path), doc)
        if wrote is False:
            raise PulsatorError(E_PULSATOR_WRITE_FAILED, f"Atomic write failed for {self.path}")

    def _load_validated(self) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        if not self.path.is_file():
            return None, f"Killswitch file missing: {self.path}"
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception as exc:
            return None, f"Killswitch JSON unreadable: {exc}"
        ok, errs = validate_killswitch_doc(doc)
        if not ok:
            return None, "; ".join(errs)
        return doc, None

    def get_rules(self) -> List[Dict[str, Any]]:
        doc, err = self._load_validated()
        if doc is None:
            return [{
                "record_uuid": "",
                "scope": "GLOBAL",
                "armed": True,
                "mode": "HALT",
                "reason": f"FAIL_CLOSED: {err}",
                "updated_utc": utc_now_iso(),
                "updated_by": "fail_closed_guard",
            }]
        return [_row_to_dict(r, doc["Fields"]) for r in doc.get("Values", [])]

    def check(self, scope: str = "GLOBAL") -> Tuple[str, str]:
        """Return (effective_mode, reason). Always fails closed to ('HALT', ...) on error."""
        doc, err = self._load_validated()
        if doc is None:
            return "HALT", f"FAIL_CLOSED: {err}"

        rules = {r["scope"]: r for r in (_row_to_dict(row, doc["Fields"]) for row in doc.get("Values", []))}
        global_rule = rules.get("GLOBAL")
        scope_rule = rules.get(scope) if scope != "GLOBAL" else None

        # GLOBAL HALT overrides everything.
        if global_rule and global_rule.get("mode") == "HALT":
            return "HALT", str(global_rule.get("reason") or "GLOBAL HALT")
        if scope_rule and scope_rule.get("mode") == "HALT":
            return "HALT", str(scope_rule.get("reason") or f"{scope} HALT")
        if global_rule and global_rule.get("mode") == "PAUSE":
            return "PAUSE", str(global_rule.get("reason") or "GLOBAL PAUSE")
        if scope_rule and scope_rule.get("mode") == "PAUSE":
            return "PAUSE", str(scope_rule.get("reason") or f"{scope} PAUSE")
        if scope_rule and scope_rule.get("mode") == "RUN":
            return "RUN", str(scope_rule.get("reason") or f"{scope} RUN")
        if global_rule and global_rule.get("mode") == "RUN":
            return "RUN", str(global_rule.get("reason") or "GLOBAL RUN")
        return "HALT", "FAIL_CLOSED: no GLOBAL or matching killswitch rule found"

    def set_mode(
        self,
        scope: str,
        mode: str,
        reason: str = "",
        *,
        updated_by: str = "operator",
    ) -> Dict[str, Any]:
        scope_clean = str(scope or "GLOBAL").strip()
        mode_clean = str(mode or "").strip().upper()
        if mode_clean not in KILLSWITCH_MODES:
            raise PulsatorError(E_PULSATOR_KILLSWITCH_CORRUPT, f"Invalid killswitch mode: {mode_clean!r}")
        if not scope_clean:
            raise PulsatorError(E_PULSATOR_KILLSWITCH_CORRUPT, "Killswitch scope cannot be empty")

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._acquire_lock():
            doc, _ = self._load_validated()
            if doc is None:
                doc = create_killswitch_105a(default_mode="RUN", updated_by=updated_by)

            fmap = self._core.bejson_core_get_field_map(doc)
            now = utc_now_iso()
            armed = mode_clean != "RUN"
            updated_row: Optional[List[Any]] = None

            for row in doc["Values"]:
                if row[fmap["scope"]] == scope_clean:
                    row[fmap["armed"]] = armed
                    row[fmap["mode"]] = mode_clean
                    row[fmap["reason"]] = reason or f"{scope_clean} set to {mode_clean}"
                    row[fmap["updated_utc"]] = now
                    row[fmap["updated_by"]] = updated_by
                    updated_row = row
                    break

            if updated_row is None:
                rec_uuid = self._core.bejson_core_add_record_105(
                    doc,
                    [scope_clean, armed, mode_clean, reason or f"{scope_clean} set to {mode_clean}", now, updated_by],
                )
                for row in doc["Values"]:
                    if row[0] == rec_uuid:
                        updated_row = row
                        break

            self._commit(doc)
            return _row_to_dict(updated_row, doc["Fields"]) if updated_row else {}


class PulsatorBus:
    """Locked, atomic BEJSON 105SF control-plane bus for channels, signals, tasks, and heartbeats."""

    def __init__(
        self,
        path: str | Path,
        *,
        lock_timeout: int = 10,
        max_heartbeats_per_channel: int = 100,
    ) -> None:
        self.path = Path(path)
        self.lock_timeout = int(lock_timeout)
        self.max_heartbeats_per_channel = max(1, int(max_heartbeats_per_channel))
        self._core = _import_core()

    def ensure_initialized(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._acquire_lock():
            if not self.path.is_file():
                doc = create_pulsator_bus_105sf()
                self._commit(doc)
        return self.path

    def _acquire_lock(self):
        try:
            return self._core.ResilientPIDLock(self.path, timeout_seconds=self.lock_timeout)
        except Exception as exc:
            raise PulsatorError(E_PULSATOR_LOCK_TIMEOUT, f"Bus lock failed: {self.path}", detail=str(exc)) from exc

    def _load(self) -> Dict[str, Any]:
        if not self.path.is_file():
            return create_pulsator_bus_105sf()
        try:
            doc = self._core.sf_core_load_file(self.path, validate=True)
        except Exception as exc:
            raise PulsatorError(E_PULSATOR_BUS_INVALID, f"Failed to load 105SF bus: {self.path}", detail=str(exc)) from exc
        ok, errs = validate_pulsator_bus_doc(doc)
        if not ok:
            raise PulsatorError(E_PULSATOR_BUS_INVALID, "Invalid Pulsator 105SF bus", detail="; ".join(errs))
        return doc

    def _commit(self, doc: Dict[str, Any]) -> None:
        ok, errs = validate_pulsator_bus_doc(doc)
        if not ok:
            raise PulsatorError(E_PULSATOR_BUS_INVALID, "Refusing to commit invalid 105SF bus", detail="; ".join(errs))
        self._core.sf_core_atomic_write(self.path, doc, validate=True)

    def _rows_as_dicts(self, doc: Dict[str, Any], entity: str) -> List[Dict[str, Any]]:
        fields = doc.get(f"Fields_{entity}", [])
        return [_row_to_dict(row, fields) for row in doc.get(f"Values_{entity}", [])]

    def _find_channel_uuid(self, doc: Dict[str, Any], channel_key: str) -> Optional[str]:
        fmap = self._core.sf_core_get_field_map(doc)["by_entity"]["PulseChannel"]["by_name_row"]
        key_idx = fmap["channel_key"]
        for row in doc["Values_PulseChannel"]:
            if row[key_idx] == channel_key or row[0] == channel_key:
                return row[0]
        return None

    # --- Channels -----------------------------------------------------------

    def register_channel(
        self,
        channel_key: str,
        domain: str,
        *,
        interval_sec: int = 30,
        status: str = "IDLE",
    ) -> str:
        if status not in CHANNEL_STATUSES:
            raise PulsatorError(E_PULSATOR_BUS_INVALID, f"Invalid channel status: {status!r}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._acquire_lock():
            doc = self._load()
            existing_uuid = self._find_channel_uuid(doc, channel_key)
            if existing_uuid:
                self._core.sf_core_update_record(
                    doc,
                    "PulseChannel",
                    existing_uuid,
                    {"domain": domain, "interval_sec": int(interval_sec), "status": status},
                )
                self._commit(doc)
                return existing_uuid

            rec_uuid = self._core.sf_core_add_record(
                doc,
                "PulseChannel",
                {
                    "channel_key": channel_key,
                    "domain": domain,
                    "interval_sec": int(interval_sec),
                    "status": status,
                    "last_tick_utc": None,
                    "last_error": None,
                },
            )
            self._commit(doc)
            return str(rec_uuid)

    def list_channels(self) -> List[Dict[str, Any]]:
        doc = self._load()
        return self._rows_as_dicts(doc, "PulseChannel")

    def get_channel(self, channel_key: str) -> Optional[Dict[str, Any]]:
        for ch in self.list_channels():
            if ch["channel_key"] == channel_key or ch["record_uuid"] == channel_key:
                return ch
        return None

    # --- Signals ------------------------------------------------------------

    def dispatch_signal(
        self,
        source_channel_key: str,
        signal_type: str,
        payload: Optional[Dict[str, Any]] = None,
        *,
        target_channel_key: Optional[str] = None,
        signal_key: Optional[str] = None,
    ) -> str:
        if payload is not None and not isinstance(payload, dict):
            raise PulsatorError(E_PULSATOR_SIGNAL_INVALID, "Signal payload must be a JSON object")
        with self._acquire_lock():
            doc = self._load()
            src_uuid = self._find_channel_uuid(doc, source_channel_key)
            if not src_uuid:
                raise PulsatorError(E_PULSATOR_CHANNEL_NOT_FOUND, f"Source channel not registered: {source_channel_key!r}")
            tgt_uuid = None
            if target_channel_key:
                tgt_uuid = self._find_channel_uuid(doc, target_channel_key)
                if not tgt_uuid:
                    raise PulsatorError(E_PULSATOR_CHANNEL_NOT_FOUND, f"Target channel not registered: {target_channel_key!r}")

            sig_key = signal_key or f"SIG-{uuid.uuid4().hex[:8].upper()}"
            rec_uuid = self._core.sf_core_add_record(
                doc,
                "SignalDispatch",
                {
                    "signal_key": sig_key,
                    "source_channel_fk": src_uuid,
                    "target_channel_fk": tgt_uuid,
                    "signal_type": str(signal_type),
                    "payload": payload if payload is not None else {},
                    "status": "PENDING",
                    "dispatched_utc": utc_now_iso(),
                },
            )
            self._commit(doc)
            return str(rec_uuid)

    def list_signals(
        self,
        *,
        target_channel_key: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        doc = self._load()
        channels_by_uuid = {c["record_uuid"]: c["channel_key"] for c in self._rows_as_dicts(doc, "PulseChannel")}
        tgt_uuid = self._find_channel_uuid(doc, target_channel_key) if target_channel_key else None
        out: List[Dict[str, Any]] = []
        for row in self._rows_as_dicts(doc, "SignalDispatch"):
            if target_channel_key and row["target_channel_fk"] != tgt_uuid:
                continue
            if status and row["status"] != status:
                continue
            row["source_channel_key"] = channels_by_uuid.get(row["source_channel_fk"])
            row["target_channel_key"] = channels_by_uuid.get(row["target_channel_fk"])
            out.append(row)
        return out[-limit:] if limit > 0 else out

    def mark_signal_status(self, signal_uuid: str, status: str) -> None:
        if status not in SIGNAL_STATUSES:
            raise PulsatorError(E_PULSATOR_SIGNAL_INVALID, f"Invalid signal status: {status!r}")
        with self._acquire_lock():
            doc = self._load()
            self._core.sf_core_update_record(doc, "SignalDispatch", signal_uuid, {"status": status})
            self._commit(doc)

    # --- Tasks & Paused Tasks ----------------------------------------------

    def enqueue_task(
        self,
        task_spec: Dict[str, Any],
        *,
        channel_key: Optional[str] = None,
        signal_uuid: Optional[str] = None,
        priority: int = 5,
        task_key: Optional[str] = None,
    ) -> str:
        if not isinstance(task_spec, dict):
            raise PulsatorError(E_PULSATOR_BUS_INVALID, "task_spec must be a JSON object")
        with self._acquire_lock():
            doc = self._load()
            ch_uuid = None
            if channel_key:
                ch_uuid = self._find_channel_uuid(doc, channel_key)
                if not ch_uuid:
                    raise PulsatorError(E_PULSATOR_CHANNEL_NOT_FOUND, f"Channel not registered: {channel_key!r}")

            t_key = task_key or f"TSK-{uuid.uuid4().hex[:8].upper()}"
            rec_uuid = self._core.sf_core_add_record(
                doc,
                "TaskQueue",
                {
                    "task_key": t_key,
                    "signal_fk": signal_uuid,
                    "channel_fk": ch_uuid,
                    "priority": int(priority),
                    "task_spec": task_spec,
                    "status": "PENDING",
                    "updated_utc": utc_now_iso(),
                },
            )
            self._commit(doc)
            return str(rec_uuid)

    def list_tasks(
        self,
        *,
        channel_key: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        doc = self._load()
        channels_by_uuid = {c["record_uuid"]: c["channel_key"] for c in self._rows_as_dicts(doc, "PulseChannel")}
        ch_uuid = self._find_channel_uuid(doc, channel_key) if channel_key else None
        out: List[Dict[str, Any]] = []
        for row in self._rows_as_dicts(doc, "TaskQueue"):
            if channel_key and row["channel_fk"] != ch_uuid:
                continue
            if status and row["status"] != status:
                continue
            row["channel_key"] = channels_by_uuid.get(row["channel_fk"])
            out.append(row)
        out.sort(key=lambda r: (r["priority"] if r["priority"] is not None else 999, r["updated_utc"] or ""))
        return out[:limit] if limit > 0 else out

    def claim_next_task(self, channel_key: str) -> Optional[Dict[str, Any]]:
        with self._acquire_lock():
            doc = self._load()
            ch_uuid = self._find_channel_uuid(doc, channel_key)
            if not ch_uuid:
                raise PulsatorError(E_PULSATOR_CHANNEL_NOT_FOUND, f"Channel not registered: {channel_key!r}")
            candidates = [
                r for r in self._rows_as_dicts(doc, "TaskQueue")
                if r["channel_fk"] == ch_uuid and r["status"] == "PENDING"
            ]
            if not candidates:
                return None
            candidates.sort(key=lambda r: (r["priority"] if r["priority"] is not None else 999, r["updated_utc"] or ""))
            chosen = candidates[0]
            self._core.sf_core_update_record(
                doc,
                "TaskQueue",
                chosen["record_uuid"],
                {"status": "IN_PROGRESS", "updated_utc": utc_now_iso()},
            )
            self._commit(doc)
            chosen["status"] = "IN_PROGRESS"
            return chosen

    def complete_task(self, task_uuid: str, *, status: str = "COMPLETED") -> None:
        if status not in TASK_STATUSES:
            raise PulsatorError(E_PULSATOR_BUS_INVALID, f"Invalid task status: {status!r}")
        with self._acquire_lock():
            doc = self._load()
            existing = self._core.sf_core_get_by_uuid(doc, "TaskQueue", task_uuid)
            if existing is None:
                raise PulsatorError(E_PULSATOR_TASK_NOT_FOUND, f"Task not found: {task_uuid}")
            self._core.sf_core_update_record(
                doc,
                "TaskQueue",
                task_uuid,
                {"status": status, "updated_utc": utc_now_iso()},
            )
            self._commit(doc)

    def pause_task(
        self,
        task_uuid: str,
        reason: str,
        *,
        checkpoint: Optional[Dict[str, Any]] = None,
        resume_after_utc: Optional[str] = None,
        pause_key: Optional[str] = None,
    ) -> str:
        with self._acquire_lock():
            doc = self._load()
            existing = self._core.sf_core_get_by_uuid(doc, "TaskQueue", task_uuid)
            if existing is None:
                raise PulsatorError(E_PULSATOR_TASK_NOT_FOUND, f"Task not found: {task_uuid}")
            self._core.sf_core_update_record(
                doc,
                "TaskQueue",
                task_uuid,
                {"status": "PAUSED", "updated_utc": utc_now_iso()},
            )
            p_key = pause_key or f"PAU-{uuid.uuid4().hex[:8].upper()}"
            pause_uuid = self._core.sf_core_add_record(
                doc,
                "PausedTask",
                {
                    "pause_key": p_key,
                    "task_fk": task_uuid,
                    "reason": str(reason),
                    "resume_after_utc": resume_after_utc,
                    "checkpoint": checkpoint if isinstance(checkpoint, dict) else {},
                },
            )
            self._commit(doc)
            return str(pause_uuid)

    def list_paused_tasks(self) -> List[Dict[str, Any]]:
        doc = self._load()
        return self._rows_as_dicts(doc, "PausedTask")

    def resume_task(self, pause_or_task_uuid: str) -> str:
        """Resume a paused task by either PausedTask.record_uuid or TaskQueue.record_uuid."""
        with self._acquire_lock():
            doc = self._load()
            paused_rows = self._rows_as_dicts(doc, "PausedTask")
            target_pause = None
            for row in paused_rows:
                if row["record_uuid"] == pause_or_task_uuid or row["task_fk"] == pause_or_task_uuid:
                    target_pause = row
                    break
            if target_pause is None:
                raise PulsatorError(E_PULSATOR_PAUSED_TASK_NOT_FOUND, f"Paused task not found: {pause_or_task_uuid}")
            task_uuid = target_pause["task_fk"]
            self._core.sf_core_delete_record(doc, "PausedTask", target_pause["record_uuid"])
            self._core.sf_core_update_record(
                doc,
                "TaskQueue",
                task_uuid,
                {"status": "PENDING", "updated_utc": utc_now_iso()},
            )
            self._commit(doc)
            return str(task_uuid)

    # --- Heartbeat Log (Bounded Ring Buffer) -------------------------------

    def record_heartbeat(
        self,
        channel_key: str,
        outcome: str,
        duration_ms: int,
        summary: str = "",
        *,
        channel_status: Optional[str] = None,
        last_error: Optional[str] = None,
    ) -> str:
        if outcome not in HEARTBEAT_OUTCOMES:
            raise PulsatorError(E_PULSATOR_BUS_INVALID, f"Invalid heartbeat outcome: {outcome!r}")
        with self._acquire_lock():
            doc = self._load()
            ch_uuid = self._find_channel_uuid(doc, channel_key)
            if not ch_uuid:
                raise PulsatorError(E_PULSATOR_CHANNEL_NOT_FOUND, f"Channel not registered: {channel_key!r}")

            now = utc_now_iso()
            hb_uuid = self._core.sf_core_add_record(
                doc,
                "HeartbeatLog",
                {
                    "channel_fk": ch_uuid,
                    "tick_utc": now,
                    "outcome": outcome,
                    "duration_ms": max(0, int(duration_ms)),
                    "summary": str(summary),
                },
            )

            updates: Dict[str, Any] = {"last_tick_utc": now}
            if channel_status and channel_status in CHANNEL_STATUSES:
                updates["status"] = channel_status
            if last_error is not None:
                updates["last_error"] = last_error
            self._core.sf_core_update_record(doc, "PulseChannel", ch_uuid, updates)

            # Enforce bounded ring buffer per channel.
            fmap = self._core.sf_core_get_field_map(doc)["by_entity"]["HeartbeatLog"]["by_name_row"]
            ch_idx = fmap["channel_fk"]
            ch_rows = [r[0] for r in doc["Values_HeartbeatLog"] if r[ch_idx] == ch_uuid]
            overflow = len(ch_rows) - self.max_heartbeats_per_channel
            if overflow > 0:
                for old_uuid in ch_rows[:overflow]:
                    self._core.sf_core_delete_record(doc, "HeartbeatLog", old_uuid)

            self._commit(doc)
            return str(hb_uuid)

    def list_heartbeats(self, *, channel_key: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        doc = self._load()
        channels_by_uuid = {c["record_uuid"]: c["channel_key"] for c in self._rows_as_dicts(doc, "PulseChannel")}
        ch_uuid = self._find_channel_uuid(doc, channel_key) if channel_key else None
        out: List[Dict[str, Any]] = []
        for row in self._rows_as_dicts(doc, "HeartbeatLog"):
            if channel_key and row["channel_fk"] != ch_uuid:
                continue
            row["channel_key"] = channels_by_uuid.get(row["channel_fk"])
            out.append(row)
        return out[-limit:] if limit > 0 else out

    # --- Status Snapshot ---------------------------------------------------

    def status_snapshot(self, killswitch: Optional[KillswitchGuard] = None) -> Dict[str, Any]:
        doc = self._load()
        channels = self._rows_as_dicts(doc, "PulseChannel")
        signals = self.list_signals(limit=25)
        tasks = self.list_tasks(limit=25)
        paused = self._rows_as_dicts(doc, "PausedTask")
        heartbeats = self.list_heartbeats(limit=25)
        ks_rules = killswitch.get_rules() if killswitch else []
        global_mode, global_reason = killswitch.check("GLOBAL") if killswitch else ("UNKNOWN", "")

        return {
            "format_version": doc.get("Format_Version"),
            "bus_path": str(self.path),
            "killswitch_mode": global_mode,
            "killswitch_reason": global_reason,
            "killswitch_rules": ks_rules,
            "counts": {
                "channels": len(channels),
                "signals_pending": sum(1 for s in self._rows_as_dicts(doc, "SignalDispatch") if s["status"] == "PENDING"),
                "tasks_pending": sum(1 for t in self._rows_as_dicts(doc, "TaskQueue") if t["status"] == "PENDING"),
                "tasks_paused": len(paused),
                "heartbeats_stored": len(doc.get("Values_HeartbeatLog", [])),
            },
            "channels": channels,
            "signals": signals,
            "tasks": tasks,
            "paused_tasks": paused,
            "heartbeats": heartbeats,
            "snapshot_utc": utc_now_iso(),
        }


@dataclass
class PulseTickResult:
    channel_key: str
    outcome: str
    duration_ms: int
    killswitch_mode: str
    signals_processed: int = 0
    task_uuid: Optional[str] = None
    summary: str = ""
    details: Dict[str, Any] = field(default_factory=dict)


class PulseRunner:
    """Domain-agnostic single-tick and interval-loop runner over PulsatorBus + KillswitchGuard."""

    def __init__(
        self,
        bus: PulsatorBus,
        killswitch: KillswitchGuard,
        channel_key: str,
        handler: Callable[[Dict[str, Any]], Dict[str, Any]],
        *,
        domain: str = "generic",
        interval_sec: int = 30,
    ) -> None:
        self.bus = bus
        self.killswitch = killswitch
        self.channel_key = channel_key
        self.handler = handler
        self.domain = domain
        self.interval_sec = max(1, int(interval_sec))
        self._stop_requested = False

        self.bus.ensure_initialized()
        self.bus.register_channel(channel_key, domain, interval_sec=self.interval_sec, status="IDLE")

    def stop(self) -> None:
        self._stop_requested = True

    def run_once(self) -> PulseTickResult:
        t0 = time.monotonic()
        mode, reason = self.killswitch.check(self.channel_key)
        if mode != "RUN":
            outcome = "SKIPPED_HALTED" if mode == "HALT" else "SKIPPED_PAUSED"
            ch_status = "DISABLED" if mode == "HALT" else "PAUSED"
            elapsed = int((time.monotonic() - t0) * 1000)
            self.bus.record_heartbeat(
                self.channel_key,
                outcome,
                elapsed,
                f"Blocked by killswitch ({mode}): {reason}",
                channel_status=ch_status,
            )
            return PulseTickResult(
                channel_key=self.channel_key,
                outcome=outcome,
                duration_ms=elapsed,
                killswitch_mode=mode,
                summary=reason,
            )

        pending_signals = self.bus.list_signals(target_channel_key=self.channel_key, status="PENDING", limit=20)
        claimed_task = self.bus.claim_next_task(self.channel_key)

        if not pending_signals and claimed_task is None:
            elapsed = int((time.monotonic() - t0) * 1000)
            self.bus.record_heartbeat(
                self.channel_key,
                "IDLE",
                elapsed,
                "No pending signals or tasks",
                channel_status="IDLE",
            )
            return PulseTickResult(
                channel_key=self.channel_key,
                outcome="IDLE",
                duration_ms=elapsed,
                killswitch_mode=mode,
                summary="No pending signals or tasks",
            )

        context = {
            "channel_key": self.channel_key,
            "domain": self.domain,
            "signals": pending_signals,
            "task": claimed_task,
            "bus": self.bus,
        }

        try:
            result = self.handler(context) or {}
            for sig in pending_signals:
                self.bus.mark_signal_status(sig["record_uuid"], "PROCESSED")
            if claimed_task is not None:
                if result.get("pause_reason"):
                    self.bus.pause_task(
                        claimed_task["record_uuid"],
                        str(result["pause_reason"]),
                        checkpoint=result.get("checkpoint") if isinstance(result.get("checkpoint"), dict) else {},
                    )
                else:
                    self.bus.complete_task(claimed_task["record_uuid"], status="COMPLETED")
            elapsed = int((time.monotonic() - t0) * 1000)
            summary = str(result.get("summary") or f"Processed {len(pending_signals)} signal(s)")
            self.bus.record_heartbeat(
                self.channel_key,
                "OK",
                elapsed,
                summary,
                channel_status="ACTIVE",
                last_error="",
            )
            return PulseTickResult(
                channel_key=self.channel_key,
                outcome="OK",
                duration_ms=elapsed,
                killswitch_mode=mode,
                signals_processed=len(pending_signals),
                task_uuid=claimed_task["record_uuid"] if claimed_task else None,
                summary=summary,
                details=result,
            )
        except Exception as exc:
            _LOGGER.exception("Pulsator handler failed on channel %s", self.channel_key)
            for sig in pending_signals:
                try:
                    self.bus.mark_signal_status(sig["record_uuid"], "FAILED")
                except Exception:
                    pass
            if claimed_task is not None:
                try:
                    self.bus.complete_task(claimed_task["record_uuid"], status="FAILED")
                except Exception:
                    pass
            elapsed = int((time.monotonic() - t0) * 1000)
            self.bus.record_heartbeat(
                self.channel_key,
                "ERROR",
                elapsed,
                f"Handler error: {exc}",
                channel_status="ERROR",
                last_error=str(exc),
            )
            raise PulsatorError(E_PULSATOR_HANDLER_FAILED, f"Handler failed on {self.channel_key}", detail=str(exc)) from exc

    def run_forever(self, *, max_ticks: Optional[int] = None) -> int:
        ticks = 0
        self._stop_requested = False
        while not self._stop_requested:
            try:
                self.run_once()
            except PulsatorError:
                pass
            ticks += 1
            if max_ticks is not None and ticks >= max_ticks:
                break
            time.sleep(self.interval_sec)
        return ticks
