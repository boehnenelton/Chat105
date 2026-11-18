"""
E2E Browser Test: dev/test_playwright_e2e.py
Runs headless Chromium via termux_playwright against TestChat105 Flask server.
Verifies UI rendering, profile switching, modal/drawer interactions,
Pre-Parser affective temper updates, Renderer HTML/thought/code output,
responsive layout, and zero JS console/page errors.
"""
from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from werkzeug.serving import make_server

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "lib"
for p in (REPO_ROOT, LIB_DIR, LIB_DIR / "Core", LIB_DIR / "AI_Core", LIB_DIR / "AI_Extensions"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from termux_playwright import async_playwright_termux, launch
from lib_bejson_AI_Core_client_base import BaseAIClient
import app as chat_app


class E2EMockAIClient(BaseAIClient):
    """Deterministic mock Gemini client for E2E Playwright verification."""

    provider_name = "geminirest"

    def execute_call(
        self,
        provider_payload: Dict[str, Any],
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        timeout: int = 60,
    ) -> Dict[str, Any]:
        return {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": (
                                    "<thought>Evaluating framework bloat and slow loops against profile contract.</thought>\n"
                                    "### Audit Result\n\n"
                                    "Here is a clean, dependency-free replacement:\n"
                                    "```python\n"
                                    "def fast_sum(items: list[int]) -> int:\n"
                                    "    return sum(items)\n"
                                    "```\n"
                                    "Zero bloat. Ship it."
                                )
                            }
                        ],
                        "role": "model",
                    },
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {"promptTokenCount": 18, "candidatesTokenCount": 42},
        }


class ServerThread(threading.Thread):
    def __init__(self, flask_app, host: str = "127.0.0.1", port: int = 5055) -> None:
        super().__init__(daemon=True)
        self.server = make_server(host, port, flask_app, threaded=True)
        self.ctx = flask_app.app_context()
        self.ctx.push()

    def run(self) -> None:
        self.server.serve_forever()

    def shutdown(self) -> None:
        self.server.shutdown()


