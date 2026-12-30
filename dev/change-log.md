## 2026-12-28 - v2.3.12 (PKG144)
- Refactored `Tooling System & Library Gates` (`#toolingConfigCard`) into a 3-column row-labeled grid with crisp horizontal row breaks and subtle `#DE2626` row labels (`Core & Dispatch`, `Loop & Logging`, `Sandbox & Context`, `Injection & Canvas`), eliminating 1-character vertical text wrapping on mobile.
- Moved the Context Allotment Viewer (`Per-Allotment Bubble Console`) into a full-screen X-to-close overlay (`#allotmentViewerOverlay`) with Escape-key support, a compact launcher bar in History, and direct overlay opening from both History and Chat `Inspect` buttons.
- Darkened primary black typography (heavier `Lora` / `JetBrains Mono` weights, `-webkit-font-smoothing: auto`, removed `.pulse-table th` 0.7 opacity) and applied subtle small `#DE2626` red labeling across tooling rows, telemetry sections, form labels, and table headers.

# Chat105 Change Log

## 2026-12-27 - v2.3.11 (PKG143)
- **Fix (app.py):** `_make_job_ai_executor` referenced undefined `pre_parser`, so every Job AI step raised `NameError`; now uses `profile_pre_parser` (shared-parser telemetry/bubble save/restore works).
- **Fix (app.py):** `/api/chat/logs` error path called undefined `sanitize_error_text`; now uses `_safe_error` (redacted JSON 500 instead of an unhandled exception).
- **Fix (app.py, server_manager.py):** direct `python app.py` launch now dispatches via `server_manager.dispatch_browser` (clipboard + Chrome `am start`, AGENTS.md Law 13) instead of raw `termux-open`; `server_manager.start_server` sets `CHAT105_NO_BROWSER=1` so the browser no longer opens twice. `raise ... from exc` in `require_loopback_host`.
- **Fix (templates/index.html):** mobile Profiles list overflowed its container (Edit/Delete clipped off-screen): grid track `minmax(0,1fr)`, `min-width:0` on cards, name row wraps badges below the name, temperature badge no longer wraps.
- **Tests:** added `dev/test_audit_regressions.py` (4 tests, all fail on the previous code) and `dev/conftest.py` (pytest restores `data/`, `history/`, `debug.txt`, `lib/AI_Core/config` after a session; the suite previously left fake sessions/snapshots in live data).
- Not changed (by instruction/scope): `lib/Core`, `lib/AI_Core`.

## 2026-12-24 - v2.3.10 (PKG142)
- Moved `canvas_preview_enabled=true` into `Chat105/config/config.json` and defaulted `request_payload["canvas_preview_enabled"]` from `app_config` in `POST /api/chat` (`app.py`).
- Synced `lib/AI_Core/config/ai_global_config.105a.bejson` from `libraries_105` (`canvas_preview_enabled=false`) so `lib/AI_Core/tests/test_ai_gateway_prototypes.py` passes **24/24** alongside `dev/test_app_endpoints.py`.
- Refreshed 11 SHA-256 and byte-size pins in `ai_core_freeze_manifest.105a.bejson` in both `libraries_105/Lib_PY/AI_Core/config/` and `Chat105/lib/AI_Core/config/` (including `lib_bejson_AI_Core_models.py` v2.3.3) via Core API with pre/post `validate_bejson`.

## 2026-12-24 - v2.3.9 (PKG141)
- Bidirectional `AI_Core` merge and read-only `Core` sync:
  - Synced 6 newer + 25 canonical `RELATIONAL_ID` Core files from `libraries_105/Lib_PY/Core` into `Chat105/lib/Core` without altering `libraries_105/Lib_PY/Core`.
  - Pulled 5 new + 43 updated `AI_Core` files from `libraries_105/Lib_PY/AI_Core` into `Chat105/lib/AI_Core`.
  - Merged `lib_bejson_AI_Core_models.py` (`v2.3.3`) into both `libraries_105` and `Chat105` (preserving `Query_Live_Gemini_Models` 3-attempt retry loop and syncing docstring `Version`/`Date` + `Domains` header).
  - Verified `0` `AI_Core` validator violations in both `libraries_105` and `Chat105`.

