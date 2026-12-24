"""
Library:         context_bubble_viewer.py
Family:          Chat105
Module Purpose:  Non-destructive Context Bubble simulator & raw output inspector.
                 Constructs a mock outgoing prompt bubble against an isolated snapshot
                 of context/config state and delivers the exact raw assembled output
                 without calling any AI provider or mutating live state.
Version:         1.0.0
Release_Version: 320
Date:            2026-12-24
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
License:         PolyForm-Noncommercial-1.0.0
"""
from __future__ import annotations

import logging
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

_CURRENT_DIR = Path(__file__).resolve().parent
_CORE_DIR = _CURRENT_DIR / "Core"
_AI_CORE_DIR = _CURRENT_DIR / "AI_Core"
_AI_EXT_DIR = _CURRENT_DIR / "AI_Extensions"

for _p in (_CURRENT_DIR, _CORE_DIR, _AI_CORE_DIR, _AI_EXT_DIR):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from chat_profile_bridge import ProfileModularPreParser  # noqa: E402
from lib_bejson_AI_Core_canvas_preview import (  # noqa: E402
    CANVAS_CONTEXT_MARKER,
    inject_canvas_preview_context,
)

VERSION = "1.0.0"
_LOGGER = logging.getLogger("context_bubble_viewer")


_BUBBLE_OPEN_TOKEN = "[CONTEXT BUBBLE]"
_BUBBLE_CLOSE_TOKEN = "[END CONTEXT BUBBLE]"
_GLOBAL_PREFIX_MARKER = "=== [GLOBAL SYSTEM INSTRUCTIONS] ==="
_ALLOTMENT_HEADING_RE = re.compile(r"^##\s+([^\n]+)\s*$", re.MULTILINE)


