"""
AI_Core_Pulse.py — Pure BEJSON 105SF autonomous pulse worker for the ai_core channel.
Uses dedicated background session IDs (pulse:ai_core:<profile>) so it never races live Chat105 chains.
"""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict

from pulsator_bootstrap import (
    DEFAULT_BUS_PATH,
    DEFAULT_KILLSWITCH_PATH,
    configure_logging,
    init_pulsator_store,
)

LOGGER = configure_logging("AI_Core_Pulse")


def ai_core_tick_handler(context: Dict[str, Any]) -> Dict[str, Any]:
    bus = context["bus"]
    signals = context.get("signals", [])
    task = context.get("task")

    handled = []
    for sig in signals:
        payload = sig.get("payload") or {}
        handled.append(f"{sig.get('signal_key')}:{sig.get('signal_type')}")
        if sig.get("signal_type") == "PING":
            bus.dispatch_signal(
                "ai_core",
                "PONG",
                {"reply_to": sig.get("signal_key"), "origin": "AI_Core_Pulse"},
                target_channel_key="chat105",
            )

    if task:
        spec = task.get("task_spec") or {}
        if spec.get("action") == "job_step" and spec.get("job_slug"):
            from pulsator_bootstrap import CHAT105_ROOT, DATA_DIR
            from pulsator_job_coordinator import PulsatorJobCoordinator
            coord = PulsatorJobCoordinator(
                jobs_root=CHAT105_ROOT / "data" / "jobs",
                profiles_dir=CHAT105_ROOT / "profiles",
                ledger_path=DATA_DIR / "profile_ledger.105a.bejson",
                pulsator_bus=bus,
                pulsator_killswitch=context.get("killswitch") or init_pulsator_store()[1],
            )
            step_res = coord.step_job(
                str(spec["job_slug"]),
                routing_mode=str(spec.get("routing_mode") or "auto-ledger"),
                pinned_profile=spec.get("profile") or None,
                gate_profile=str(spec.get("gate_profile") or "standard"),
            )
            return {"summary": f"job_step({spec['job_slug']}): {step_res.get('outcome')}", "job_step": step_res}
        profile = str(spec.get("profile") or "default")
        isolated_session_id = f"pulse:ai_core:{profile}"
        summary = f"AI_Core_Pulse executed {spec.get('action', 'task')} on isolated session {isolated_session_id}"
        bus.dispatch_signal(
            "ai_core",
            "TASK_RESULT",
            {
                "task_key": task.get("task_key"),
                "session_id": isolated_session_id,
                "summary": summary,
            },
            target_channel_key="chat105",
        )
        return {"summary": summary, "session_id": isolated_session_id}

    return {"summary": f"Handled {len(handled)} signal(s): {', '.join(handled)}"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Pulsator 105SF AI_Core Pulse Daemon")
    parser.add_argument("--bus", type=Path, default=DEFAULT_BUS_PATH)
    parser.add_argument("--killswitch", type=Path, default=DEFAULT_KILLSWITCH_PATH)
    parser.add_argument("--interval", type=int, default=15)
    parser.add_argument("--once", action="store_true", help="Run a single pulse tick and exit")
    args = parser.parse_args()

    bus, ks = init_pulsator_store(args.bus, args.killswitch)
    from lib_bejson_Pulsator_core import PulseRunner

    runner = PulseRunner(bus, ks, "ai_core", ai_core_tick_handler, domain="ai", interval_sec=args.interval)
    if args.once:
        res = runner.run_once()
        LOGGER.info("Tick outcome=%s signals=%d task=%s summary=%s", res.outcome, res.signals_processed, res.task_uuid, res.summary)
        return 0
    runner.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
