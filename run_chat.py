#!/usr/bin/env python3
"""
Script:          run_chat.py
Project:         Chat105
Module Purpose:  CLI Launcher for BEJSON 105 Profile Chat Service
Architecture:    BEJSON 105 Modern AI Runtime
Version:         1.0.0
Date Created:    2026-11-18
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
License:         PolyForm-Noncommercial-1.0.0
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
from pathlib import Path

# Enforce 49-column terminal layout per Policy §3.8
DIVIDER_49 = "=" * 49


def main() -> None:
    parser = argparse.ArgumentParser(
        description="BEJSON 105 Profile Chat Client Launcher"
    )
    parser.add_argument(
        "-p", "--port", type=int, default=5050, help="Port to bind server (default: 5050)"
    )
    parser.add_argument(
        "-H", "--host", type=str, default="127.0.0.1", help="Host interface (default: 127.0.0.1)"
    )
    parser.add_argument(
        "--bg", action="store_true", help="Launch server in background (.server.pid)"
    )
    parser.add_argument(
        "--no-open", action="store_true", help="Do not launch Chrome / copy URL"
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    from server_manager import dispatch_browser, require_loopback_host, start_server

    require_loopback_host(args.host)

    if args.bg:
        start_server(host=args.host, port=args.port, open_browser=not args.no_open)
        return

    # Set environment variables for app.py
    os.environ["PORT"] = str(args.port)
    os.environ["HOST"] = str(args.host)

    from app import app, get_all_profiles

    profiles = get_all_profiles()
    local_url = f"http://localhost:{args.port}"

    print(DIVIDER_49)
    print("      BEJSON 105 PROFILE CHAT RUNTIME")
    print("      Integrity Era · Profile 2.0 Engine")
    print(DIVIDER_49)
    print(f" Host: {args.host}")
    print(f" Port: {args.port}")
    print(f" Profiles Loaded: {len(profiles)}")
    for profile_summary in profiles:
        profile_role_label = (
            profile_summary.get("job")
            or profile_summary.get("archetype")
            or "standard"
        )
        print(
            f"  · {profile_summary.get('avatar', '🤖')} "
            f"{profile_summary.get('name', 'Unnamed')} ({profile_role_label})"
        )
    print(f" Local URL: {local_url}")
    print(DIVIDER_49)

    if not args.no_open:
        threading.Timer(0.8, dispatch_browser, args=(local_url,)).start()

    app.run(host=args.host, port=args.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
