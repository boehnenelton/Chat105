# Security Notes: Chat105 audit/harden pass (2026-11-28, V1.3.3 PKG107)

Scope rule for this pass: the AI call (api_chat, _resolve_target_provider, api_chat_clear, sendMessage, every file already in lib/) was NOT modified.

| ID | Sev | Area | Finding | Status |
|---|---|---|---|---|
| C105-1 | High | all `/api/*` | Origin/Host guard covered only `/api/secureenv`. Every other write route (tools toggle, profile save, attachments, debug config, fetch_url, chat) accepted cross-origin POSTs and DNS-rebinding Host headers while the server holds live API keys. | fixed: `install_flask_guard` on every route (Host loopback, Origin loopback + same port, Sec-Fetch-Site cross-site refused on writes) |
| C105-2 | High | `/api/fetch_url` | SSRF: any http(s) URL, redirects followed, no address check (loopback services, 169.254.169.254, LAN). | fixed: connect-time public-address check (no TOCTOU), per-hop redirect re-check, proxies ignored, userinfo/non-http(s) refused; `allow_private_fetch` config opt-in (default false) |
| C105-3 | Med | profile routes + `/api/chat` `profile_filename` | Substring check for `..` and `/` only; `PROFILES_DIR / name` read/written. | fixed: allow-list regex + `.105.bejson` suffix on get/save; `/api/chat` is guarded by a `before_request` check so the chat handler itself is unchanged |
| C105-4 | Med | `debug.txt` | Details written verbatim, unbounded size, default file mode. | fixed: `redact_structure` + `append_capped_log` (2 MB, one backup, 0600 on create) |
| C105-5 | Med | server.log / werkzeug | Exception text and request lines could carry `?key=` or key-shaped tokens. | fixed: redacting log filter on every root handler; non-chat error responses redacted |
| C105-6 | Med | `index.html` inline handlers | `onclick="f('${escapeHtml(x)}')"`: the browser decodes `&#039;` back to `'` before the JS parses (attribute-injection into JS). Profile avatar rendered unescaped. | fixed: `jsArg()` (JSON literal then HTML-escaped) for all 9 sites; avatar escaped |
| C105-7 | Low | bind | `--host 0.0.0.0` / `HOST` / config `host` allowed with no auth and live keys. | fixed: `enforce_loopback_bind` in app.py, run_chat.py, server_manager.py (exit 2) |
| C105-8 | Low | `/api/profile/save` | Non-numeric Stability/Creativity/etc. raised an unhandled 500. | fixed: 400 |
| C105-9 | Low | attachments read | id not shape-checked at the route. | fixed: `[A-Za-z0-9_-]{1,64}` (library `context_files` left untouched) |

## Found, NOT changed (inside the AI call / owner decision)
- **AI-1 (bug):** `lib/AI_Core/lib_bejson_AI_Core_dispatcher.py:227` compares against `ERR_AI_HTTP_TIMEOUT`, which the dispatcher never imports (import block lines 29-35). Any call that reaches that comparison raises `NameError` instead of rotating/retrying. Reproduced by `test_gemini_interactions_key_rotation_on_429` in libraries_105. One-line fix: add `ERR_AI_HTTP_TIMEOUT` to that import list.
- **AI-2 (hygiene):** the V1.3.2 commit stamped one RELATIONAL_ID (`8203bb84-...`) into 82+ library files and overwrote 42 per-file `VERSION` constants (e.g. models 2.0.1 -> 1.3.2), including frozen Core files. Header `Version:` lines still disagree with the constants.
- **AI-3:** the three `AI_Extensions/*/extension.105a.bejson` sha256 pins do not match the plugin files (Error 241), so `dev/smoke_test.py` step 3 fails. Predates this pass; re-pinning is an owner decision.
- **AI-4 (packaging):** `Chat105.zip` and `Chat105-V132-PKG106.zip` are tracked in git inside the project; `.git` was inside the uploaded archive. `*.zip` now git-ignored (existing tracked copies not removed).

Residual risks: no authentication (same-origin gate is not authentication; a non-browser local process can omit `Origin`); CSP keeps `'unsafe-inline'` for scripts because the page uses inline handlers; `allow_private_fetch=true` re-opens SSRF by design.
