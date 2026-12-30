# claudited.md — Chat105 Deep Audit (Claude)

**Name:** claudited.md
**Description:** Findings, fixes, suggestions and ideas from the 2026-12-27 deep inspection of Chat105 v2.3.10 → v2.3.11 (PKG143).
**Date Created:** 2026-12-27
**Scope:** Everything except `lib/Core` (untouched, per instruction). `lib/AI_Core` was read, **not modified**.
**Method:** baseline test run, ruff + bandit static analysis, invariant greps (AGENTS.md), route/security review, JS syntax + inline-handler cross-check, Playwright screenshots/overflow measurement (390px and 1280px) of every view.

---

## 1. Fixed in PKG143

| # | Severity | File | Finding | Fix |
|---|----------|------|---------|-----|
| 1 | **High** | `app.py` `_make_job_ai_executor` | Referenced undefined `pre_parser` (6 places) → every Job AI step raised `NameError`. | Use `profile_pre_parser`; telemetry/bubble save-restore now works. |
| 2 | Medium | `app.py` `api_chat_logs` | Error path called undefined `sanitize_error_text` → handled 500 became an unhandled crash. | Use existing `_safe_error` (secret-redacted JSON 500). |
| 3 | Medium | `app.py` `__main__`, `server_manager.py` | `server_manager start` spawned `app.py`, which also opened the browser → **double launch**. Direct `python app.py` used raw `termux-open`, bypassing Chrome `am start` (violates AGENTS.md Law 13). | `app.py` now calls `server_manager.dispatch_browser`; `server_manager` sets `CHAT105_NO_BROWSER=1` for the child. Also `raise ... from exc`. |
| 4 | Medium (UX) | `templates/index.html` | Mobile Profiles list overflowed: grid track `1fr` can't shrink below content, so Edit/Delete were clipped off-screen; `T:0.15` badge wrapped mid-token; names over-truncated. | `minmax(0,1fr)`, `min-width:0` on cards, badges wrap under name, `nowrap` on badge. |
| 5 | Low | tests | Suite wrote into live `data/`, `history/`, `debug.txt`, `lib/AI_Core/config` (fake sessions like `sess-canvas-test` were already present in the uploaded archive). | `dev/conftest.py` restores guarded paths after a pytest session. |
| 6 | — | tables | (Earlier request) Tables squashed on narrow widths. | Already merged upstream as `03c9997`; verified equivalent. |

**Tests added:** `dev/test_audit_regressions.py` (4 tests, all fail on the PKG142 code, pass now, including a static undefined-name guard). Suite: 47 → 51 passing.

---

## 2. Verified OK (no action)

- **Local-only hardening:** Host (DNS-rebinding) and Origin (CSRF) checks on every route, loopback bind enforcement, log scrubbing filter, `_safe_error` redaction.
- **SSRF guard** on `/api/fetch_url`; attachment-id regex validation; profile paths resolved via guard.
- **Parser sandbox** (`profile_runtime`): `-I -S` isolated interpreter, empty env, rlimits, SHA-256 module verification, node `--max-old-space-size`. Ruff's `S603`/`PLW1510` there are noise.
- **Front end:** `node --check` clean; every inline `onclick/onchange` handler resolves to a defined function; every `getElementById` target exists. The "duplicate `welcomeHero` id" is only template strings, not live DOM.
- **Layout:** no view causes page-level horizontal overflow at 390px or 1280px. The Per-Allotment Bubble Console issues in `agent.md.md` (squished padding, spilling dropdown, uncapped height, one-letter Copy Tab button) are already resolved by the prior table/console commit.
- `print()` usage is limited to terminal banners/menus (not logging), so no §5.3 violation.

---

## 3. Findings left alone (decision needed)