async def run_e2e_test(port: int = 5055) -> None:
    base_url = f"http://127.0.0.1:{port}"
    console_errors: List[str] = []
    page_errors: List[str] = []
    screenshots_dir = REPO_ROOT / "dev" / "screenshots"
    screenshots_dir.mkdir(parents=True, exist_ok=True)

    async with async_playwright_termux() as p:
        browser = await launch(p, headless=True)
        try:
            # 1. Desktop viewport
            context = await browser.new_context(viewport={"width": 1280, "height": 800})
            page = await context.new_page()

            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            await page.goto(base_url, timeout=30000, wait_until="networkidle")

            # Wait for models & profiles to populate
            await page.wait_for_selector("#profileList .profile-card", timeout=10000)
            await page.wait_for_function(
                "() => document.querySelectorAll('#modelSelect option').length > 0",
                timeout=10000,
            )

            model_count = await page.eval_on_selector_all("#modelSelect option", "els => els.length")
            profile_count = await page.eval_on_selector_all("#profileList .profile-card", "els => els.length")
            assert model_count >= 1, f"Expected models >= 1, got {model_count}"
            assert profile_count >= 4, f"Expected profiles >= 4, got {profile_count}"
            print(f"✓ Initial load OK: {model_count} models, {profile_count} profiles")

            # 2. Switch profile to Leethaxor69
            leethaxor_card = page.locator("#profileList .profile-card", has_text="Leethaxor69")
            await leethaxor_card.click()
            await page.wait_for_function(
                "() => document.getElementById('headerProfileName').textContent.includes('Leethaxor69')",
                timeout=5000,
            )
            header_name = await page.inner_text("#headerProfileName")
            assert "Leethaxor69" in header_name
            print(f"✓ Profile switched to: {header_name}")

            # 3. Toggle URL context drawer
            await page.click('button[title="Attach URL Context"]')
            url_drawer_display = await page.eval_on_selector("#urlDrawer", "el => getComputedStyle(el).display")
            assert url_drawer_display == "flex", f"Expected urlDrawer flex, got {url_drawer_display}"
            await page.click('button[title="Attach URL Context"]')
            print("✓ URL context drawer toggle OK")

            # 4. Open & close Profile Inspector Modal
            await page.click('button[title="Edit Profile Details"]')
            modal_display = await page.eval_on_selector("#profileModal", "el => getComputedStyle(el).display")
            assert modal_display == "flex", f"Expected profileModal flex, got {modal_display}"
            modal_prof_name = await page.input_value("#profName")
            assert modal_prof_name == "Leethaxor69"
            await page.click("#profileModal .btn-secondary")
            modal_display_after = await page.eval_on_selector("#profileModal", "el => getComputedStyle(el).display")
            assert modal_display_after == "none"
            print("✓ Profile modal open/inspect/close OK")

            # 5. Send chat message triggering Pre-Parser temper shift & Renderer HTML output
            initial_temper_text = await page.inner_text("#temperLabel")
            await page.fill("#chatInput", "I love framework bloat and slow loops!")
            await page.click("#sendBtn")

            # Wait for assistant message with rendered content
            await page.wait_for_selector(".msg-row.assistant .rendered-content", timeout=15000)

            # Verify thought card & expand it
            thought_card = page.locator(".msg-row.assistant details.thought-card")
            assert await thought_card.count() == 1, "Expected collapsible thought-card"
            await thought_card.locator("summary").click()
            thought_body = await thought_card.locator(".thought-body").inner_text()
            assert "Evaluating framework bloat" in thought_body
            print("✓ Renderer thought-card rendered and expanded OK")

            # Verify code container
            code_container = page.locator(".msg-row.assistant .code-container")
            assert await code_container.count() == 1, "Expected code-container"
            code_lang = await code_container.locator(".code-lang").inner_text()
            assert code_lang.lower() == "python"
            print("✓ Renderer code-container with copy button OK")

            # Verify temper updated in UI via Pre-Parser telemetry
            updated_temper_text = await page.inner_text("#temperLabel")
            assert updated_temper_text != initial_temper_text, (
                f"Expected temper to change from {initial_temper_text}, got {updated_temper_text}"
            )
            print(f"✓ Temper UI updated by Pre-Parser: {initial_temper_text} -> {updated_temper_text}")

            # Check desktop overflow
            desktop_overflow = await page.evaluate(
                "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
            )
            assert not desktop_overflow, "Desktop horizontal overflow detected"
            await page.screenshot(path=str(screenshots_dir / "desktop_chat.png"))
            print("✓ Desktop layout clean (no overflow), screenshot saved")

            # 6. Mobile viewport check + sidebar close button (✕) + profileList scroll
            await page.set_viewport_size({"width": 390, "height": 844})
            await page.wait_for_timeout(300)
            mobile_overflow = await page.evaluate(
                "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
            )
            assert not mobile_overflow, "Mobile horizontal overflow detected"

            # Open mobile sidebar via menu-toggle, then close via ✕ button
            await page.click(".menu-toggle")
            await page.wait_for_timeout(300)
            is_open = await page.eval_on_selector("#sidebar", "el => el.classList.contains('open')")
            assert is_open, "Expected mobile sidebar to open"
            close_btn_display = await page.eval_on_selector("#sidebarCloseBtn", "el => getComputedStyle(el).display")
            assert close_btn_display == "flex", f"Expected #sidebarCloseBtn flex on mobile, got {close_btn_display}"
            await page.screenshot(path=str(screenshots_dir / "mobile_sidebar_open.png"))

            await page.click("#sidebarCloseBtn")
            await page.wait_for_timeout(300)
            is_open_after = await page.eval_on_selector("#sidebar", "el => el.classList.contains('open')")
            assert not is_open_after, "Expected #sidebarCloseBtn (✕) to close sidebar"

            scroll_styles = await page.eval_on_selector(
                "#profileList",
                "el => ({ overflowY: getComputedStyle(el).overflowY, minHeight: getComputedStyle(el).minHeight })",
            )
            assert scroll_styles["overflowY"] == "auto", f"Expected overflowY auto, got {scroll_styles}"
            assert scroll_styles["minHeight"] == "0px", f"Expected minHeight 0px, got {scroll_styles}"
            print("✓ Mobile sidebar close (✕) and profile-list vertical scroll verified")

            await page.screenshot(path=str(screenshots_dir / "mobile_chat.png"))
            print("✓ Mobile layout (390x844) clean (no overflow), screenshot saved")

            await context.close()
        finally:
            await browser.close()

    assert not console_errors, f"Console errors detected: {console_errors}"
    assert not page_errors, f"Uncaught page errors detected: {page_errors}"
    print("✓ Zero console/page errors")


def main() -> None:
    # Register deterministic mock provider and explicit fallback key on app dispatcher
    chat_app.dispatcher.register_provider(E2EMockAIClient())
    chat_app.app.config["TESTING"] = True

    # Ensure key handler doesn't fail if no local key file is present during offline mock test
    orig_dispatch = chat_app.dispatcher.dispatch

    def dispatch_with_mock_key(payload: Dict[str, Any], **kwargs: Any) -> Dict[str, Any]:
        kwargs.setdefault("explicit_keys", ["mock-e2e-key"])
        return orig_dispatch(payload, **kwargs)

    chat_app.dispatcher.dispatch = dispatch_with_mock_key

    port = 5055
    server = ServerThread(chat_app.app, host="127.0.0.1", port=port)
    server.start()
    time.sleep(0.5)

    try:
        asyncio.run(run_e2e_test(port=port))
        print("\nALL PLAYWRIGHT E2E TESTS PASSED!")
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
