"""
Name: conftest.py
Description: pytest session guard. The Chat105 test suite drives the real Flask app, which writes telemetry snapshots,
             chat history, debug.txt and AI_Core config under the live repo. This restores every guarded path to its
             pre-session state at teardown so a test run never leaves fake sessions/snapshots in real data.
             Not active under plain `python -m unittest` (pytest only). Do not run tests while the server is in use:
             edits made to guarded paths during the run are reverted too.
Date Created: 2026-12-27
Author: Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
"""
from __future__ import annotations

import hashlib
import shutil
import tempfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
GUARDED = ("data", "history", "debug.txt", "lib/AI_Core/config")


def _iter_files(rel: str):
    base = REPO_ROOT / rel
    if base.is_file():
        yield base
    elif base.is_dir():
        for p in base.rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts:
                yield p


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# Snapshot at conftest import time: test modules import `app`, whose import-time init already touches guarded paths.
_BACKUP = Path(tempfile.mkdtemp(prefix="chat105_test_guard_"))
_BEFORE: dict[str, str] = {}
for _rel in GUARDED:
    for _f in _iter_files(_rel):
        _key = str(_f.relative_to(REPO_ROOT))
        _BEFORE[_key] = _digest(_f)
        _dest = _BACKUP / _key
        _dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(_f, _dest)


@pytest.fixture(scope="session", autouse=True)
def _restore_live_data_after_session():
    backup, before = _BACKUP, _BEFORE
    try:
        yield
    finally:
        seen = set()
        for rel in GUARDED:
            for f in _iter_files(rel):
                key = str(f.relative_to(REPO_ROOT))
                seen.add(key)
                if key not in before:
                    f.unlink(missing_ok=True)  # created during the test session
                elif _digest(f) != before[key]:
                    shutil.copy2(backup / key, f)  # modified during the test session
        for key in before.keys() - seen:  # deleted during the test session
            target = REPO_ROOT / key
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup / key, target)
        shutil.rmtree(backup, ignore_errors=True)
