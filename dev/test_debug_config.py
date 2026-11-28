"""
Test Suite: dev/test_debug_config.py
Validates gated debug logging (/api/debug/config) and the collapsed-by-default settings/tools cards in Chat105.
"""
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "lib"
for p in (REPO_ROOT, LIB_DIR, LIB_DIR / "Core", LIB_DIR / "AI_Core", LIB_DIR / "AI_Extensions"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import app as chat_app


def test_debug_config_toggle_and_gate():
    client = chat_app.app.test_client()
    original_config_text = chat_app.CONFIG_PATH.read_text(encoding="utf-8")
    log_file = chat_app.DEBUG_LOG_FILE
    log_preexisting = log_file.exists()
    try:
        client.post("/api/debug/config", json={"debug_logging": False})
        assert client.get("/api/debug/config").get_json()["debug_logging"] is False

        size_before = log_file.stat().st_size if log_file.exists() else 0
        chat_app.write_debug_log("gate_check_disabled", {"x": 1})
        size_after = log_file.stat().st_size if log_file.exists() else 0
        assert size_after == size_before, "write_debug_log wrote while disabled"

        res = client.post("/api/debug/config", json={"debug_logging": True})
        assert res.status_code == 200 and res.get_json()["debug_logging"] is True
        assert json.loads(chat_app.CONFIG_PATH.read_text(encoding="utf-8"))["debug_logging"] is True
        assert log_file.exists() and "debug_logging_enabled" in log_file.read_text(encoding="utf-8")
        print("✓ /api/debug/config toggles, persists, and gates debug log writes.")
    finally:
        chat_app.CONFIG_PATH.write_text(original_config_text, encoding="utf-8")
        chat_app.app_config["debug_logging"] = json.loads(original_config_text).get("debug_logging", False)
        if not log_preexisting and log_file.exists():
            log_file.unlink()


def test_cards_collapsed_by_default():
    html_text = chat_app.app.test_client().get("/").get_data(as_text=True)
    for card_id in ("toolsCard", "secureEnvCard", "modelConfigCard", "debugConfigCard"):
        assert f'<details class="settings-card" id="{card_id}">' in html_text, f"{card_id} must be collapsed by default"
    print("✓ Tools, Secure Environment, Active Model, and Debug cards render collapsed.")


if __name__ == "__main__":
    test_debug_config_toggle_and_gate()
    test_cards_collapsed_by_default()
    print("All debug config tests passed.")