## 2026-12-24 - v2.3.8 (PKG140)
- Added per-model configurable `thinking_level` selection:
  - Added `MODEL_THINKING_LEVELS_REGISTRY` and `Get_Model_Thinking_Levels()` in `lib/AI_Core/lib_bejson_AI_Core_models.py` (`v2.3.3`).
  - Exposed `thinking_levels` capability map in `GET /api/models` and validated/forwarded optional `thinking_level` in `POST /api/chat` (`app.py`, HTTP `400` on unsupported model/level).
  - Added conditional `#thinkingLevelGroup` / `#thinkingLevelSelect` inside `#modelConfigCard` (`templates/index.html`) with `localStorage` persistence (`active_thinking_level`) and `sendMessage()` payload forwarding.

## 2026-12-24 - v2.3.7 (PKG139)
- Live Google API research verified Gemini element model IDs (`gemini-helium`, `gemini-4-hydrogen`, `gemini-4-neon`, `gemini-4-carbon`).
- Added `Gemini_Helium`, `Gemini_4_Carbon`, and `Gemini_4_Neon` to `lib/AI_Core/lib_bejson_AI_Core_models.py` (`v2.3.2`).
- Exposed `gemini-helium` in `app.py` `_EXTRA_ACTIVE_MODEL_IDS` and added `gemini-helium` to the direct `geminirest` routing tuple when tools/interactions are inactive.

## 2026-12-18 - v2.3.6 (PKG138)
- Enabled `gemini-4-hydrogen` and updated active model catalog:
  - Updated `api_models()` in `app.py` to expose 14 active models (`gemini-4-hydrogen`, `gemini-4-neon`, `gemini-4-carbon`, `gemini-3.5-flash-lite`, `gemini-3.5-flash`, `gemini-3.1-flash-lite`, `gemini-3.6-flash`, `gemini-3.7-flash`, `gemini-3.8-flash`, `gemini-flash-latest`, `gemini-flash-lite-latest`, `gemini-pro-latest`, `gemma-4-31b-it`, `antigravity-preview-latest`) while excluding deprecated HTTP 404 IDs (`gemini-4-argon`, `gemini-2.5-flash`, `gemini-2.5-flash-lite`).
  - Set `default_model` to `gemini-4-hydrogen` in `config/config.json`.
  - Routed `gemini-4-*` and `gemma-*` models directly to `geminirest` when tools/interactions are not explicitly requested, avoiding `/v1beta/interactions` timeouts.
  - Verified live `POST /api/chat` on `gemini-4-hydrogen` (`HTTP 200`, `provider=geminirest`), plus `dev/test_app_endpoints.py` and `dev/test_hardening.py`.

## 2026-12-18 - v2.3.5 (PKG137)
- Verified all 5 themes (`default`, `high-contrast-black`, `high-contrast-noir`, `tricolor-dark-hc`, `dark`) pass 360px Playwright `#sendBtn` hit-testing and click dispatch with 0 errors.
- Enabled `app.config["TEMPLATES_AUTO_RELOAD"] = True` and added `Cache-Control: no-store, no-cache, must-revalidate, max-age=0` on `GET /` in `app.py` so Android Chrome never serves a stale cached `index.html`.

## 2026-12-18 - v2.3.4 (PKG136)
- Fixed broken Send button (`ReferenceError: data is not defined` inside `appendUserMessage`):
  - Moved the misplaced `canvasCardHtml` / `data.canvas_preview` block from `appendUserMessage(text)` into `replaceAssistantMessage(msgId, data)` in `templates/index.html`.
  - Stopped stale manual `python app.py` process holding port `5050` and restarted managed server via `server_manager.py`.
  - Verified Send button end-to-end with 0 console/page errors via Termux Playwright across desktop (`1280x800`) and mobile (`360x800`).

## 2026-12-18 - v2.3.3 (PKG135)
- Set default `Max_Response_Tokens` to `48000`:
  - Added `"default_max_response_tokens": 48000` in `config/config.json`.
  - Added `DEFAULT_MAX_RESPONSE_TOKENS = 48000` and `get_default_max_response_tokens()` in `app.py` for `api_save_profile` and `api_chat` fallback.
  - Updated `profiles/default.105.bejson` `Max_Response_Tokens` to `48000` via `AI_Core`.
  - Added `Max Response Tokens` (`#profMaxResponseTokens`, default `48000`) input in the Profile Editor modal (`templates/index.html`).

