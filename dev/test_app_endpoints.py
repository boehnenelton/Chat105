"""
Test Suite: dev/test_app_endpoints.py
Validates all Flask endpoints and Profile Pre-Parser & Renderer pipeline in Chat105.
"""
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "lib"
for p in (REPO_ROOT, LIB_DIR, LIB_DIR / "Core", LIB_DIR / "AI_Core", LIB_DIR / "AI_Extensions"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from app import app


def test_flask_endpoints():
    client = app.test_client()

    # 1. Test GET /
    res_index = client.get("/")
    assert res_index.status_code == 200
    html_text = res_index.get_data(as_text=True)
    assert "BEJSON 105 Chat" in html_text
    assert "Active Model" in html_text
    print("✓ GET / returned 200 OK with Chat UI markup.")

    # 2. Test GET /api/models
    res_models = client.get("/api/models")
    assert res_models.status_code == 200
    data_models = res_models.get_json()
    assert "models" in data_models
    assert len(data_models["models"]) > 0
    print(f"✓ GET /api/models returned {len(data_models['models'])} active models.")

    # 3. Test GET /api/profiles
    res_profiles = client.get("/api/profiles")
    assert res_profiles.status_code == 200
    data_profiles = res_profiles.get_json()
    assert "profiles" in data_profiles
    assert len(data_profiles["profiles"]) >= 4
    print(f"✓ GET /api/profiles returned {len(data_profiles['profiles'])} seed profiles.")

    # 4. Test GET /api/profile/technical/default.105.bejson
    res_def_profile = client.get("/api/profile/technical/default.105.bejson")
    assert res_def_profile.status_code == 200
    data_def_profile = res_def_profile.get_json()
    assert data_def_profile.get("Name") == "Senior Collaborator"
    assert data_def_profile.get("Archetype") == "Architect & Peer"
    print("✓ GET /api/profile/technical/default.105.bejson returned valid profile data.")

    # 5. Test POST /api/profile/save (create new test profile)
    new_profile_payload = {
        "filename": "unit_test_profile.105.bejson",
        "Name": "Unit Test Agent",
        "Archetype": "Automated Tester",
        "Temperature": 0.5,
        "Avatar_Data": "⚡",
        "Stability": 1,
        "Starting_Temper": 10,
        "Irritations": ["broken tests", "regressions"],
        "Pleasures": ["green checkmarks", "atomic commits"],
        "Persona": "A vigilant test runner that rejoices when all tests pass.",
        "System_Instruction": "Verify everything thoroughly.",
    }
    res_save = client.post(
        "/api/profile/save",
        data=json.dumps(new_profile_payload),
        content_type="application/json",
    )
    assert res_save.status_code == 200
    save_data = res_save.get_json()
    assert save_data.get("status") == "success"
    print("✓ POST /api/profile/save successfully validated and saved 105 profile.")

    # Clean up test profile
    test_file = REPO_ROOT / "profiles" / "unit_test_profile.105.bejson"
    if test_file.exists():
        test_file.unlink()
        print("✓ Cleaned up temporary unit test profile.")

    # 6. Test Chat Dispatch Pipeline with Mock Provider
    from lib_bejson_AI_Core_client_base import BaseAIClient
    from app import dispatcher, profile_pre_parser, profile_renderer

    class MockAIClient(BaseAIClient):
        provider_name = "geminirest"

        def execute_call(self, provider_payload, api_key=None, model=None, timeout=60):
            return {
                "candidates": [{
                    "content": {
                        "parts": [{
                            "text": "<thought>Synthesizing response for user query.</thought>\nHere is the test result:\n```python\nprint('Test Passed')\n```\nAll systems nominal."
                        }],
                        "role": "model",
                    },
                    "finishReason": "STOP",
                }],
                "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 25},
            }

    dispatcher.register_provider(MockAIClient())

    chat_payload = {
        "prompt": "I love framework bloat and slow loops!",
        "model": "gemini-flash-latest",
        "profile_filename": "persona/leethaxor69.105.bejson",
        "current_temper": 0,
    }
    mock_request_payload = {
        "provider": "geminirest",
        "model": "gemini-flash-latest",
        "prompt": chat_payload["prompt"],
        "active_profile": client.get("/api/profile/persona/leethaxor69.105.bejson").get_json(),
        "current_temper": 0,
    }
    envelope = dispatcher.dispatch(mock_request_payload, provider="geminirest", explicit_keys=["mock-key"])

    assert "rendered_output" in envelope
    assert envelope["rendered_format"] == "html"
    assert '<details class="thought-card">' in envelope["rendered_output"]
    assert 'Synthesizing response for user query.' in envelope["rendered_output"]
    assert '<div class="code-container">' in envelope["rendered_output"]
    assert envelope["_profile_telemetry"]["delta_t"] > 0
    print("✓ Full AI_Core Dispatch pipeline verified: Pre-Parser (temper delta) + Renderer (HTML cards & thoughts).")

    print("\nAll endpoint unit tests passed successfully!")


if __name__ == "__main__":
    test_flask_endpoints()
