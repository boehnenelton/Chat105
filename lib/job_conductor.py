"""
Library:         job_conductor.py
Family:          Chat105
Module Purpose:  JobConductor bridging Lib_PY/Job (JobRunner), a pure BEJSON 105a Profile Ledger,
                 and Chat105's AI_Core dispatcher for multi-step specialist jobs.
Version:         1.1.0
Release_Version: 320
Author:          Elton Boehnen · boehnenelton2024@gmail.com
"""
from __future__ import annotations

import json
import logging
import re
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

_LIB_DIR = Path(__file__).resolve().parent
for _fam in ("Core", "Job", "AI_Core", "AI_Extensions"):
    _fam_dir = _LIB_DIR / _fam
    if _fam_dir.is_dir() and str(_fam_dir) not in sys.path:
        sys.path.insert(0, str(_fam_dir))

from lib_bejson_Core_bejson_core import (  # noqa: E402
    bejson_core_add_record_105,
    bejson_core_atomic_write,
    bejson_core_define_field,
    bejson_core_get_field_map,
)
from lib_bejson_Core_bejson_validator import validate_bejson  # noqa: E402
from lib_bejson_AI_Core_profiles import ai_profiles_load, ai_profiles_row  # noqa: E402
import lib_bejson_Job_job_core as jc  # noqa: E402
import lib_bejson_Job_job_runner as jr  # noqa: E402
import lib_bejson_Job_job_validator as jv  # noqa: E402

logger = logging.getLogger("job_conductor")

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_PROFILE_KEY_RE = re.compile(r"^[a-zA-Z0-9_-]{1,80}$")
MAX_TASKS_PER_JOB = 50
MAX_AUTO_TICKS = 50
MIN_API_INTERVAL_SEC = 1.0
MAX_API_INTERVAL_SEC = 3600.0


def _validate_profile_key(profile_key: str) -> str:
    key = str(profile_key or "").strip()
    if not _PROFILE_KEY_RE.fullmatch(key):
        raise ValueError(f"Invalid profile_key: {profile_key!r}")
    return key
_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "your", "you",
    "are", "was", "were", "will", "have", "has", "not", "but", "can", "all",
    "any", "use", "using", "based", "file", "files", "task", "step", "build",
    "create", "make", "write", "run", "check", "update", "data", "system",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slugify(name: str) -> str:
    slug = _SLUG_RE.sub("_", str(name or "").strip().lower()).strip("_")
    return slug or f"job_{int(time.time())}"


def _extract_tokens(text: str) -> List[str]:
    out: List[str] = []
    seen = set()
    for tok in _TOKEN_RE.findall(str(text or "").lower()):
        for part in [tok] + tok.split("_"):
            if len(part) >= 3 and part not in _STOPWORDS and part not in seen:
                seen.add(part)
                out.append(part)
    return out


def _new_profile_ledger_doc() -> Dict[str, Any]:
    doc: Dict[str, Any] = {
        "Format": "BEJSON",
        "Format_Version": "105a",
        "Format_Creator": "Elton Boehnen",
        "Records_Type": ["Profile_Ledger_Entry"],
        "Ledger_Type": "Chat105_Profile_Ledger",
        "Fields": [],
        "Values": [],
    }
    for fname, ftype in (
        ("profile_key", "string"),
        ("display_name", "string"),
        ("role_summary", "string"),
        ("domain_tags", "string"),
        ("preferred_gate", "string"),
        ("enabled", "boolean"),
        ("priority", "integer"),
        ("profile_path", "string"),
        ("updated_at", "string"),
    ):
        bejson_core_define_field(doc, fname, ftype)
    return doc


def _row_to_dict(doc: Dict[str, Any], row: List[Any]) -> Dict[str, Any]:
    fmap = bejson_core_get_field_map(doc)
    rec: Dict[str, Any] = {"record_uuid": row[0]}
    for name, idx in fmap.items():
        if idx < len(row):
            rec[name] = row[idx]
    return rec