## 2026-12-18 - v2.3.2 (PKG134)
- Added UI and API profile deletion:
  - Added `DELETE /api/profile/<filename>` and `POST /api/profile/delete` in `app.py` with `validate_simple_filename`, `safe_child_path` containment, and last-profile protection.
  - Added `Delete` buttons on profile cards (`renderProfileCards()` using `jsArg(...)`) and a `Delete Profile` button inside the Profile Editor modal footer in `templates/index.html`.
- Added global prefixed system instructions independent of profiles:
  - Added BEJSON 105a store `config/global_system_instruction.105a.bejson` and `GET/POST /api/system_instruction/global` endpoints in `app.py`.
  - Updated `ProfileModularPreParser.parse_pre` in `lib/chat_profile_bridge.py` to prepend `global_system_instruction_prefix` ahead of compiled profile/bubble instructions (and even when no profile is supplied).
  - Added collapsible `Global System Instructions` editor card in Settings (`templates/index.html`) with a `Global Prefix` shortcut button in Profiles.
- Verified with `dev/test_profile_delete_and_global_prefix.py`, `dev/test_hardening.py`, `dev/test_app_endpoints.py`, and `dev/test_chat_profile_bridge.py`.

## 2026-12-17 - v2.2.2 (PKG129)
- Drift cleanup & upstream library sync:
  - Synchronized `lib/Core`, `lib/AI_Core`, `lib/AI_Extensions`, `lib/Job`, and `lib/Pulsator` with `libraries_105` (zero hash drift).
  - Updated `README.md`, `AGENTS.md`, and `dev/change-log.md` to match `bejson_project.json` (`v2.2.2`, `PKG 129`).
  - Restored pristine runtime state (`debug.txt`, `history/`, `ai_global_config.105a.bejson`) post-test so no test artifacts ship in releases.

## 2026-12-16 - v2.2.1 (PKG128)
- Red-team hardening across Pulsator and Job Coordinator endpoints:
  - Added strict `profile_key` regex validation and path containment inside `profiles/` in `PulsatorJobCoordinator._load_profile_dict()`.
  - Added non-blocking `_step_lock` returning `409 STEP_IN_PROGRESS` on concurrent job steps.
  - Added API bounds (`interval_sec` 1–3600s, `max_ticks` 1–50, `priority` 1–99, duplicate slug `409`, `400` on invalid numeric inputs) and sanitized `500` error responses.
  - Replaced unhardened inline handler in Pulse tab with `jsArg(t.record_uuid)` and added live polling in the Jobs tab while auto-pulse runs.
  - Isolated `ProfileModularPreParser` telemetry/bubble snapshots around background job dispatches and wired `pulsator_daemons/AI_Core_Pulse.py` to `PulsatorJobCoordinator` for `job_step` tasks.

## 2026-12-16 - v2.2.0 (PKG127)
- Added native **Jobs** tab, vendored `Lib_PY/Job` (`JobRunner` + declarative `GateConfig`), pure BEJSON `105a` Profile Ledger (`data/pulsator/profile_ledger.105a.bejson`), and `lib/pulsator_job_coordinator.py` for multi-step auto-pulsed specialist routing.

## 2026-12-15 - v2.1.0 (PKG126)
- Upgraded `Chat105` to latest pure BEJSON 105 (`Lib_PY/Core` Release 320), added `Lib_PY/Pulsator` (`105SF` bus + `105a` fail-closed killswitch), `pulsator_daemons/`, and native **Pulse** tab UI.

## 2026-12-04 - v2.0.2 (PKG110)
- Locked down all 5 red-team sabotage-audit findings:
  - Eliminated cold-import validation heisenbug by declaring `RECOGNIZED_EXTENSION_FIELD_TYPES` directly in `lib_bejson_AI_Core_profiles.py` (`v3.0.2`) and enforcing numeric bounds on `Top_P` (`0.0..1.0`), `Top_K` (`>= 1`), and `Max_Response_Tokens` (`>= 1`).
  - Added `Safety_Settings` element schema validation (`HARM_CATEGORY_*` / `BLOCK_*`) in `lib_bejson_AI_Core_profile_extensions.py` (`v1.0.2`).
  - Wired `ext_tools` (`Code_Execution_Enabled`, `Function_Declarations`), `ext_safety` (`Safety_Settings`), `ext_interactions` (`Session_Chaining_Enabled`, `Background_Execution`), `Structured_Thoughts_Enabled`, `include_generation_config`, and `ai_profiles_resolve_core` end-to-end across `lib_bejson_AI_Core_translator.py` (`v2.2.2`), `lib_bejson_AI_Core_interactions_session.py` (`v1.1.1`), `app.py`, and `lib/chat_profile_bridge.py`.
  - Updated `templates/index.html` to remove stale `profJob` / `p.job` bindings and expose v3 `Temperature` and `Contextual_Knowledge` inputs.
  - Added regression tests covering Core bounds, `Safety_Settings` schema, end-to-end extension runtime wiring, and `profiles_agents` atomic rollback / partial re-attach; refreshed `ai_core_freeze_manifest.105a.bejson`.

