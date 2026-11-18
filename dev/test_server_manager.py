"""
Regression Test: dev/test_server_manager.py
Verifies Law 13 Termux Chrome browser dispatch and forbids stdlib webbrowser.open().
"""
import sys
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import server_manager


def test_no_stdlib_webbrowser():
    for fname in ("run_chat.py", "server_manager.py", "app.py"):
        src = (REPO_ROOT / fname).read_text(encoding="utf-8")
        assert "import webbrowser" not in src, f"{fname} must not use stdlib webbrowser"
        assert "webbrowser.open" not in src, f"{fname} must not call webbrowser.open()"
    print("✓ Confirmed zero stdlib webbrowser usage in launchers")


def test_termux_chrome_dispatch_order():
    url = "http://localhost:5050"
    with patch("server_manager.is_termux_environment", return_value=True), \
         patch("server_manager.shutil.which", side_effect=lambda name: f"/data/data/com.termux/files/usr/bin/{name}"):
        cmds = server_manager.build_browser_commands(url)
        assert len(cmds) >= 2
        assert cmds[0][1:6] == [
            "start",
            "-n",
            "com.android.chrome/com.google.android.apps.chrome.Main",
            "-d",
            url,
        ], f"Expected Chrome am start first, got {cmds[0]}"
        assert cmds[1][0].endswith("termux-open-url") and cmds[1][1] == url
    print("✓ Termux Chrome am start + termux-open-url fallback order verified")


def test_loopback_only_default_host():
    for fname in ("config/config.json", "app.py", "run_chat.py", "server_manager.py"):
        src = (REPO_ROOT / fname).read_text(encoding="utf-8")
        assert "0.0.0.0" not in src, f"{fname} must NEVER default to 0.0.0.0 (use 127.0.0.1)"
        assert "127.0.0.1" in src, f"{fname} must bind to 127.0.0.1"
    print("✓ Confirmed strict 127.0.0.1 loopback binding across config, app, and launchers")


if __name__ == "__main__":
    test_no_stdlib_webbrowser()
    test_termux_chrome_dispatch_order()
    test_loopback_only_default_host()
    print("\nAll server_manager regression tests passed!")
