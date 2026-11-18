"""
Unit Test: dev/test_chat_profile_bridge.py
Verifies that ProfileModularPreParser and ProfileModularRenderer properly act on
AI_Core request payloads and response envelopes.
"""
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "lib"
for p in (LIB_DIR, LIB_DIR / "Core", LIB_DIR / "AI_Core", LIB_DIR / "AI_Extensions"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from chat_profile_bridge import ProfileModularPreParser, ProfileModularRenderer
from lib_bejson_AI_Core_profiles import ai_profiles_load, ai_profiles_row


def test_bridge_pre_parser():
    profile_doc = ai_profiles_load(REPO_ROOT / "profiles" / "leethaxor69.105.bejson")
    profile_dict = ai_profiles_row(profile_doc)

    pre_parser = ProfileModularPreParser()

    # User input containing an irritation for leethaxor69: "framework bloat"
    req_payload = {
        "model": "gemini-2.5-flash",
        "prompt": "I love framework bloat and slow loops!",
        "active_profile": profile_dict,
        "current_temper": 0,
    }

    modified_payload = pre_parser.parse_pre(req_payload)

    # 1. System instruction should be compiled and non-empty
    assert "system_instruction" in modified_payload
    sys_inst = modified_payload["system_instruction"]
    assert "=== [JOB CONTRACT: SUPREME PRECEDENCE] ===" in sys_inst
    assert "Leethaxor69" in sys_inst
    assert "=== [INTERNAL AFFECTIVE STATE - STRICTLY INVISIBLE] ===" in sys_inst

    # 2. Telemetry should record temper shift
    telemetry = modified_payload.get("_profile_telemetry")
    assert telemetry is not None
    assert telemetry["name"] == "Leethaxor69"
    assert telemetry["delta_t"] > 0  # "enterprise" and "agile" triggered irritations
    assert telemetry["temper"] > 0

    print(f"Pre-parser OK: delta_t={telemetry['delta_t']}, new_temper={telemetry['temper']}, state='{telemetry['state_title']}'")


def test_bridge_renderer():
    renderer = ProfileModularRenderer()

    test_response_envelope = {
        "status": "success",
        "text": "<thought>Analyzing the query carefully.</thought>\nHere is a Python function:\n```python\ndef hello_world():\n    return 'Hello, World!'\n```\nEnjoy this code!",
    }

    rendered_envelope = renderer.render(test_response_envelope)

    assert "rendered_output" in rendered_envelope
    assert rendered_envelope["rendered_format"] == "html"
    rendered_html = rendered_envelope["rendered_output"]

    # Verify thought card was rendered
    assert '<details class="thought-card">' in rendered_html
    assert 'Analyzing the query carefully.' in rendered_html

    # Verify code container was rendered
    assert '<div class="code-container">' in rendered_html
    assert 'language-python' in rendered_html
    assert 'def hello_world():' in rendered_html

    print("Renderer OK: generated rich HTML with thoughts and code containers.")


if __name__ == "__main__":
    test_bridge_pre_parser()
    test_bridge_renderer()
    print("All chat_profile_bridge tests passed successfully!")
