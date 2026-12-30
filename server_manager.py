#!/usr/bin/env python3
"""
Script:          server_manager.py
Project:         Chat105
Module Purpose:  Managed Local Server Lifecycle & Termux Chrome Dispatcher (Law 13)
Architecture:    BEJSON 105 Modern AI Runtime
Version:         1.0.0
Date Created:    2026-11-18
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
License:         PolyForm-Noncommercial-1.0.0
"""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent
PID_FILE = REPO_ROOT / ".server.pid"
LOG_FILE = REPO_ROOT / "server.log"
APP_FILE = REPO_ROOT / "app.py"

DIVIDER_49 = "=" * 49
DIVIDER_57 = "=" * 57


def is_termux_environment() -> bool:
    """Return True when running inside Android Termux."""
    return bool(
        os.environ.get("TERMUX_VERSION")
        or os.environ.get("PREFIX", "").startswith("/data/data/com.termux")
        or Path("/data/data/com.termux").exists()
    )


def copy_url_to_clipboard(url: str) -> bool:
    """Copy URL to Termux clipboard if termux-clipboard-set is available."""
    cmd = shutil.which("termux-clipboard-set")
    if not cmd:
        return False
    try:
        proc = subprocess.run(
            [cmd],
            input=url.encode("utf-8"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
        return proc.returncode == 0
    except Exception:
        return False


def build_browser_commands(url: str) -> List[List[str]]:
    """
    Build ordered browser launch commands per web-framework-architect Law 13:
    1. Android Activity Manager targeting Google Chrome (`am start`)
    2. Termux URL opener (`termux-open-url`)
    3. Desktop fallback (`xdg-open`)
    """
    commands: List[List[str]] = []
    am_bin = shutil.which("am") or ("/system/bin/am" if Path("/system/bin/am").exists() else None)
    if am_bin or is_termux_environment():
        commands.append([
            am_bin or "am",
            "start",
            "-n",
            "com.android.chrome/com.google.android.apps.chrome.Main",
            "-d",
            url,
        ])
    termux_open = shutil.which("termux-open-url")
    if termux_open:
        commands.append([termux_open, url])
    xdg_open = shutil.which("xdg-open")
    if xdg_open:
        commands.append([xdg_open, url])
    return commands


def dispatch_browser(url: str) -> Tuple[bool, str]:
    """
    Copy URL to Termux clipboard and launch Chrome via Android Activity Manager
    with termux-open-url / xdg-open fallback.
    """
    copy_url_to_clipboard(url)
    for cmd in build_browser_commands(url):
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=8,
                check=False,
            )
            if proc.returncode == 0:
                return True, " ".join(cmd)
        except Exception:
            continue
    return False, "No working browser dispatcher found"


def read_pid() -> Optional[int]:
    """Read tracked server PID from .server.pid if alive."""
    if not PID_FILE.exists():
        return None
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
        os.kill(pid, 0)
        return pid
    except Exception:
        PID_FILE.unlink(missing_ok=True)
        return None


def require_loopback_host(host: str) -> None:
    """Refuse non-loopback binds: this server holds live API keys and has no authentication."""
    lib_dir = str(REPO_ROOT / "lib" / "AI_Core")
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    from lib_bejson_AI_Core_local_guard import LocalGuardError, enforce_loopback_bind

    try:
        enforce_loopback_bind(host)
    except LocalGuardError as exc:
        raise SystemExit(f"ERROR: {exc}") from exc


def start_server(host: str = "127.0.0.1", port: int = 5050, open_browser: bool = True) -> int:
    """Spawn app.py asynchronously, persist .server.pid, and dispatch Chrome."""
    require_loopback_host(host)
    existing = read_pid()
    local_url = f"http://localhost:{port}"
    if existing is not None:
        print(f"Server already running (PID {existing}) at {local_url}")
        if open_browser:
            ok, detail = dispatch_browser(local_url)
            print(f"Browser dispatch: {'OK' if ok else 'FAILED'} ({detail})")
        return existing

    env = os.environ.copy()
    env["HOST"] = host
    env["PORT"] = str(port)
    env["CHAT105_NO_BROWSER"] = "1"  # this manager dispatches the browser itself; avoid a second launch from app.py

    log_handle = open(LOG_FILE, "a", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, str(APP_FILE)],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    PID_FILE.write_text(str(proc.pid), encoding="utf-8")
    time.sleep(0.8)

    print(DIVIDER_49)
    print(" Chat105 Background Server Started")
    print(f" PID: {proc.pid} | URL: {local_url}")
    print(f" Log: {LOG_FILE}")
    if open_browser:
        ok, detail = dispatch_browser(local_url)
        print(f" Chrome Dispatch: {'OK' if ok else 'WARN'} ({detail})")
    print(DIVIDER_49)
    return proc.pid


def stop_server() -> bool:
    """Stop tracked server gracefully with SIGTERM, falling back to SIGKILL."""
    pid = read_pid()
    if pid is None:
        print("Server is not running.")
        return False
    try:
        os.kill(pid, signal.SIGTERM)
        for _ in range(20):
            time.sleep(0.15)
            try:
                os.kill(pid, 0)
            except OSError:
                PID_FILE.unlink(missing_ok=True)
                print(f"Stopped server (PID {pid}).")
                return True
        os.kill(pid, signal.SIGKILL)
        PID_FILE.unlink(missing_ok=True)
        print(f"Force-killed server (PID {pid}).")
        return True
    except Exception as exc:
        print(f"Failed to stop server PID {pid}: {exc}")
        return False


def show_status(port: int = 5050) -> None:
    pid = read_pid()
    print(DIVIDER_49)
    if pid is not None:
        print(f" Status : RUNNING (PID {pid})")
        print(f" URL    : http://localhost:{port}")
    else:
        print(" Status : STOPPED")
    print(f" Log    : {LOG_FILE}")
    print(DIVIDER_49)


def run_tui(host: str = "127.0.0.1", port: int = 5050) -> None:
    """57-column interactive portrait TUI menu per design-terminal-menu."""
    while True:
        pid = read_pid()
        state = f"RUNNING (PID {pid})" if pid else "STOPPED"
        print("\n" + DIVIDER_57)
        print(" Chat105 Server Manager (BEJSON 105)")
        print(f" State: {state} | Port: {port}")
        print(DIVIDER_57)
        print(" [1] Start Server & Open Chrome")
        print(" [2] Stop Server")
        print(" [3] Restart Server & Open Chrome")
        print(" [4] Open Chrome / Copy URL")
        print(" [5] Tail Server Log (last 20 lines)")
        print(" [0] Exit")
        print(DIVIDER_57)
        choice = input(" Select option: ").strip()
        if choice == "1":
            start_server(host=host, port=port, open_browser=True)
        elif choice == "2":
            stop_server()
        elif choice == "3":
            stop_server()
            start_server(host=host, port=port, open_browser=True)
        elif choice == "4":
            ok, detail = dispatch_browser(f"http://localhost:{port}")
            print(f" Dispatch: {'OK' if ok else 'FAILED'} ({detail})")
        elif choice == "5":
            if LOG_FILE.exists():
                lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-20:]
                print("\n".join(lines))
            else:
                print("No server.log yet.")
        elif choice == "0":
            break


def main() -> None:
    parser = argparse.ArgumentParser(description="Chat105 Managed Server Lifecycle")
    parser.add_argument("action", nargs="?", choices=["start", "stop", "restart", "status", "open", "tui"], default="tui")
    parser.add_argument("-p", "--port", type=int, default=5050)
    parser.add_argument("-H", "--host", type=str, default="127.0.0.1")
    args = parser.parse_args()

    if args.action == "start":
        start_server(host=args.host, port=args.port, open_browser=True)
    elif args.action == "stop":
        stop_server()
    elif args.action == "restart":
        stop_server()
        start_server(host=args.host, port=args.port, open_browser=True)
    elif args.action == "status":
        show_status(port=args.port)
    elif args.action == "open":
        ok, detail = dispatch_browser(f"http://localhost:{args.port}")
        print(f"Browser dispatch: {'OK' if ok else 'FAILED'} ({detail})")
    else:
        run_tui(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
