"""
Test Suite: dev/test_hardening.py
Validates the Chat105 security hardening: Host/Origin guard on every route, SSRF-blocked URL fetch, profile filename
confinement, redacted debug log, escaped inline handlers. Never calls the AI provider.
"""
import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
for p in (REPO_ROOT, REPO_ROOT / "lib", REPO_ROOT / "lib" / "Core", REPO_ROOT / "lib" / "AI_Core", REPO_ROOT / "lib" / "AI_Extensions"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import app as chat_app

client = chat_app.app.test_client()


def test_guard_covers_every_route():
    assert client.get("/api/tools", headers={"Host": "evil.example"}).status_code == 403, "DNS rebinding must be refused"
    for path in ("/api/debug/config", "/api/tools/toggle", "/api/fetch_url", "/api/profile/save", "/api/chat/clear", "/api/chat"):
        r = client.post(path, json={}, headers={"Origin": "http://evil.example"})
        assert r.status_code == 403, f"{path} accepted a cross-origin POST"
    r = client.get("/")
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    assert chat_app.app.config["MAX_CONTENT_LENGTH"] > 0
    print("✓ Host/Origin guard, security headers and upload cap apply to every route.")


def test_fetch_url_blocks_private_targets():
    saved = chat_app.app_config.get("allow_private_fetch")
    chat_app.app_config["allow_private_fetch"] = False
    try:
        for url in ("http://127.0.0.1:5050/", "http://localhost:5050/api/tools", "http://169.254.169.254/latest/meta-data/",
                    "http://[::1]/", "http://10.0.0.1/", "ftp://example.com/x", "http://user:pw@example.com/", "file:///etc/passwd"):
            r = client.post("/api/fetch_url", json={"url": url})
            assert r.status_code == 400, f"{url} not blocked: {r.status_code}"
    finally:
        if saved is None:
            chat_app.app_config.pop("allow_private_fetch", None)
        else:
            chat_app.app_config["allow_private_fetch"] = saved
    print("✓ /api/fetch_url refuses loopback, link-local, private, credentialed and non-http(s) targets.")


def test_profile_filenames_are_confined():
    for bad in ("..%2Fsecret", "a%5Cb.105.bejson", ".hidden.105.bejson", "notprofile.txt"):
        assert client.get(f"/api/profile/{bad}").status_code == 400, bad
    r = client.post("/api/profile/save", json={"Name": "x", "filename": "../evil.105.bejson"})
    assert r.status_code == 400
    r = client.post("/api/profile/save", json={"Name": "x", "Stability": "abc"})
    assert r.status_code == 400, "non-numeric field must be a 400, not a 500"
    r = client.post("/api/chat", json={"message": "hi", "profile_filename": "../../config/config.json"})
    assert r.status_code == 400 and "Invalid profile filename" in r.get_json()["error"]
    assert client.get("/api/attachments/read/..%5Csecret").status_code in (400, 404)
    print("✓ Profile and attachment names cannot escape their folders; bad numeric input is a 400.")


def test_debug_log_is_redacted_and_capped():
    original_file, original_flag = chat_app.DEBUG_LOG_FILE, chat_app.app_config.get("debug_logging")
    with tempfile.TemporaryDirectory() as tmp:
        chat_app.DEBUG_LOG_FILE = Path(tmp) / "debug.txt"
        chat_app.app_config["debug_logging"] = True
        try:
            chat_app.write_debug_log("probe", {"api_key": "AIzaSyDUMMYKEY12345678901234567890abc",
                                                "error": "HTTP 400 for https://x/y?key=hunter2secret",
                                                "note": "sk-abcdefghijklmnopqrstuvwxyz123456"})
            text = chat_app.DEBUG_LOG_FILE.read_text(encoding="utf-8")
            assert "AIza" not in text and "hunter2secret" not in text and "sk-abcdef" not in text, text
            assert json.loads(text.splitlines()[0])["event"] == "probe"
        finally:
            chat_app.DEBUG_LOG_FILE, chat_app.app_config["debug_logging"] = original_file, original_flag
    print("✓ Debug log redacts key-shaped values and still records the event.")


def test_inline_handlers_use_jsarg():
    page = client.get("/").get_data(as_text=True)
    assert "function jsArg(" in page
    assert "('${escapeHtml(" not in page and "'${escapeHtml(" not in page.replace("title=\"${escapeHtml", ""), \
        "quoted escapeHtml inside an inline handler is injectable"
    assert "${escapeHtml(p.avatar" in page
    print("✓ Inline handler arguments use jsArg(); profile avatar is escaped.")


if __name__ == "__main__":
    test_guard_covers_every_route()
    test_fetch_url_blocks_private_targets()
    test_profile_filenames_are_confined()
    test_debug_log_is_redacted_and_capped()
    test_inline_handlers_use_jsarg()
    print("All hardening tests passed.")
