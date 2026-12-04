# Chat105 Change Log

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
