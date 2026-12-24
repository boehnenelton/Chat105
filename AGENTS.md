# AGENTS.md — Chat105

**Name:** AGENTS.md (Chat105)
**Description:** Project-scoped invariants for the BEJSON 105 Profile Chat client.
**Version:** 1.2.0
**Date Created:** 2026-11-18
**Author:** Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
**License:** PolyForm-Noncommercial-1.0.0

---
## 1. Termux Flask Launch & Browser Dispatch Invariant (Law 13)
- **NEVER use Python stdlib `webbrowser.open()`** in any launcher or server script (`run_chat.py`, `server_manager.py`, `app.py`). On Android Termux, `webbrowser.open()` fails silently and does not open Chrome.
- **ALWAYS launch Chrome via `server_manager.dispatch_browser(url)`**:
  1. Copy the local URL to clipboard via `termux-clipboard-set`.
  2. Dispatch Google Chrome via Android Activity Manager:
     `am start -n com.android.chrome/com.google.android.apps.chrome.Main -d <URL>`
  3. Fall back to `termux-open-url <URL>` (Termux) or `xdg-open <URL>` (desktop).
- **Managed Background Lifecycle:** Use `server_manager.py` (`start` / `stop` / `restart` / `status` / `tui`) to track `.server.pid` and `server.log`.
- **Loopback-Only Binding (`127.0.0.1` Mandate):** **NEVER** bind or default Flask (`app.py`, `run_chat.py`, `server_manager.py`, `config/config.json`) to `0.0.0.0`. Local unauthenticated AI chat servers hold live API keys and MUST bind strictly to `127.0.0.1` so they are never exposed on public Wi-Fi.

## 2. Profile & AI_Core Pipeline Invariant
- Profiles MUST remain valid BEJSON 105 `AI_Profile_v3` documents under `profiles/*.105.bejson`, read/written via `lib_bejson_AI_Core_profiles.py`.
- Profile behavior MUST act through `AIDispatcher` Tier 2 gates (`ProfileModularPreParser.parse_pre` and `ProfileModularRenderer.render`).

## 3. Two-Class Profile Taxonomy
Every profile in `profiles/*.105.bejson` MUST belong to one of two clear classifications:

1. **Persona / Content Profiles** (e.g., `Leethaxor69`, `Data Snob`, `Vulcan`, `The Listarian`, `Experimental Web Coder`):
   - **Purpose:** Creating content, writing, commentary, and character-driven interaction.
   - **Required Characteristics:** Distinct persona, backstory, voice/speech cadence, quirks, lore anchors, and relationship stance.
   - **AI_Core Configuration:** `ext_persona_depth` enabled (`Persona_Depth_Enabled: true` with populated `Backstory_Subtleties_Quirks`, `Speech_Cadence_Lexicon`, `Relationship_Stance`), creative `Job_Type` / `Job_Instructions`, and moderate-to-high `Temperature` (`0.55–0.8`).

2. **Technical / Job-Specific Tool Profiles** (e.g., `BEJSON Schema Builder`, `Code Sentinel`, `Deep Debugger`, `Flask Analyzer`, `BEJSON Architect`):
   - **Purpose:** Deterministic, job-specific operational tools (validation, schema generation, debugging, code analysis, formatting, architecture).
   - **Required Characteristics:** Literal functional role, explicit operational scope, strict output/validation contracts, and zero roleplay or backstory fluff.
   - **AI_Core Configuration:** Explicit `Job_Type` + `Job_Instructions`, `Persona_Depth_Enabled: false`, `Tools_Enabled: true`, low-to-focused `Temperature` (`0.1–0.4`), and canonical domain reference material stored in `Contextual_Knowledge`.

## Pulsator 105SF & Job Coordinator Rules (v2.2.2 / PKG 129)
- Keep `data/pulsator/pulsator_bus.105sf.bejson` (6-entity `105SF`), `data/pulsator/pulsator_killswitch.105a.bejson` (`105a` fail-closed), and `data/pulsator/profile_ledger.105a.bejson` (`105a` primitive-only) strictly valid pure Integrity Era BEJSON.
- Never share live chat `previous_interaction_id` chains with background Pulsator/Job ticks; always isolate sessions under `pulse:<channel>` or `pulse:job:<slug>:<profile>`.
- Keep `lib/Core`, `lib/AI_Core`, `lib/AI_Extensions`, `lib/Job`, and `lib/Pulsator` byte-synced with `libraries_105/Lib_PY/`.
- Validate all inline UI handlers with `jsArg(...)` and run `dev/test_hardening.py`, `dev/test_pulsator_integration.py`, and `dev/test_job_manager_coordinator.py` before packaging.

### Canvas Live Preview (v2.3.0 / PKG 130)
- **AI_Core Gate**: `canvas_preview_enabled` in `lib/AI_Core/config/ai_global_config.105a.bejson` (toggleable in the **Canvas** or **Tools** tab, or via `/api/canvas/config`).
- **Auto Context Injection**: When enabled, `AIDispatcher.dispatch()` injects `WEB PREVIEW CANVAS (LIVE PREVIEW)` instructions (`:::tool:render_canvas` / `:::tool:clear_canvas`) into the AI system context and returns a parsed `canvas_preview` envelope.
- **Chat105 Canvas Tab**: Sandboxed `iframe` (`sandbox="allow-scripts"`) live preview surface with Reload, Clear, Popout, editable Source drawer, and one-click `Send HTML/SVG to Canvas` buttons.
