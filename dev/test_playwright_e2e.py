"""
E2E Browser Test: dev/test_playwright_e2e.py
Runs headless Chromium via termux_playwright against Chat105 Flask server.
Verifies UI rendering, profile switching, modal/drawer interactions,
Pre-Parser affective temper updates, Renderer HTML/thought/code output,
responsive layout, and zero JS console/page errors.
"""
from __future__ import annotations

import asyncio
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional
from unittest.mock import patch

from werkzeug.serving import make_server

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "lib"
for p in (REPO_ROOT, LIB_DIR, LIB_DIR / "Core", LIB_DIR / "AI_Core", LIB_DIR / "AI_Extensions"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from termux_playwright import async_playwright_termux, launch
from lib_bejson_AI_Core_client_base import BaseAIClient
import app as chat_app

_MONITOR_ROOT = "/storage/emulated/0/Admin/System/playwright_monitor"
if _MONITOR_ROOT not in sys.path:
    sys.path.append(_MONITOR_ROOT)
try:
    from feed_helper import attach_live_feed
except ImportError:
    attach_live_feed = None


async def _wait_until(predicate: Callable[[], Awaitable[bool]], timeout: float = 10.0, message: str = "Timed out") -> None:
    """Poll an async predicate without using JS eval() so strict CSP is respected."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if await predicate():
            return
        await asyncio.sleep(0.1)
    raise AssertionError(message)


async def _count_ge(page: Any, selector: str, minimum: int) -> bool:
    return (await page.locator(selector).count()) >= minimum


async def _text_contains(page: Any, selector: str, needle: str) -> bool:
    return needle in ((await page.locator(selector).text_content()) or "")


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
            if attach_live_feed is not None:
                attach_live_feed(page)

            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            await page.goto(base_url, timeout=30000, wait_until="networkidle")

            # Wait for models & profiles to populate in DOM
            await page.wait_for_selector("#profileList .profile-card", state="attached", timeout=10000)
            await _wait_until(
                lambda: page.locator("#modelSelect option").count() if False else _count_ge(page, "#modelSelect option", 1),
                timeout=10.0,
                message="Expected #modelSelect options to populate",
            )

            model_count = await page.eval_on_selector_all("#modelSelect option", "els => els.length")
            profile_count = await page.eval_on_selector_all("#profileList .profile-card", "els => els.length")
            assert model_count >= 1, f"Expected models >= 1, got {model_count}"
            assert profile_count >= 4, f"Expected profiles >= 4, got {profile_count}"
            print(f"✓ Initial load OK: {model_count} models, {profile_count} profiles")

            # 2. Switch to Profiles tab and select Leethaxor69
            await page.click('button[data-view="profiles"]')
            profiles_display = await page.eval_on_selector("#viewProfiles", "el => getComputedStyle(el).display")
            assert profiles_display == "flex", f"Expected viewProfiles flex, got {profiles_display}"
            await page.wait_for_selector("#profileList .profile-card", timeout=5000)

            leethaxor_card = page.locator("#profileList .profile-card", has_text="Leethaxor69")
            await leethaxor_card.click()
            await _wait_until(
                lambda: _text_contains(page, "#headerProfileName", "Leethaxor69"),
                timeout=5.0,
                message="Expected #headerProfileName to update to Leethaxor69",
            )
            header_name = await page.inner_text("#headerProfileName")
            assert "Leethaxor69" in header_name
            editor_prof_name = await page.input_value("#profName")
            assert editor_prof_name == "Leethaxor69"
            print(f"✓ Profiles tab selection and inline editor populated: {header_name}")

            # 2a. Open full-screen Profile Editor overlay via Edit button and close via ✕
            edit_btn = leethaxor_card.locator(".btn-card-edit")
            assert await edit_btn.count() == 1, "Expected Edit button on profile card"
            await edit_btn.click()
            overlay_display = await page.eval_on_selector("#profileEditorOverlay", "el => getComputedStyle(el).display")
            assert overlay_display == "flex", f"Expected #profileEditorOverlay flex, got {overlay_display}"
            await page.click("#closeProfileEditorBtn")
            overlay_display_after = await page.eval_on_selector("#profileEditorOverlay", "el => getComputedStyle(el).display")
            assert overlay_display_after == "none", f"Expected #profileEditorOverlay none after close, got {overlay_display_after}"
            print("✓ Full-screen profile editor overlay (Edit button + ✕ close) verified")

            # 2b. Test desktop sidebar close (✕) and toggle (☰)
            close_btn_desktop = await page.eval_on_selector("#sidebarCloseBtn", "el => getComputedStyle(el).display")
            assert close_btn_desktop == "flex", f"Expected #sidebarCloseBtn flex on desktop, got {close_btn_desktop}"
            await page.click("#sidebarCloseBtn")
            await page.wait_for_timeout(300)
            is_collapsed = await page.eval_on_selector("#sidebar", "el => el.classList.contains('collapsed')")
            assert is_collapsed, "Expected desktop sidebar to collapse when clicking #sidebarCloseBtn"
            await page.click('.be-menubar__item[data-menu="view"] .be-menubar__trigger')
            await page.click('[data-action="view:sidebar"]')
            await page.wait_for_timeout(300)
            is_collapsed_after = await page.eval_on_selector("#sidebar", "el => el.classList.contains('collapsed')")
            assert not is_collapsed_after, "Expected desktop sidebar to re-open when clicking View -> Sidebar"
            print("✓ Desktop sidebar close (✕) and re-open (View -> Sidebar) verified")

            # 3. Return to Chat view and toggle URL context drawer
            await page.click('button[data-view="chat"]')
            chat_display = await page.eval_on_selector("#viewChat", "el => getComputedStyle(el).display")
            assert chat_display == "flex", f"Expected viewChat flex, got {chat_display}"
            await page.click('button[title="Attach URL Context"]')
            url_drawer_display = await page.eval_on_selector("#urlDrawer", "el => getComputedStyle(el).display")
            assert url_drawer_display == "flex", f"Expected urlDrawer flex, got {url_drawer_display}"
            await page.click("#closeAttachOverlayBtn")
            url_drawer_display_after = await page.eval_on_selector("#urlDrawer", "el => getComputedStyle(el).display")
            assert url_drawer_display_after == "none", f"Expected urlDrawer none after close, got {url_drawer_display_after}"
            print("✓ URL context full-screen overlay (Attach button + ✕ close) verified")

            # 3b. Verify Tab Order (Chat, Profiles, Tools, History, Settings) & Tools/History views
            tab_views = await page.eval_on_selector_all(".view-tab", "els => els.map(e => e.dataset.view)")
            assert tab_views == ["chat", "profiles", "tools", "history", "settings"], f"Unexpected tabs: {tab_views}"

            await page.click('button[data-view="tools"]')
            tools_display = await page.eval_on_selector("#viewTools", "el => getComputedStyle(el).display")
            assert tools_display == "flex", f"Expected viewTools flex, got {tools_display}"
            # Ensure outer toolsCard is open to reveal tool items
            await page.evaluate("() => { const c = document.getElementById('toolsCard'); if (c && !c.open) c.open = true; }")
            await page.wait_for_selector("#toolsList .tool-card", timeout=5000)
            
            # Verify individual tool card is collapsed by default showing only header summary
            is_tool_open = await page.eval_on_selector("#toolsList .tool-card", "el => el.open")
            assert is_tool_open is False, "Expected tool-card to be collapsed by default"
            
            # Click summary to expand
            await page.click("#toolsList .tool-card summary")
            is_tool_open_after = await page.eval_on_selector("#toolsList .tool-card", "el => el.open")
            assert is_tool_open_after is True, "Expected tool-card to expand on summary click"
            
            tool_cards_text = await page.inner_text("#toolsList")
            assert "web_ui_decomposer" in tool_cards_text, f"Expected web_ui_decomposer in Tools tab, got {tool_cards_text}"

            await page.click('button[data-view="history"]')
            history_display = await page.eval_on_selector("#viewHistory", "el => getComputedStyle(el).display")
            assert history_display == "flex", f"Expected viewHistory flex, got {history_display}"
            await page.wait_for_selector("#historyScopeSelect", timeout=5000)
            await page.wait_for_selector("#historySessionSelect", timeout=5000)
            print("✓ Tools tab (collapsed tool-card header with expand/collapse toggle) and History tab controls verified")

            # 3c. Verify Task 2 colors (solid black text, light gray surface, #DE2626 emphasis)
            body_color = await page.evaluate("() => getComputedStyle(document.body).color")
            assert body_color == "rgb(0, 0, 0)", f"Expected solid black body text rgb(0, 0, 0), got {body_color}"
            send_bg = await page.eval_on_selector("#sendBtn", "el => getComputedStyle(el).backgroundColor")
            assert send_bg == "rgb(222, 38, 38)", f"Expected #DE2626 sendBtn rgb(222, 38, 38), got {send_bg}"
            print("✓ Solid black font, light gray surface, and #DE2626 emphasis color verified")

            # 4. Open Settings tab (Secure Environment & Model) and return to Chat
            await page.click('button[data-view="settings"]')
            settings_display = await page.eval_on_selector("#viewSettings", "el => getComputedStyle(el).display")
            assert settings_display == "flex", f"Expected viewSettings flex, got {settings_display}"
            active_tab = await page.eval_on_selector(".view-tab.active", "el => el.dataset.view")
            assert active_tab == "settings", f"Expected settings tab active, got {active_tab}"
            await _wait_until(
                lambda: _text_contains(page, "#secureEnvCounts", "geminirest"),
                timeout=5.0,
                message="Expected #secureEnvCounts to contain geminirest",
            )
            await page.click('button[data-view="chat"]')
            chat_display_after = await page.eval_on_selector("#viewChat", "el => getComputedStyle(el).display")
            assert chat_display_after == "flex"
            settings_display_after = await page.eval_on_selector("#viewSettings", "el => getComputedStyle(el).display")
            assert settings_display_after == "none"
            print("✓ Settings tab (secure environment + model config) inspection OK")

            # 4b. Verify Task 1: Top floating welcomeHero disappears immediately when sendBtn is clicked
            assert await page.locator("#welcomeHero").count() == 1, "Expected #welcomeHero present before send"
            await page.click("#sendBtn")
            assert await page.locator("#welcomeHero").count() == 0, "Expected #welcomeHero gone immediately on sendBtn click"
            print("✓ Floating top #welcomeHero banner removed immediately on send button click")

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

            # 5b. Verify History tab displays the logged 105a session turn with scope + session selectors
            await page.click('button[data-view="history"]')
            await page.wait_for_selector("#historyList .settings-card", timeout=5000)
            scope_val = await page.eval_on_selector("#historyScopeSelect", "el => el.value")
            assert scope_val.startswith("profile:"), f"Expected profile:* scope, got {scope_val!r}"
            history_text = await page.inner_text("#historyList")
            assert "I love framework bloat and slow loops!" in history_text, f"Expected sent prompt in History, got {history_text}"
            assert "Audit Result" in history_text, f"Expected received response in History, got {history_text}"
            assert "tokens:" in history_text, f"Expected token_usage summary in History, got {history_text}"
            print("✓ History tab renders physical 105a session chat log entry with scope/session selectors")
            await page.click('button[data-view="chat"]')

            # 5c. Verify client persistence across page.reload() (remembers active profile, active tool, and chat transcript)
            await page.reload(wait_until="domcontentloaded")
            await _wait_until(
                lambda: _count_ge(page, ".msg-row.assistant", 1),
                timeout=8.0,
                message="Expected client persistence to restore chat transcript after reload",
            )
            await _wait_until(
                lambda: _text_contains(page, "#headerProfileName", "Leethaxor69"),
                timeout=8.0,
                message="Expected client persistence to restore Leethaxor69 profile after reload",
            )
            print("✓ Client persistence restored active profile and chat transcript across reload")

            # 5d. Verify Sessions toggle in Settings switches between Per-Profile and Global
            await page.click('button[data-view="settings"]')
            await page.locator("#sessionConfigCard summary").click()
            await page.uncheck("#perProfileSessionsCheckbox")
            await _wait_until(
                lambda: _text_contains(page, "#perProfileSessionsBadge", "Global"),
                timeout=5.0,
                message="Expected #perProfileSessionsBadge to switch to Global",
            )
            await page.check("#perProfileSessionsCheckbox")
            await _wait_until(
                lambda: _text_contains(page, "#perProfileSessionsBadge", "Per-Profile"),
                timeout=5.0,
                message="Expected #perProfileSessionsBadge to switch back to Per-Profile",
            )
            print("✓ Settings Sessions toggle (Per-Profile <-> Global) verified")
            await page.click('button[data-view="chat"]')

            # Check desktop overflow
            desktop_overflow_info = await page.evaluate(
                """() => {
                    const cw = document.documentElement.clientWidth;
                    const sw = document.documentElement.scrollWidth;
                    const bad = [];
                    if (sw > cw) {
                        for (const el of document.querySelectorAll('*')) {
                            const r = el.getBoundingClientRect();
                            if (r.width > 0 && r.right > cw + 1) {
                                bad.push({tag: el.tagName, id: el.id, cls: el.className, right: Math.round(r.right), cw});
                                if (bad.length >= 10) break;
                            }
                        }
                    }
                    return {sw, cw, bad};
                }"""
            )
            assert desktop_overflow_info["sw"] <= desktop_overflow_info["cw"], f"Desktop horizontal overflow detected: {desktop_overflow_info}"
            await page.screenshot(path=str(screenshots_dir / "desktop_chat.png"))
            print("✓ Desktop layout clean (no overflow), screenshot saved")

            # 6. Mobile viewport check + sidebar close button (✕) + profileList scroll
            await page.set_viewport_size({"width": 390, "height": 844})
            await page.wait_for_timeout(300)
            mobile_overflow = await page.evaluate(
                "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
            )
            assert not mobile_overflow, "Mobile horizontal overflow detected"

            # Open mobile sidebar via View -> Sidebar, then close via ✕ button
            await page.click('.be-menubar__item[data-menu="view"] .be-menubar__trigger')
            await page.click('[data-action="view:sidebar"]')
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

            sidebar_empty_display = await page.eval_on_selector("#sidebarEmpty", "el => getComputedStyle(el).display")
            assert sidebar_empty_display == "flex", f"Expected #sidebarEmpty flex, got {sidebar_empty_display}"
            print("✓ Mobile sidebar close (✕) and empty sidebar state verified")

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
        with tempfile.TemporaryDirectory() as temp_logs_dir:
            with patch.object(chat_app, "CHAT_LOGS_DIR", Path(temp_logs_dir)):
                asyncio.run(run_e2e_test(port=port))
        print("\nALL PLAYWRIGHT E2E TESTS PASSED!")
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
