"""
Automation_Pulse.py — Pure BEJSON 105SF autonomous pulse worker for the automation channel.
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

LOGGER = configure_logging("Automation_Pulse")


def automation_tick_handler(context: Dict[str, Any]) -> Dict[str, Any]:
    bus = context["bus"]
    signals = context.get("signals", [])
    task = context.get("task")

    if task:
        spec = task.get("task_spec") or {}
        action = str(spec.get("action") or "automation_step")
        summary = f"Automation_Pulse completed {action}"
        bus.dispatch_signal(
            "automation",
            "AUTOMATION_RESULT",
            {"task_key": task.get("task_key"), "action": action, "summary": summary},
            target_channel_key="chat105",
        )
        return {"summary": summary}

    return {"summary": f"Automation_Pulse processed {len(signals)} signal(s)"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Pulsator 105SF Automation Pulse Daemon")
    parser.add_argument("--bus", type=Path, default=DEFAULT_BUS_PATH)
    parser.add_argument("--killswitch", type=Path, default=DEFAULT_KILLSWITCH_PATH)
    parser.add_argument("--interval", type=int, default=15)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    bus, ks = init_pulsator_store(args.bus, args.killswitch)
    from lib_bejson_Pulsator_core import PulseRunner

    runner = PulseRunner(bus, ks, "automation", automation_tick_handler, domain="automation", interval_sec=args.interval)
    if args.once:
        res = runner.run_once()
        LOGGER.info("Tick outcome=%s signals=%d task=%s summary=%s", res.outcome, res.signals_processed, res.task_uuid, res.summary)
        return 0
    runner.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
