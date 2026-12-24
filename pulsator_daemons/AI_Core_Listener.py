"""
AI_Core_Listener.py — Promotes incoming ai_core SignalDispatch items into TaskQueue rows.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

from pulsator_bootstrap import (
    DEFAULT_BUS_PATH,
    DEFAULT_KILLSWITCH_PATH,
    configure_logging,
    init_pulsator_store,
)

LOGGER = configure_logging("AI_Core_Listener")


def poll_once(bus, ks) -> int:
    mode, reason = ks.check("ai_core")
    if mode != "RUN":
        LOGGER.info("Listener paused/halted (%s): %s", mode, reason)
        return 0
    promoted = 0
    for sig in bus.list_signals(target_channel_key="ai_core", status="PENDING", limit=25):
        if sig.get("signal_type") in {"PROMPT_TASK", "CHAT_SIGNAL"}:
            bus.enqueue_task(
                {"action": "ai_prompt", "payload": sig.get("payload") or {}},
                channel_key="ai_core",
                signal_uuid=sig["record_uuid"],
                priority=3,
            )
            bus.mark_signal_status(sig["record_uuid"], "DELIVERED")
            promoted += 1
    return promoted


def main() -> int:
    parser = argparse.ArgumentParser(description="Pulsator 105SF AI_Core Signal Listener")
    parser.add_argument("--bus", type=Path, default=DEFAULT_BUS_PATH)
    parser.add_argument("--killswitch", type=Path, default=DEFAULT_KILLSWITCH_PATH)
    parser.add_argument("--interval", type=int, default=5)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    bus, ks = init_pulsator_store(args.bus, args.killswitch)
    if args.once:
        count = poll_once(bus, ks)
        LOGGER.info("Promoted %d signal(s) to ai_core TaskQueue", count)
        return 0
    while True:
        poll_once(bus, ks)
        time.sleep(max(1, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