class JobConductor:
    """
    Conducts Lib_PY/Job multi-step execution with:
      - Pure BEJSON 105a Profile Ledger (auto-synced from Chat105/profiles/*.105.bejson)
      - Native in-process run-mode guard (RUN / PAUSE / HALT)
      - Chat105 AI_Core dispatcher (isolated job:<slug>:<profile> sessions)
      - Background auto-run loop until job_complete, max_ticks, gate pause, or HALT
    """

    VALID_RUN_MODES = ("RUN", "PAUSE", "HALT")

    def __init__(
        self,
        jobs_root: Path,
        profiles_dir: Path,
        ledger_path: Path,
        ai_executor_factory: Optional[Callable[[str, Dict[str, Any], str], jr.Executor]] = None,
    ) -> None:
        self.jobs_root = Path(jobs_root)
        self.jobs_dir = self.jobs_root / "jobs"
        self.profiles_dir = Path(profiles_dir)
        self.ledger_path = Path(ledger_path)
        self.ai_executor_factory = ai_executor_factory

        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._step_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._auto_thread: Optional[threading.Thread] = None
        self._run_mode: str = "RUN"
        self._run_mode_reason: str = "Ready"
        self._auto_state: Dict[str, Any] = {
            "running": False,
            "job_slug": None,
            "routing_mode": "auto-ledger",
            "pinned_profile": None,
            "gate_profile": "standard",
            "interval_sec": 10,
            "max_ticks": 10,
            "ticks_run": 0,
            "last_outcome": None,
            "last_profile": None,
            "last_task_id": None,
            "last_message": "",
            "started_at": None,
            "stopped_at": None,
        }
        self.ensure_ledger_initialized()

    def get_run_mode(self) -> Tuple[str, str]:
        with self._lock:
            return self._run_mode, self._run_mode_reason

    def set_run_mode(self, mode: str, reason: str = "") -> Tuple[str, str]:
        clean = str(mode or "").strip().upper()
        if clean not in self.VALID_RUN_MODES:
            raise ValueError(f"Invalid run mode: {mode!r}; expected one of {self.VALID_RUN_MODES}")
        with self._lock:
            self._run_mode = clean
            self._run_mode_reason = str(reason or f"Mode set to {clean}").strip()
            if clean != "RUN":
                self._stop_event.set()
            return self._run_mode, self._run_mode_reason

    # ── Profile Ledger (Pure 105a) ───────────────────────────────────────────

    def ensure_ledger_initialized(self) -> Dict[str, Any]:
        with self._lock:
            if not self.ledger_path.exists():
                return self.sync_profile_ledger()
            return json.loads(self.ledger_path.read_text(encoding="utf-8"))

    def _save_ledger(self, doc: Dict[str, Any]) -> None:
        res = validate_bejson(doc)
        if not res.valid:
            raise ValueError(f"Profile Ledger 105a validation failed: {res.errors}")
        bejson_core_atomic_write(self.ledger_path, doc)

    def sync_profile_ledger(self) -> Dict[str, Any]:
        """Scan profiles_dir/*.105.bejson and sync into profile_ledger.105a.bejson while preserving manual overrides."""
        with self._lock:
            existing_by_key: Dict[str, Dict[str, Any]] = {}
            if self.ledger_path.exists():
                try:
                    old_doc = json.loads(self.ledger_path.read_text(encoding="utf-8"))
                    for row in old_doc.get("Values", []):
                        entry = _row_to_dict(old_doc, row)
                        existing_by_key[str(entry.get("profile_key", ""))] = entry
                except Exception as exc:
                    logger.warning("Rebuilding unreadable profile ledger: %s", exc)

            doc = _new_profile_ledger_doc()
            now = _utc_now()
            if self.profiles_dir.exists():
                for p_path in sorted(
                    p for p in self.profiles_dir.rglob("*.105.bejson")
                    if p.is_file() and not any(part.startswith(".") for part in p.relative_to(self.profiles_dir).parts)
                ):
                    profile_key = p_path.name.replace(".105.bejson", "")
                    try:
                        p_doc = ai_profiles_load(p_path)
                        p_row = ai_profiles_row(p_doc)
                    except Exception as exc:
                        logger.warning("Skipping profile %s during ledger sync: %s", p_path.name, exc)
                        continue

                    display_name = str(p_row.get("Name") or profile_key).strip()
                    archetype = str(p_row.get("Archetype") or "").strip()
                    persona = str(p_row.get("Persona") or "").strip()
                    job_type = str(p_row.get("Job_Type") or "").strip()
                    role_summary = (archetype or persona or display_name)[:180]

                    prev = existing_by_key.get(profile_key)
                    if prev:
                        domain_tags = str(prev.get("domain_tags") or "")
                        preferred_gate = str(prev.get("preferred_gate") or "standard")
                        enabled = bool(prev.get("enabled", True))
                        priority = int(prev.get("priority", 5))
                    else:
                        tag_tokens = _extract_tokens(f"{profile_key} {display_name} {archetype} {job_type}")[:12]
                        domain_tags = "|".join(tag_tokens)
                        preferred_gate = "standard"
                        enabled = True
                        priority = 10 if profile_key == "default" else 5

                    bejson_core_add_record_105(
                        doc,
                        [
                            profile_key,
                            display_name,
                            role_summary,
                            domain_tags,
                            preferred_gate,
                            enabled,
                            priority,
                            p_path.name,
                            now,
                        ],
                    )
            self._save_ledger(doc)
            return doc

    def list_profile_ledger(self) -> List[Dict[str, Any]]:
        with self._lock:
            doc = self.ensure_ledger_initialized()
            entries = [_row_to_dict(doc, row) for row in doc.get("Values", [])]
            entries.sort(key=lambda e: (int(e.get("priority", 5)), str(e.get("profile_key", ""))))
            return entries

    def update_ledger_entry(
        self,
        profile_key: str,
        *,
        enabled: Optional[bool] = None,
        domain_tags: Optional[str] = None,
        priority: Optional[int] = None,
        preferred_gate: Optional[str] = None,
    ) -> Dict[str, Any]:
        profile_key = _validate_profile_key(profile_key)
        with self._lock:
            doc = self.ensure_ledger_initialized()
            fmap = bejson_core_get_field_map(doc)
            key_idx = fmap["profile_key"]
            target_row = None
            for row in doc.get("Values", []):
                if row[key_idx] == profile_key:
                    target_row = row
                    break
            if target_row is None:
                raise KeyError(f"Profile '{profile_key}' not found in ledger")

            if enabled is not None:
                target_row[fmap["enabled"]] = bool(enabled)
            if domain_tags is not None:
                cleaned = "|".join(t.strip().lower() for t in str(domain_tags).replace(",", "|").split("|") if t.strip())
                target_row[fmap["domain_tags"]] = cleaned
            if priority is not None:
                target_row[fmap["priority"]] = max(1, min(99, int(priority)))
            if preferred_gate is not None:
                gate = str(preferred_gate).strip().lower()
                if gate not in jr.GATE_PROFILES:
                    raise ValueError(f"Invalid gate profile '{gate}'; expected one of {jr.GATE_PROFILES}")
                target_row[fmap["preferred_gate"]] = gate
            target_row[fmap["updated_at"]] = _utc_now()
            self._save_ledger(doc)
            return _row_to_dict(doc, target_row)

    def pick_profile_for_task(
        self,
        task_dict: Dict[str, Any],
        *,
        routing_mode: str = "auto-ledger",
        pinned_profile: Optional[str] = None,
    ) -> Tuple[str, str]:
        """Select the best specialist profile from the Profile Ledger for a JobTask."""
        entries = self.list_profile_ledger()
        enabled_entries = [e for e in entries if e.get("enabled")]
        if not enabled_entries:
            enabled_entries = entries

        if routing_mode == "pinned" and pinned_profile:
            return _validate_profile_key(pinned_profile), "pinned_by_user"

        # Check explicit profile hint in task_context (e.g. "profile:code_sentinel")
        for ctx_item in task_dict.get("task_context") or []:
            text = str(ctx_item or "").strip()
            if text.lower().startswith("profile:"):
                hinted = text.split(":", 1)[1].strip()
                if hinted:
                    return _validate_profile_key(hinted), "pinned_in_task_context"

        task_text = " ".join([
            str(task_dict.get("task_name") or ""),
            str(task_dict.get("task_description") or ""),
            " ".join(str(c) for c in (task_dict.get("task_context") or [])),
        ])
        task_tokens = set(_extract_tokens(task_text))

        best_key = "default"
        best_score = 0
        best_hits: List[str] = []

        for entry in enabled_entries:
            pkey = str(entry.get("profile_key") or "")
            if not pkey or pkey == "default":
                continue
            tags = {t.strip().lower() for t in str(entry.get("domain_tags") or "").split("|") if t.strip()}
            role_tokens = set(_extract_tokens(str(entry.get("role_summary") or "")))
            direct_hits = sorted(task_tokens & tags)
            role_hits = sorted((task_tokens & role_tokens) - set(direct_hits))
            score = len(direct_hits) * 3 + len(role_hits)
            # Small bonus if the exact profile_key appears in the task text
            if pkey.lower() in task_text.lower():
                score += 5
            if score > best_score:
                best_score = score
                best_key = pkey
                best_hits = direct_hits + role_hits

        if best_score > 0:
            return best_key, f"ledger_match(score={best_score}, tags={','.join(best_hits[:4])})"
        if any(e.get("profile_key") == "default" for e in enabled_entries):
            return "default", "ledger_default_fallback"
        if enabled_entries:
            return str(enabled_entries[0]["profile_key"]), "ledger_first_enabled"
        return "default", "fallback_default"

    # ── Job Management (Lib_PY/Job) ──────────────────────────────────────────

    def _job_path(self, slug: str) -> Path:
        safe = _slugify(slug)
        return self.jobs_dir / f"{safe}.bejson"

    def list_jobs(self) -> List[Dict[str, Any]]:
        jobs: List[Dict[str, Any]] = []
        for path in sorted(self.jobs_dir.glob("*.bejson")):
            slug = path.stem
            try:
                runner = jr.JobRunner(str(self.jobs_root), str(path))
                doc = runner.load()
                info = runner.inspect()
                prog = jc.bejson_job_core_progress(doc)
                total_t = int(prog.get("total", len(doc.get("Values", []))))
                comp_t = int(prog.get("complete", prog.get("completed", 0)))
                pend_t = max(0, total_t - comp_t)
                jobs.append({
                    "slug": slug,
                    "path": str(path.relative_to(self.jobs_root)),
                    "title": doc.get("Job_Name") or info.get("job_name") or slug,
                    "status": doc.get("Job_Status") or info.get("status") or ("complete" if total_t and pend_t == 0 else "active"),
                    "total_tasks": total_t,
                    "completed_tasks": comp_t,
                    "pending_tasks": pend_t,
                    "next_task": info.get("next_task"),
                })
            except Exception as exc:
                logger.warning("Skipping unreadable job %s: %s", path.name, exc)
        return jobs

    def create_job(
        self,
        title: str,
        tasks: List[Dict[str, Any]],
        *,
        slug: Optional[str] = None,
        overwrite: bool = False,
    ) -> Dict[str, Any]:
        clean_title = str(title or "").strip()[:200]
        if not clean_title:
            raise ValueError("Job title is required")
        if not isinstance(tasks, list) or not tasks:
            raise ValueError("At least one task is required")
        if len(tasks) > MAX_TASKS_PER_JOB:
            raise ValueError(f"Too many tasks (max {MAX_TASKS_PER_JOB})")

        norm_tasks: List[Dict[str, Any]] = []
        for idx, t in enumerate(tasks, 1):
            if not isinstance(t, dict):
                raise ValueError(f"Task #{idx} must be an object")
            name = str(t.get("name") or t.get("task_name") or f"Task {idx}").strip()[:200]
            desc = str(t.get("description") or t.get("task_description") or name).strip()[:4000]
            ctx = [str(c)[:500] for c in (t.get("context") or t.get("task_context") or [])][:20]
            if t.get("profile_key"):
                ctx.append(f"profile:{_validate_profile_key(str(t['profile_key']))}")
            norm_tasks.append({
                "name": name,
                "description": desc,
                "context": ctx,
                "audit_enabled": bool(t.get("audit_enabled", True)),
            })

        job_slug = _slugify(slug or clean_title)[:80]
        path = self._job_path(job_slug)
        if path.exists() and not overwrite:
            raise FileExistsError(f"Job '{job_slug}' already exists")
        doc = jc.bejson_job_core_new_job(clean_title, norm_tasks)
        jc.bejson_job_core_save(str(path), doc)
        return self.inspect_job(job_slug)

    def inspect_job(self, slug: str) -> Dict[str, Any]:
        path = self._job_path(slug)
        if not path.exists():
            raise FileNotFoundError(f"Job '{slug}' not found")
        runner = jr.JobRunner(str(self.jobs_root), str(path))
        doc = runner.load()
        info = runner.inspect()
        val_res = jv.bejson_job_validator_validate_file(str(path))
        tasks_out: List[Dict[str, Any]] = []
        for t in jc.bejson_job_core_tasks(doc):
            tid = str(t.get("task_id") or "")
            staged_text = runner.read_staged(tid)
            picked_key, pick_reason = self.pick_profile_for_task(t)
            tasks_out.append({
                "task_id": tid,
                "task_order": t.get("task_order"),
                "task_name": t.get("task_name"),
                "task_description": t.get("task_description"),
                "task_status": t.get("task_status"),
                "task_context": t.get("task_context") or [],
                "audit_enabled": bool(t.get("audit_enabled")),
                "recommended_profile": picked_key,
                "match_reason": pick_reason,
                "staged_path": runner.staged_relative_path(tid) if staged_text is not None else None,
                "staged_preview": (staged_text[:300] + ("…" if len(staged_text) > 300 else "")) if staged_text else None,
            })
        prog = jc.bejson_job_core_progress(doc)
        total_t = int(prog.get("total", len(tasks_out)))
        comp_t = int(prog.get("complete", prog.get("completed", sum(1 for x in tasks_out if str(x.get("task_status") or "").lower() == "complete"))))
        pend_t = max(0, total_t - comp_t)
        return {
            "slug": path.stem,
            "title": doc.get("Job_Name") or info.get("job_name") or path.stem,
            "status": doc.get("Job_Status") or info.get("status") or ("complete" if total_t and pend_t == 0 else "active"),
            "total_tasks": total_t,
            "completed_tasks": comp_t,
            "pending_tasks": pend_t,
            "next_task": info.get("next_task"),
            "valid": bool(val_res.valid if hasattr(val_res, "valid") else val_res[0]),
            "tasks": tasks_out,
        }

    # ── Single Coordinator Step (Run-Mode Guard + Ledger + JobRunner) ───────

    def _load_profile_dict(self, profile_key: str) -> Dict[str, Any]:
        safe_key = _validate_profile_key(profile_key)
        profiles_root = self.profiles_dir.resolve()
        candidate = (profiles_root / f"{safe_key}.105.bejson").resolve()
        if not candidate.is_relative_to(profiles_root):
            raise ValueError(f"Profile path escapes profiles directory: {profile_key!r}")
        if not candidate.exists():
            nested = next(
                (p.resolve() for p in sorted(profiles_root.rglob(f"{safe_key}.105.bejson")) if p.is_file()),
                None,
            )
            if nested is not None and nested.is_relative_to(profiles_root):
                candidate = nested
        if not candidate.exists():
            fallback = (profiles_root / "default.105.bejson").resolve()
            if not fallback.exists():
                nested_def = next(
                    (p.resolve() for p in sorted(profiles_root.rglob("default.105.bejson")) if p.is_file()),
                    None,
                )
                if nested_def is not None and nested_def.is_relative_to(profiles_root):
                    fallback = nested_def
            candidate = fallback
        if candidate.exists() and candidate.is_relative_to(profiles_root):
            doc = ai_profiles_load(candidate)
            return ai_profiles_row(doc)
        return {"Name": safe_key, "System_Instruction": f"You are {safe_key}."}

    def step_job(
        self,
        slug: str,
        *,
        routing_mode: str = "auto-ledger",
        pinned_profile: Optional[str] = None,
        gate_profile: str = "standard",
        min_words: int = 1,
        executor_override: Optional[jr.Executor] = None,
    ) -> Dict[str, Any]:
        if not self._step_lock.acquire(blocking=False):
            return {
                "ok": False,
                "outcome": "STEP_IN_PROGRESS",
                "error": "Another job step is already in progress.",
                "job_complete": False,
            }
        try:
            return self._step_job_locked(
                slug,
                routing_mode=routing_mode,
                pinned_profile=pinned_profile,
                gate_profile=gate_profile,
                min_words=min_words,
                executor_override=executor_override,
            )
        finally:
            self._step_lock.release()

    def _step_job_locked(
        self,
        slug: str,
        *,
        routing_mode: str = "auto-ledger",
        pinned_profile: Optional[str] = None,
        gate_profile: str = "standard",
        min_words: int = 1,
        executor_override: Optional[jr.Executor] = None,
    ) -> Dict[str, Any]:
        # 1. Native run-mode guard check
        mode, reason = self.get_run_mode()
        if mode != "RUN":
            return {
                "ok": False,
                "outcome": f"MODE_{mode}",
                "run_mode": mode,
                "error": f"Blocked by job run mode ({mode}): {reason}",
                "job_complete": False,
            }

        path = self._job_path(slug)
        if not path.exists():
            raise FileNotFoundError(f"Job '{slug}' not found")

        pre_runner = jr.JobRunner(str(self.jobs_root), str(path))
        doc = pre_runner.load()
        next_task = jc.bejson_job_core_next_task(doc)
        if next_task is None:
            return {
                "ok": True,
                "outcome": "ALREADY_COMPLETE",
                "job_slug": path.stem,
                "job_complete": True,
                "summary": f"Job '{path.stem}' already completed.",
            }

        profile_key, pick_reason = self.pick_profile_for_task(
            next_task,
            routing_mode=routing_mode,
            pinned_profile=pinned_profile,
        )
        session_id = f"job:{path.stem}:{profile_key}"

        if executor_override is not None:
            executor = executor_override
        elif self.ai_executor_factory is not None:
            profile_dict = self._load_profile_dict(profile_key)
            executor = self.ai_executor_factory(profile_key, profile_dict, session_id)
        else:
            def _fallback_executor(pkg: Dict[str, Any]) -> str:
                t = pkg.get("task") or {}
                return (
                    f"Completed task '{t.get('task_name')}' using profile '{profile_key}' "
                    f"({pick_reason}) on isolated session '{session_id}'."
                )
            executor = _fallback_executor

        gate = jr.GateConfig(profile=gate_profile, min_words=max(1, int(min_words)))
        runner = jr.JobRunner(str(self.jobs_root), str(path), executor=executor, gate=gate)
        t0 = time.monotonic()
        step_res = runner.step()
        duration_ms = int((time.monotonic() - t0) * 1000)

        if step_res is None:
            return {
                "ok": True,
                "outcome": "ALREADY_COMPLETE",
                "job_slug": path.stem,
                "job_complete": True,
                "summary": f"Job '{path.stem}' has no pending tasks.",
            }

        return {
            "ok": True,
            "outcome": "OK" if step_res.passed else "GATE_FAILED",
            "job_slug": path.stem,
            "profile_key": profile_key,
            "match_reason": pick_reason,
            "session_id": session_id,
            "duration_ms": duration_ms,
            **step_res.as_dict(),
        }

    # ── Background JobConductor Loop Until Goal Met ──────────────────────────

    def conductor_status(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._auto_state)

    def start_conductor(
        self,
        slug: str,
        *,
        interval_sec: float = 10.0,
        max_ticks: int = 10,
        routing_mode: str = "auto-ledger",
        pinned_profile: Optional[str] = None,
        gate_profile: str = "standard",
        min_words: int = 1,
        executor_override: Optional[jr.Executor] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            if self._auto_thread and self._auto_thread.is_alive():
                raise RuntimeError(f"JobConductor is already running for job '{self._auto_state.get('job_slug')}'")
            path = self._job_path(slug)
            if not path.exists():
                raise FileNotFoundError(f"Job '{slug}' not found")

            self._stop_event.clear()
            self._auto_state.update({
                "running": True,
                "job_slug": path.stem,
                "routing_mode": routing_mode,
                "pinned_profile": pinned_profile,
                "gate_profile": gate_profile,
                "interval_sec": min(MAX_API_INTERVAL_SEC, max(0.05, float(interval_sec))),
                "max_ticks": min(MAX_AUTO_TICKS, max(1, int(max_ticks))),
                "ticks_run": 0,
                "last_outcome": "STARTING",
                "last_profile": None,
                "last_task_id": None,
                "last_message": f"JobConductor started for '{path.stem}'",
                "started_at": _utc_now(),
                "stopped_at": None,
            })

            def _loop() -> None:
                try:
                    while not self._stop_event.is_set():
                        with self._lock:
                            ticks_run = int(self._auto_state["ticks_run"])
                            cap = int(self._auto_state["max_ticks"])
                            delay = float(self._auto_state["interval_sec"])
                        if ticks_run >= cap:
                            with self._lock:
                                self._auto_state["last_outcome"] = "MAX_TICKS_REACHED"
                                self._auto_state["last_message"] = f"Stopped at max_ticks={cap}"
                            break

                        res = self.step_job(
                            path.stem,
                            routing_mode=routing_mode,
                            pinned_profile=pinned_profile,
                            gate_profile=gate_profile,
                            min_words=min_words,
                            executor_override=executor_override,
                        )
                        with self._lock:
                            self._auto_state["ticks_run"] = ticks_run + 1
                            self._auto_state["last_outcome"] = res.get("outcome")
                            self._auto_state["last_profile"] = res.get("profile_key")
                            self._auto_state["last_task_id"] = res.get("task_id")
                            self._auto_state["last_message"] = (
                                res.get("error")
                                or res.get("summary")
                                or f"Task {res.get('task_id')} ({res.get('profile_key')}): {res.get('outcome')}"
                            )

                        if not res.get("ok") or res.get("outcome") == "GATE_FAILED" or res.get("job_complete"):
                            break

                        self._stop_event.wait(delay)
                except Exception as exc:
                    logger.exception("Auto-pulse loop error: %s", exc)
                    with self._lock:
                        self._auto_state["last_outcome"] = "ERROR"
                        self._auto_state["last_message"] = str(exc)
                finally:
                    with self._lock:
                        self._auto_state["running"] = False
                        self._auto_state["stopped_at"] = _utc_now()

            self._auto_thread = threading.Thread(target=_loop, name=f"job-conductor-{path.stem}", daemon=True)
            self._auto_thread.start()
            return dict(self._auto_state)

    def stop_conductor(self) -> Dict[str, Any]:
        self._stop_event.set()
        thread = self._auto_thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        with self._lock:
            self._auto_state["running"] = False
            if not self._auto_state.get("stopped_at"):
                self._auto_state["stopped_at"] = _utc_now()
            if self._auto_state.get("last_outcome") in ("STARTING", "OK"):
                self._auto_state["last_outcome"] = "STOPPED_BY_USER"
            return dict(self._auto_state)
