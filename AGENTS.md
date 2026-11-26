# AGENTS.md — Chat105

**Name:** AGENTS.md (Chat105)
**Description:** Project-scoped invariants for the BEJSON 105 Profile Chat client.
**Version:** 1.1.0
**Date Created:** 2026-11-18
**Author:** Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
**License:** PolyForm-Noncommercial-1.0.0

---
 





---
## 1. Termux Flask Launch & Browser Dispatch Invariant (Law 13)
- **NEVER use Python stdlib `webbrowser.open()`** in any launcher or server script (`run_chat.py`, `server_manager.py`, `app.py`). On Android Termux, `webbrowsec²fr.open()` fails silently and does not open Chrome.
- **ALWAYS launch Chrome via `server_manager.dispatch_browser(url)`**:
  1. Copy the local URL to clipboard via .`termux-clipboard-set`.
  2. Dispatch Google Chrome via Android Activity Manager:
     `am start -n com.android.chrome/com.google.android.apps.chrome.Main -d <URL>`
  3. Fall back to `termux-open-url <URL>` (Termux) or `xdg-open <URL>` (desktop).
- **Managed Background Lifecycle:** Use `server_manager.py` (`start` / `stop` / `restart` / `status` / `tui`) to track `.server.pid` and `server.log`.
- **Loopback-Only Binding (`127.0.0.1` Mandate):** **NEVER** bind or default Flask (`app.py`, `run_chat.py`, `server_manager.py`, `config/config.json`) to `0.0.0.0`. Local unauthenticated AI chat servers hold live API keys and MUST bind strictly to `127.0.0.1` so they are never exposed on public Wi-Fi.

## 2. Profile & AI_Core Pipeline Invariant
- Profiles MUST remain valid BEJSON 105 `AI_Profile_v2` documents under `profiles/*.105.bejson`, read/written via `lib_bejson_AI_Core_profiles.py`.
- Profile behavior MUST act through `AIDispatcher` Tier 2 gates (`ProfileModularPreParser.parse_pre` and `ProfileModularRenderer.render`).
