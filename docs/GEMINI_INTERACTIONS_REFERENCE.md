# Chat105 — Reference Implementation: Google Gemini Interactions API (`v1beta/interactions`)

**Author:** Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton  
**License:** PolyForm-Noncommercial-1.0.0  
**Version:** 1.3.2 / PKG105  
**Date:** 2026-11-28  

---

## 1. Purpose

`Chat105` is the canonical working reference implementation for the **Google Gemini Interactions API** (`/v1beta/interactions`) built on `libraries_105` (`Core`, `AI_Core`, `AI_Extensions`). It demonstrates server-side conversational session graphs via `previous_interaction_id`, model-bound session tracking, automatic model failover (`gemini-3.8-flash` -> `gemini-3.6-flash`), stale `HTTP 404` session recovery, bounded multi-turn tool execution (`Tools/`), and the BEJSON 105 Context Bubble.

---

## 2. Core Modules & File Map

| File | Responsibility |
| :--- | :--- |
| `app.py` | Flask server (`127.0.0.1:5050`), `/api/chat` route, `InteractionsSessionCoordinator` wiring, `geminirest` fallback, and gated debug trace logging to `debug.txt`. |
| `lib/AI_Core/lib_bejson_AI_Core_client_geminiinteractions.py` | Zero-SDK stdlib REST client for `POST https://generativelanguage.googleapis.com/v1beta/interactions` (`x-goog-api-key` header, `timeout=40`). |
| `lib/AI_Core/lib_bejson_AI_Core_interactions_session.py` | `InteractionsSessionCoordinator`: tracks `_session_interaction_ids`, `_session_turn_counts`, and `_session_models` per `session_id`; loads `Tools/` schemas and direct `system_instruction` tools. |
| `lib/AI_Core/lib_bejson_AI_Core_dispatcher.py` | `AIDispatcher`: executes JIT key rotation, strips rejected `generation_config`/`tools` on `HTTP 400`, clears stale `previous_interaction_id` on `HTTP 404`, fails over `gemini-3.8-flash` -> `gemini-3.6-flash` on `503`/`timeout`, and injects `_effective_model`. |
| `lib/AI_Core/lib_bejson_AI_Core_translator.py` | `AITranslator`: normalizes `/v1beta/interactions` step arrays (`steps[]`: `thought`, `model_output`, `function_call`, `function_result`) and flat function tool declarations. |
| `templates/index.html` | Tri-Color Web UI with 120-second `AbortController` ceiling, collapsible Settings/Tools cards, Context Bubble Drawer, and Debug Logging toggle. |
| `dev/cli_test_interactions.py` | Standalone CLI verifier (`--mock` and `--live`) testing Turn 1 creation, Turn 2 `previous_interaction_id` chaining, and `Tools/` function call round-trips. |

---

## 3. Confirmed Wire Contract & Hardened Recovery Rules

1. **Endpoint & Authentication**:
   - `POST https://generativelanguage.googleapis.com/v1beta/interactions`
   - Header: `x-goog-api-key: <GEMINI_KEY>` (never `?key=` query string).
2. **Default Model & Failover**:
   - Primary default model: `gemini-3.6-flash` (fast ~5s response, zero 503 capacity stalls).
   - Flagship model: `gemini-3.8-flash` (automatically fails over to `gemini-3.6-flash` on `HTTP 503`, `"high demand"`, or 40-second socket read timeout).
3. **Model-Bound Session Chaining (`previous_interaction_id`)**:
   - Server-side `interaction_id` tokens are bound to the specific model variant that generated them.
   - `AIDispatcher` records `raw_provider_response_dict["_effective_model"] = active_model_name` so failover turns attribute the actual model used (`gemini-3.6-flash`).
   - `InteractionsSessionCoordinator.record_turn(session_id, interaction_id, model=model_used)` stores the active model per session. If the user or failover changes the model on a subsequent turn, `prepare_request_payload()` omits `previous_interaction_id` (`prev_id = None`) to start a fresh chain and prevent `HTTP 404`.
   - If the upstream API ever returns `HTTP 404` (`"Requested entity was not found"`) on a chained turn, `AIDispatcher` pops `previous_interaction_id` from `active_wire_payload` and retries immediately as a fresh turn.
4. **Timeout Hierarchy**:
   - Backend socket timeout (`GeminiInteractionsClient` & `GeminiRestClient`): `40 seconds`.
   - Frontend browser `AbortController` timeout (`templates/index.html`): `120 seconds` (`120000 ms`), leaving ample headroom for primary execution + failover or `geminirest` fallback without premature client abort.
5. **Debug Trace Logging (`debug.txt`)**:
   - Controlled via `POST /api/debug/config` (`{"debug_logging": true}`) or the Settings -> Debug Logging checkbox.
   - Appends structured JSONL events (`chat_dispatch_start`, `chat_primary_error`, `chat_dispatch_success`, `chat_dispatch_exception`) to `/storage/emulated/0/chattest/debug.txt`.
