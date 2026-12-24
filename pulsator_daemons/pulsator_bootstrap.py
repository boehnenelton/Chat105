"""
Chat105 Pulsator Daemons Bootstrap — resolves Chat105/lib and Chat105/data/pulsator automatically.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

DAEMONS_DIR = Path(__file__).resolve().parent
CHAT105_ROOT = DAEMONS_DIR.parent
LIB_DIR = CHAT105_ROOT / "lib"
DATA_DIR = CHAT105_ROOT / "data" / "pulsator"
DEFAULT_BUS_PATH = DATA_DIR / "pulsator_bus.105sf.bejson"
DEFAULT_KILLSWITCH_PATH = DATA_DIR / "pulsator_killswitch.105a.bejson"


def wire_lib_paths() -> Path:
    for fam in ("Core", "Pulsator", "AI_Core", "AI_Extensions"):
        fam_dir = LIB_DIR / fam
        if fam_dir.is_dir() and str(fam_dir) not in sys.path:
            sys.path.insert(0, str(fam_dir))
    return LIB_DIR


def init_pulsator_store(
    bus_path: Path = DEFAULT_BUS_PATH,
    killswitch_path: Path = DEFAULT_KILLSWITCH_PATH,
):
    wire_lib_paths()
    from lib_bejson_Pulsator_core import KillswitchGuard, PulsatorBus

    bus = PulsatorBus(bus_path)
    ks = KillswitchGuard(killswitch_path)
    bus.ensure_initialized()
    ks.ensure_initialized(default_mode="RUN", updated_by="chat105_pulsator_bootstrap")

    bus.register_channel("chat105", "chat", interval_sec=10, status="ACTIVE")
    bus.register_channel("ai_core", "ai", interval_sec=15, status="IDLE")
    bus.register_channel("automation", "automation", interval_sec=15, status="IDLE")
    return bus, ks


def configure_logging(name: str) -> logging.Logger:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    return logging.getLogger(name)