1. **AI_Core import-time config rewrite (good reason to touch AI_Core).** Importing `app` rewrites `lib/AI_Core/config/ai_global_config.105a.bejson` and regenerates every `field_uuid` on each start. Harmless functionally but it dirties git on every run and defeats the freeze-manifest SHA pins. Suggested fix: only write when content actually changes, and keep `field_uuid`s stable.
2. **Google Fonts from a loopback app.** `index.html` fetches Lora/JetBrains Mono from `fonts.googleapis.com` (a privacy-relevant external call for a local key-holding app). Fallback stacks exist so it degrades fine offline. Suggest self-hosting under `static/fonts/`.
3. **Unused imports in `app.py`** (`ai_bubble_preview`, `ai_context_files_read`, `AIEnvVault`) and `Tuple` in `chat_profile_bridge.py`. Left untouched for surgical scope; remove if nothing re-exports them.
4. **Silent `except: pass` / `continue`:** `app.py` log filter (intentional, documented), `generator_tool.py` lines 66/138, `server_manager.py` browser-command loop. Consider debug-level logging so failures are diagnosable.
5. **Style nits (ruff UP/B):** `datetime.timezone.utc` → `datetime.UTC`, `zip(strict=)`, unnecessary `"r"` mode. Cosmetic; do in a dedicated cleanup pass.
6. **`dev/test_playwright_e2e.py`** depends on `termux_playwright` and a hardcoded `/storage/emulated/0/Admin/...` monitor path (violates the no-hardcoded-paths rule). Could resolve via `definitions.json`/env and skip cleanly when unavailable.
7. **Hygiene:** committed/included test artifacts in `data/telemetry/snapshots/`, `history/default/sess-*`, `debug.txt`, `server.log`. Add to `.gitignore` or purge before release.
8. **`agent.md.md`** is a stray scratch file name (double extension) containing frustrated notes with a slur. Recommend scrubbing/renaming (e.g. `dev/issues.md`) before it is committed or shared.

---

## 4. Suggestions & ideas

**Reliability**
- Add a CI-style `dev/run_all.sh` that runs pytest, `ruff --select F821,F811,E9`, `node --check` on the extracted page script, and the inline-handler cross-check (script used in this audit is easy to port to `dev/`).
- Add a Playwright-based **mobile layout smoke test** (390px): assert no element extends past the viewport outside known scroll containers. This would have caught finding #4.
- Test the failure/fallback branch of the Job executor (Interactions → geminirest) with a mocked dispatcher.

**Maintainability**
- `templates/index.html` is ~4,300 lines with ~115 KB of inline JS. Split JS into `static/js/*.js` (views, profiles, telemetry, jobs, canvas) and CSS into `static/css/`. Biggest win: cacheability, linting, and diffs. (Mind the strict-CSP note in the e2e test before moving inline handlers.)
- `app.py` (~2,400 lines): split routes into Flask Blueprints (`profiles`, `attachments`, `telemetry`, `jobs`, `canvas`, `secureenv`). Keeps one owner per route group.
- Replace repeated inline `style="..."` on toolbars/buttons with the existing component classes (`btn-secondary`, `settings-toolbar`).

**UX**
- Profiles: add a search/filter box (26 profiles and growing) and keyboard nav.
- Tables: add `scroll-snap` or a subtle right-edge fade as a "more columns →" hint on mobile.
- Telemetry: persist the selected snapshot and open/closed card state in `localStorage`.
- Add `prefers-reduced-motion` handling and visible `:focus-visible` outlines for accessibility; several icon-only buttons have `title` but no `aria-label`.

**Security / privacy**
- Keep the loopback-only default; consider logging (not blocking) rejected Host/Origin attempts at WARNING so rebinding probes are visible.
- Rate-limit `/api/chat` per session to protect paid keys from a runaway client loop.

**Ops**
- `server_manager status` could also verify the PID is actually Chat105 (check `/proc/<pid>/cmdline`) to avoid acting on a recycled PID.
- Add `/healthz` (no secrets) so `server_manager` can wait for readiness instead of `sleep(0.8)`.

---

## 5. Constraints honored

- `lib/Core`: **no changes**. `lib/AI_Core`: **no changes** (finding 3.1 is the one candidate worth a deliberate edit).
- Policy: checklist-style audit, +1 version bump, change-log and `bejson_project.json` updated (validates as BEJSON), `Project_GUID` left as `GUID_PLACEHOLDER`.
- Files changed in PKG143: `app.py`, `server_manager.py`, `templates/index.html`, `dev/change-log.md`, `bejson_project.json`, plus new `dev/test_audit_regressions.py`, `dev/conftest.py`, and this file.

*Credit: Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton*
