"""What the browser tests share. Skips them where Playwright or a browser is missing."""
import os
import time

import pytest

# CI sets REQUIRE_BROWSER so a broken browser install fails the job instead of skipping it.
REQUIRE_BROWSER = bool(os.getenv("REQUIRE_BROWSER"))
if REQUIRE_BROWSER:
    from playwright import sync_api
else:
    sync_api = pytest.importorskip("playwright.sync_api")

# The browser is a program of its own, so it is told as well: only this computer, and
# the site chat.html loads its three script libraries from.
ONLY_HERE = ["--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1, EXCLUDE cdn.jsdelivr.net"]

REPLY = "Smoke test reply"


def launch(p):
    try:
        return p.chromium.launch(args=ONLY_HERE)
    except Exception:
        pass
    # Fall back to an installed Chrome or Edge on developer machines.
    for channel in ("chrome", "msedge"):
        try:
            return p.chromium.launch(channel=channel, args=ONLY_HERE)
        except Exception:
            continue
    if REQUIRE_BROWSER:
        pytest.fail("no browser available for Playwright (REQUIRE_BROWSER is set)")
    pytest.skip("no browser available for Playwright")


def until(page, expression, arg=None, timeout=10000):
    """Wait until the expression is true. Playwright's own wait_for_function needs eval, which the page forbids."""
    end = time.monotonic() + timeout / 1000
    while not page.evaluate(expression, arg):
        assert time.monotonic() < end, f"still not true: {expression} ({arg})"
        page.wait_for_timeout(30)


def ask(page, text):
    page.fill("#user_message", text)
    page.click("#send-btn")
    until(page, 
        "text => [...document.querySelectorAll('.msg-row.user .content')].some(c => c.innerText === text)",
        arg=text, timeout=15000)
    until(page, "() => !window.__activeStream", timeout=15000)


def open_settings(page, section="Replies"):
    page.evaluate("section => openSettings(section)", section)
    page.wait_for_selector(f"#settings section h2:text-is('{section}')")


def saved_line(page, text):
    try:
        until(page, "t => document.getElementById('settings-saved').innerText.includes(t)", arg=text)
    except AssertionError:
        pytest.fail(f"expected {text!r}, the line says {page.inner_text('#settings-saved')!r}")


def back_to_chat(page):
    page.click("#settings-rail .back")
    page.wait_for_selector("#user_message")