def parse_bubble_sections(
    raw_system_instruction: str,
    bubble_telemetry: Optional[Dict[str, Any]] = None,
    *,
    skipped_allotments: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Parse an assembled Context Bubble system instruction into ordered per-allotment
    sections enriched with Context Bubble telemetry (rank, budget, used tokens, status).
    """
    raw = str(raw_system_instruction or "")
    b = bubble_telemetry if isinstance(bubble_telemetry, dict) else {}
    allot_rows = b.get("allotments") if isinstance(b.get("allotments"), list) else []
    by_label: Dict[str, Dict[str, Any]] = {}
    for row in allot_rows:
        if isinstance(row, dict):
            lbl = str(row.get("label") or row.get("name") or "").strip().lower()
            if lbl:
                by_label[lbl] = row

    sections: List[Dict[str, Any]] = []

    open_idx = raw.find(_BUBBLE_OPEN_TOKEN)
    close_idx = raw.find(_BUBBLE_CLOSE_TOKEN)

    if open_idx != -1:
        prefix_text = raw[:open_idx].strip()
        if prefix_text:
            clean_prefix = prefix_text.replace(_GLOBAL_PREFIX_MARKER, "").strip()
            sections.append({
                "id": "global_prefix",
                "label": "Global Prefix",
                "rank": 0,
                "budget_tokens": None,
                "used_tokens": len(clean_prefix) // 4,
                "chars": len(clean_prefix),
                "truncated": False,
                "status": "ACTIVE",
                "text": clean_prefix,
            })

        body_start = open_idx + len(_BUBBLE_OPEN_TOKEN)
        body_end = close_idx if close_idx != -1 and close_idx > body_start else len(raw)
        bubble_body = raw[body_start:body_end].strip()

        matches = list(_ALLOTMENT_HEADING_RE.finditer(bubble_body))
        for idx, m in enumerate(matches):
            label = m.group(1).strip()
            sec_start = m.end()
            sec_end = matches[idx + 1].start() if (idx + 1) < len(matches) else len(bubble_body)
            sec_text = bubble_body[sec_start:sec_end].strip()
            meta = by_label.get(label.lower(), {})
            sec_id = str(meta.get("name") or re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_") or f"section_{idx}")
            sections.append({
                "id": sec_id,
                "label": label,
                "rank": meta.get("rank", idx + 1),
                "budget_tokens": meta.get("budget_tokens", meta.get("budget")),
                "used_tokens": meta.get("used_tokens", meta.get("tokens", len(sec_text) // 4)),
                "chars": len(sec_text),
                "truncated": bool(meta.get("truncated", False)),
                "status": "TRUNCATED" if meta.get("truncated") else "ACTIVE",
                "text": sec_text,
            })

        if close_idx != -1:
            trailing = raw[close_idx + len(_BUBBLE_CLOSE_TOKEN) :].strip()
            if trailing:
                sections.append({
                    "id": "post_bubble",
                    "label": "Post-Bubble",
                    "rank": 99,
                    "budget_tokens": None,
                    "used_tokens": len(trailing) // 4,
                    "chars": len(trailing),
                    "truncated": False,
                    "status": "ACTIVE",
                    "text": trailing,
                })
    elif raw.strip():
        sections.append({
            "id": "system_instruction",
            "label": "System Instruction",
            "rank": 1,
            "budget_tokens": None,
            "used_tokens": len(raw) // 4,
            "chars": len(raw),
            "truncated": False,
            "status": "ACTIVE",
            "text": raw.strip(),
        })

    present_ids = {s["id"] for s in sections}
    for skipped_name in skipped_allotments or []:
        sname = str(skipped_name or "").strip()
        if sname and sname not in present_ids:
            sections.append({
                "id": sname,
                "label": sname.replace("_", " ").title(),
                "rank": 98,
                "budget_tokens": 0,
                "used_tokens": 0,
                "chars": 0,
                "truncated": False,
                "status": "SKIPPED",
                "text": f"(Allotment '{sname}' was skipped — 0 tokens sent.)",
            })

    return sections


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ignore_lock_files(_directory: str, names: List[str]) -> List[str]:
    return [n for n in names if n.endswith(".lock") or n == "__pycache__"]


def _snapshot_directory(source_dir: Path, destination_dir: Path) -> Path:
    """Copy a live directory into an isolated temporary workspace without lock files."""
    if source_dir.exists() and source_dir.is_dir():
        shutil.copytree(
            source_dir,
            destination_dir,
            ignore=_ignore_lock_files,
            dirs_exist_ok=True,
        )
    else:
        destination_dir.mkdir(parents=True, exist_ok=True)
    return destination_dir


def simulate_outgoing_bubble(
    prompt: str,
    *,
    context_dir: Path | str,
    config_dir: Path | str,
    active_profile: Optional[Dict[str, Any]] = None,
    current_temper: int = 0,
    url_context: Optional[str] = None,
    history: Optional[Sequence[Dict[str, Any]]] = None,
    knowledge_context: Optional[str] = None,
    global_system_instruction_prefix: str = "",
    bubble_interval_override: Optional[int] = None,
    canvas_preview_enabled: bool = False,
    tool_names: Optional[Sequence[str]] = None,
    author_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Simulate an outgoing Chat105 turn in an isolated snapshot and return the raw
    assembled Context Bubble + telemetry without calling any provider or mutating
    live turn counters, attachments, or BEJSON state files.
    """
    simulated_prompt = str(prompt or "").strip() or "(empty simulated prompt)"
    src_context_dir = Path(context_dir)
    src_config_dir = Path(config_dir)

    with tempfile.TemporaryDirectory(prefix="chat105_bubble_sim_") as tmp_root_str:
        tmp_root = Path(tmp_root_str)
        snap_context_dir = _snapshot_directory(src_context_dir, tmp_root / "context")
        snap_config_dir = _snapshot_directory(src_config_dir, tmp_root / "config")

        effective_profile = (
            dict(active_profile)
            if isinstance(active_profile, dict) and active_profile
            else {"Name": "Assistant", "Personality": "Simulated dry-run profile."}
        )
        request_payload: Dict[str, Any] = {
            "prompt": simulated_prompt,
            "active_profile": effective_profile,
            "current_temper": int(current_temper or 0),
            "url_context": url_context or "",
            "history": list(history) if history else [],
            "bubble_context_dir": str(snap_context_dir),
            "bubble_config_dir": str(snap_config_dir),
            "bubble_interval_override": bubble_interval_override,
            "global_system_instruction_prefix": str(global_system_instruction_prefix or ""),
            "canvas_preview_enabled": bool(canvas_preview_enabled),
        }
        if knowledge_context:
            request_payload["knowledge_context"] = str(knowledge_context)
        if author_override:
            request_payload["author_override"] = str(author_override)

        # Use an isolated parser instance so live ProfileModularPreParser state is untouched.
        sim_parser = ProfileModularPreParser()
        assembled_payload = sim_parser.parse_pre(request_payload)
        assembled_payload = inject_canvas_preview_context(
            assembled_payload,
            force=bool(canvas_preview_enabled),
        )

        raw_assembled_bubble = str(assembled_payload.get("system_instruction") or "")
        bubble_telemetry = dict(assembled_payload.get("_context_bubble") or {})
        profile_telemetry = dict(assembled_payload.get("_profile_telemetry") or {})
        skipped_allotments = [] if canvas_preview_enabled else ["canvas_preview"]
        parsed_sections = parse_bubble_sections(
            raw_assembled_bubble,
            bubble_telemetry,
            skipped_allotments=skipped_allotments,
        )
        normalized_tools = [str(t) for t in (tool_names or []) if str(t).strip()]

        _LOGGER.info(
            "Simulated outgoing Context Bubble: chars=%d used_tokens=%s canvas=%s skipped=%s",
            len(raw_assembled_bubble),
            bubble_telemetry.get("used_tokens", 0),
            bool(canvas_preview_enabled),
            skipped_allotments,
        )

        return {
            "ok": True,
            "dry_run": True,
            "version": VERSION,
            "simulated_utc": _utc_now_iso(),
            "simulated_prompt": simulated_prompt,
            "raw_assembled_bubble": raw_assembled_bubble,
            "raw_assembled_chars": len(raw_assembled_bubble),
            "raw_assembled_est_tokens": max(0, len(raw_assembled_bubble) // 4),
            "canvas_preview_enabled": bool(canvas_preview_enabled),
            "canvas_context_injected": CANVAS_CONTEXT_MARKER in raw_assembled_bubble,
            "skipped_allotments": skipped_allotments,
            "parsed_sections": parsed_sections,
            "bubble": bubble_telemetry,
            "profile": {
                "name": str(profile_telemetry.get("name") or (active_profile or {}).get("Name") or "Assistant"),
                "temper": int(profile_telemetry.get("temper", current_temper or 0)),
                "state": str(profile_telemetry.get("state") or ""),
            },
            "tools": {
                "count": len(normalized_tools),
                "names": normalized_tools,
            },
        }
