#!/usr/bin/env python3
"""
Script:          run_chat.py
Project:         TestChat105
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
import webbrowser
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
        "-H", "--host", type=str, default="0.0.0.0", help="Host interface (default: 0.0.0.0)"
    )
    parser.add_argument(
        "--open", action="store_true", help="Automatically open browser tab"
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    # Set environment variables for app.py
    os.environ["PORT"] = str(args.port)
    os.environ["HOST"] = str(args.host)

    from app import app, get_all_profiles

    profiles = get_all_profiles()

    print(DIVIDER_49)
    print("      BEJSON 105 PROFILE CHAT RUNTIME")
    print("      Integrity Era · Profile 2.0 Engine")
    print(DIVIDER_49)
    print(f" Host: {args.host}")
    print(f" Port: {args.port}")
    print(f" Profiles Loaded: {len(profiles)}")
    for p in profiles:
        print(f"  · {p['avatar']} {p['name']} ({p['job']})")
    print(f" Local URL: http://localhost:{args.port}")
    print(DIVIDER_49)

    if args.open:
        try:
            webbrowser.open(f"http://localhost:{args.port}")
        except Exception:
            pass

    app.run(host=args.host, port=args.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
