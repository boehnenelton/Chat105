# `Lib_PY/Pulsator` — BEJSON 105SF Control Plane & Fail-Closed Killswitch (`v1.0.0`)

Domain-agnostic heartbeat, signal dispatch, task queue, paused-task checkpointing, and fail-closed killswitch library for `libraries_105` (Release 320). Depends **only** on `Lib_PY/Core` (zero third-party dependencies, zero coupling to `AI_Core` or `Automation`).

## Storage Split
- **`pulsator_bus.105sf.bejson`** (`Format_Version: "105SF"`, strict `4 + 2N` keys): `PulseChannel`, `SessionRecord`, `SignalDispatch`, `TaskQueue`, `PausedTask`, `HeartbeatLog` (bounded per-channel ring buffer).
- **`pulsator_killswitch.105a.bejson`** (`Format_Version: "105a"`, primitive-only fields): `KillswitchRule` (`scope`, `armed`, `mode`, `reason`, `updated_utc`, `updated_by`). Kept separate from the bus so an emergency `HALT` never blocks on a busy tick lock. Missing or corrupt files fail closed to `HALT`.

## Error Codes
Claims free range **`670–699`** (`lib_bejson_Pulsator_errors.py`).

## Tests
```bash
python3 -m unittest discover -s Lib_PY/Pulsator/tests -v
```