## 2026-12-04 - v2.0.1 (PKG109)
- Remediated all hostile audit findings on the 3-library `AI_Core` profile refactor:
  - Made `ai_profile_ext_attach` and `ai_profile_agents_attach` atomic via deep-copy staging (zero orphaned columns on validation error) and non-clobbering on partial re-attach.
  - Registered extension and subagent validator hooks into `ai_profiles_problems` so `ai_profiles_load`/`ai_profiles_save` catch corrupted extension/agent field types automatically.
  - Enforced Plan §4.1.B empty `ext_persona_depth` omission when `Persona_Depth_Enabled=True` has no populated depth fields.
  - Completed Plan §6 touchpoints: wired `Structured_Thoughts_Enabled` in `AITranslator`, Turn 1 `AI_Profile_v3` compilation in `InteractionsSessionCoordinator`, and `Name_Case` aliases in `AI_Core/__init__.py`.
  - Removed legacy `Creativity` fallback shim and `Job` references from `app.py`, `lib/chat_profile_bridge.py`, `dev/test_app_endpoints.py`, and `generator_tool.py`; upgraded `dev/seed_profiles.py` and the remaining 2 legacy profiles (`bejson_code_writer.bejson`, `semantic_reducer.bejson`) to `AI_Profile_v3`.
  - Regenerated `lib/AI_Core/config/ai_core_freeze_manifest.105a.bejson` and verified freeze integrity.

## 2026-12-04 - v2.0.0 (PKG108)
- Refactored `AI_Core` profile system into the 3-library BEJSON 105 v3 architecture (`lib_bejson_AI_Core_profiles.py`, `lib_bejson_AI_Core_profile_extensions.py`, `lib_bejson_AI_Core_profiles_agents.py`) in `Chat105` testing grounds.

## v2.3.0 (PKG 130) — 2026-12-17
- Added `lib_bejson_AI_Core_canvas_preview.py` to `Lib_PY/AI_Core` (`Release_Version: 320`, 0 validator violations, freeze manifest re-pinned).
- Added `canvas_preview_enabled` boolean gate to `ai_global_config.105a.bejson` and `AIGlobalConfigManager` (`is_canvas_preview_enabled` / `set_canvas_preview_enabled`).
- Wired `AIDispatcher.dispatch()` to automatically inject Web Preview Canvas instructions (`:::tool:render_canvas` / `:::tool:clear_canvas`) into AI system context when enabled, and extract structured `canvas_preview` payloads on outbound responses.
- Added native **Canvas** tab (`#viewCanvas`) to `Chat105` with sandboxed `iframe` (`sandbox="allow-scripts"`), toolbar toggle (`Enable AI Canvas Context`), Reload/Clear/Popout/Source drawer, inline chat preview cards, and `/api/canvas/status` + `/api/canvas/config` endpoints.
- Added unit & integration tests (`lib/AI_Core/tests/test_ai_core_canvas_preview.py`, `dev/test_canvas_preview.py`) and synced `Chat105/lib/AI_Core` with `libraries_105/Lib_PY/AI_Core` (0 SHA-256 drift).

## v2.3.1 (PKG 131) — 2026-12-17
- Upgraded `lib_bejson_AI_Core_canvas_preview.py` to v1.1.0 with zero-escaping `<canvas_preview title="...">...</canvas_preview>` HTML file wrapper tags and `<canvas_clear />` (retaining full backward compatibility with `:::tool:render_canvas` and fenced HTML/SVG blocks).
- Updated `ProfileModularRenderer` (`lib/chat_profile_bridge.py`) to strip wrapped canvas HTML payloads from chat bubble prose so the live preview renders cleanly in the **Canvas** tab without cluttering the chat stream.
