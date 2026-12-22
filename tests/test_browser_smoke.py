"""Headless browser smoke tests for the chat page and the Settings modal.

These run the real page scripts (chat.html and settings-modal.js) in a
browser, against the app served on localhost with the DeepSeek client
stubbed out. They catch script errors that string checks on the page
source miss.

They need Playwright and a browser: ``pip install playwright`` and
``python -m playwright install chromium``. Without them the tests are
skipped. CI runs them in the "Browser smoke test" job.
"""
import asyncio
import json
import os
import socket
import threading
import time

import pytest

# CI sets REQUIRE_BROWSER so a broken browser install fails the job instead of skipping it.
REQUIRE_BROWSER = bool(os.getenv("REQUIRE_BROWSER"))
if REQUIRE_BROWSER:
    from playwright import sync_api
else:
    sync_api = pytest.importorskip("playwright.sync_api")

REPLY = "Smoke test reply"


def _launch(p):
    try:
        return p.chromium.launch()
    except Exception:
        pass
    # Fall back to an installed Chrome or Edge on developer machines.
    for channel in ("chrome", "msedge"):
        try:
            return p.chromium.launch(channel=channel)
        except Exception:
            continue
    if REQUIRE_BROWSER:
        pytest.fail("no browser available for Playwright (REQUIRE_BROWSER is set)")
    pytest.skip("no browser available for Playwright")


@pytest.fixture
def live_server(web_app, monkeypatch):
    import uvicorn

    async def fake_events(messages, **kwargs):
        yield {"type": "content", "text": REPLY}

    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_events)

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(web_app.app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started:
        if time.time() > deadline:
            pytest.fail("test server did not start")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def page(live_server):
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_context().new_page()
        pg.errors = []
        pg.on("pageerror", lambda exc: pg.errors.append(str(exc)))
        pg.goto(live_server + "/")
        pg.wait_for_load_state("networkidle")
        yield pg
        browser.close()


def test_chat_page_loads_and_shows_a_streamed_reply(page):
    page.fill("#user_message", "hello")
    page.click("#send-btn")

    page.wait_for_function(
        "text => document.getElementById('chat-history').innerText.includes(text)",
        arg=REPLY,
        timeout=15000,
    )
    assert "hello" in page.inner_text("#chat-history")
    assert page.errors == []


def test_theme_toggle_runs_without_errors(page):
    page.click("#theme-toggle")
    page.wait_for_timeout(200)

    assert page.errors == []


def test_settings_modal_opens_and_lists_models(page):
    page.click("#settings-btn")
    page.wait_for_selector("#settings-modal.show", timeout=5000)
    page.wait_for_selector("#model-selection-container .model-option", state="attached", timeout=5000)

    names = page.locator("#model-selection-container .model-option").evaluate_all(
        "els => els.map(e => e.dataset.model)"
    )
    assert "deepseek-flash" in names
    assert page.errors == []


def test_choosing_a_model_in_settings_switches_the_model(page, web_app):
    """#1: the model picked in Settings is used and shown next to the message box."""
    page.click("#settings-btn")
    page.wait_for_selector("#settings-modal.show", timeout=5000)
    page.wait_for_selector("#model-selection-container .model-option", state="attached", timeout=5000)
    names = page.locator("#model-selection-container .model-option").evaluate_all(
        "els => els.map(e => e.dataset.model)"
    )
    original = web_app.client.get_default_model()
    other = next(n for n in names if n != original)
    try:
        page.click(".modal-tab-btn[data-tab='model']")
        page.locator(f"#model-selection-container .model-option[data-model='{other}']").click()
        page.evaluate("() => window.saveSettingsModal()")

        page.wait_for_function(
            "name => document.getElementById('model-picker').value === name",
            arg=other, timeout=5000,
        )
        assert web_app.client.get_default_model() == other
        assert page.errors == []
    finally:
        web_app.client.set_default_model(original)


def test_settings_modal_shows_saved_preferences(page):
    """#31: opening Settings threw before the saved preferences were filled in."""
    page.evaluate(
        "() => { localStorage.setItem('ds_history_window', '100');"
        " localStorage.setItem('ds_follow_replies', 'false');"
        " localStorage.setItem('ds_details_default', 'true'); }"
    )
    page.click("#settings-btn")
    page.wait_for_selector("#settings-modal.show", timeout=5000)

    assert page.input_value("#appearance-history-window") == "100"
    assert not page.is_checked("#behavior-auto-scroll")
    assert page.is_checked("#behavior-details-default")
    assert page.errors == []


def test_preferences_share_one_set_of_defaults(page):
    """#107: an empty system prompt is not saved, so the server's default prompt applies."""
    page.click("#settings-btn")
    page.wait_for_selector("#settings-modal.show", timeout=5000)
    page.wait_for_function("() => document.getElementById('appearance-history-window').value === '50'")
    assert page.input_value("#settings-system-prompt") == ""
    page.evaluate("() => window.saveSettingsModal()")
    page.wait_for_function("() => localStorage.getItem('ds_history_window') !== null", timeout=5000)

    stored = page.evaluate("""() => ({
        prompt: localStorage.getItem('ds_system_prompt'),
        window: localStorage.getItem('ds_history_window'),
        defaults: [getPref('ds_system_prompt'), getPref('ds_follow_replies'), getPref('ds_history_window')],
    })""")
    assert stored["prompt"] is None
    assert stored["window"] == "50"
    assert stored["defaults"] == ["", True, 50]
    assert page.errors == []


def test_images_from_other_sites_in_replies_are_links(live_server, web_app, monkeypatch):
    async def reply_with_image(messages, **kwargs):
        yield {"type": "content", "text": "See ![chart](https://img.example/chart.png) here"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply_with_image)
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        requested = []
        pg.route("https://img.example/**", lambda route: (requested.append(route.request.url), route.abort()))
        pg.goto(live_server + "/")
        pg.wait_for_load_state("networkidle")
        pg.fill("#user_message", "hello")
        pg.click("#send-btn")
        pg.wait_for_selector("#chat-history a[href='https://img.example/chart.png']", timeout=15000)
        streamed_images = pg.locator("#chat-history img[src*='img.example']").count()
        pg.reload()
        pg.wait_for_load_state("networkidle")
        reloaded_images = pg.locator("#chat-history img[src*='img.example']").count()
        browser.close()

    assert streamed_images == 0 and reloaded_images == 0
    assert requested == []


def test_message_times_are_local_and_survive_a_reload(page):
    page.fill("#user_message", "hello")
    page.click("#send-btn")
    page.wait_for_function(
        "text => document.getElementById('chat-history').innerText.includes(text)", arg=REPLY, timeout=15000)
    page.wait_for_function(
        "() => [...document.querySelectorAll('#chat-history .timestamp')].every(t => t.getAttribute('data-time'))",
        timeout=15000)

    def shown():
        return page.evaluate("""() => {
            const expected = d => d.toLocaleTimeString(undefined, {hour: 'numeric', minute: '2-digit'});
            return {
                times: [...document.querySelectorAll('#chat-history .timestamp')].map(t =>
                    [t.textContent.trim(), expected(new Date(t.getAttribute('data-time')))]),
                separators: [...document.querySelectorAll('#chat-history .date-separator')].map(s => s.textContent.trim()),
            };
        }""")

    live = shown()
    page.reload()
    page.wait_for_load_state("networkidle")
    reloaded = shown()

    for view in (live, reloaded):
        assert len(view["times"]) == 2
        assert all(text == expected for text, expected in view["times"])
        assert view["separators"] == ["Today"]
    assert page.errors == []


def test_code_block_copy_button_copies_the_code(live_server, web_app, monkeypatch):
    async def reply_with_code(messages, **kwargs):
        yield {"type": "content", "text": "Here:\n\n```python\nprint('hi')\n```\n"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply_with_code)
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        pg.goto(live_server + "/")
        pg.wait_for_load_state("networkidle")
        # Record what is copied instead of touching the real clipboard.
        pg.evaluate("""() => {
            window.__copied = [];
            Object.defineProperty(navigator, 'clipboard', {configurable: true,
                value: {writeText: t => { window.__copied.push(t); return Promise.resolve(); }}});
        }""")
        pg.fill("#user_message", "code please")
        pg.click("#send-btn")
        pg.wait_for_selector("#chat-history .code-copy-btn", timeout=15000)
        pg.wait_for_timeout(300)  # let the reply finish rendering
        pg.locator("#chat-history .code-copy-btn").last.click()
        pg.wait_for_function("() => window.__copied.length > 0", timeout=5000)
        copied = pg.evaluate("() => window.__copied")
        browser.close()

    assert copied[-1].strip() == "print('hi')"


def test_stream_error_keeps_the_partial_reply_and_ends_thinking(live_server, web_app, monkeypatch):
    from deepseek_wrapper.errors import DeepSeekAPIError

    async def reply_then_fail(messages, **kwargs):
        yield {"type": "content", "text": "Partial answer"}
        raise DeepSeekAPIError("upstream down", status_code=503)

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply_then_fail)
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        pg.goto(live_server + "/")
        pg.wait_for_load_state("networkidle")
        pg.fill("#user_message", "hello")
        pg.click("#send-btn")
        pg.wait_for_selector("#chat-history .problem", timeout=15000)
        bubble = pg.locator("#chat-history .msg-row").last
        text = bubble.inner_text()
        bars = bubble.locator(".live-status").count()
        browser.close()

    assert "Partial answer" in text and "upstream down" in text
    assert bars == 0


def test_a_reply_renders_the_same_before_and_after_reload(live_server, web_app, monkeypatch):
    text = "# Title\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- item\n\n```python\nx = 1\n```\n"

    async def reply(messages, **kwargs):
        yield {"type": "content", "text": text}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply)
    shown = "() => { const c = [...document.querySelectorAll('#chat-history .msg-row .content')].pop();" \
            " return {html: c.innerHTML.replace(/\\s+/g, ' '), copy: c.querySelectorAll('.code-copy-btn').length}; }"
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        pg.goto(live_server + "/")
        pg.wait_for_load_state("networkidle")
        pg.fill("#user_message", "table please")
        pg.click("#send-btn")
        pg.wait_for_selector("#chat-history table", timeout=15000)
        pg.wait_for_function("() => !window.__activeStream", timeout=15000)
        pg.wait_for_timeout(300)
        live = pg.evaluate(shown)
        pg.reload()
        pg.wait_for_load_state("networkidle")
        pg.wait_for_timeout(300)
        reloaded = pg.evaluate(shown)
        browser.close()

    assert live == reloaded
    assert live["copy"] == 1


def test_no_empty_date_labels_above_hidden_messages(live_server, web_app, monkeypatch):
    seeded = []
    for day, count in ((8, 15), (9, 15), (10, 10)):
        for i in range(count):
            seeded.append({"role": "user" if i % 2 == 0 else "assistant", "content": f"day {day} msg {i}",
                           "timestamp": f"2026-12-{day:02d}T12:{i:02d}:00Z"})
    monkeypatch.setattr(web_app, "load_history", lambda request: [dict(m) for m in seeded])
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        pg.add_init_script("localStorage.setItem('ds_history_window', '25')")  # hides all of day 8
        pg.goto(live_server + "/")
        pg.wait_for_load_state("networkidle")
        pg.wait_for_timeout(300)
        empty = pg.evaluate("""() => [...document.querySelectorAll('#chat-history .date-separator')]
            .filter(s => getComputedStyle(s).display !== 'none')
            .filter(s => { let el = s.nextElementSibling;
                while (el && !el.classList.contains('date-separator')) {
                    if (el.classList.contains('msg-row') && !el.hidden) return false;
                    el = el.nextElementSibling; }
                return true; }).length""")
        visible = pg.locator("#chat-history .date-separator:visible").count()
        browser.close()

    assert empty == 0
    assert visible == 2  # the last two days still have visible messages


def test_reply_says_when_older_messages_were_not_sent(live_server, web_app, monkeypatch):
    """#148"""
    seeded = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"old {i} " + "x" * 800,
               "timestamp": f"2026-12-10T12:{i:02d}:00Z"} for i in range(10)]
    monkeypatch.setattr(web_app, "load_history", lambda request: [dict(m) for m in seeded])
    monkeypatch.setenv("MAX_CONTEXT_TOKENS", "1000")
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        errors = []
        pg.on("pageerror", lambda exc: errors.append(str(exc)))
        pg.goto(live_server + "/")
        pg.wait_for_load_state("networkidle")
        pg.fill("#user_message", "new question")
        pg.click("#send-btn")
        pg.wait_for_selector("#chat-history .context-note", timeout=15000)
        note = pg.inner_text("#chat-history .context-note")
        browser.close()

    assert "oldest messages in this chat were not sent to the model" in note
    assert errors == []


def test_saved_prompts_can_be_saved_picked_renamed_and_deleted(live_server, web_app, monkeypatch):
    """#150"""
    seen = []

    async def record(messages, **kwargs):
        seen.append(messages[0]["content"])
        yield {"type": "content", "text": REPLY}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", record)
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        errors = []
        pg.on("pageerror", lambda exc: errors.append(str(exc)))
        pg.goto(live_server + "/")
        pg.wait_for_load_state("networkidle")

        # The built-in examples are offered; "Default" is selected.
        options = pg.locator("#prompt-picker option").all_inner_texts()
        assert options[0] == "Default prompt" and "Code reviewer" in options
        assert pg.input_value("#prompt-picker") == ""

        # Save a new prompt in Settings.
        pg.click("#settings-btn")
        pg.wait_for_selector("#settings-modal.show", timeout=5000)
        pg.fill("#settings-system-prompt", "Answer like a pirate.")
        pg.fill("#preset-name", "Pirate")
        pg.click("#preset-save")
        assert "Pirate" in pg.locator("#preset-list option").all_inner_texts()
        pg.evaluate("() => window.closeSettingsModal && window.closeSettingsModal()")

        # Pick it next to the message box and send: the server gets it as the system prompt.
        pg.select_option("#prompt-picker", label="Pirate")
        pg.fill("#user_message", "hello")
        pg.click("#send-btn")
        pg.wait_for_function("t => document.getElementById('chat-history').innerText.includes(t)",
                             arg=REPLY, timeout=15000)
        assert seen[-1].startswith("Answer like a pirate.")

        # Back to Default: no custom prompt is sent.
        pg.select_option("#prompt-picker", label="Default prompt")
        assert pg.evaluate("() => localStorage.getItem('ds_system_prompt')") is None

        # Rename and delete in Settings; the changes survive a reload.
        pg.click("#settings-btn")
        pg.wait_for_selector("#settings-modal.show", timeout=5000)
        pg.select_option("#preset-list", label="Pirate")
        pg.fill("#preset-name", "Sea captain")
        pg.click("#preset-rename")
        pg.select_option("#preset-list", label="Translator")
        pg.click("#preset-delete")
        pg.reload()
        pg.wait_for_load_state("networkidle")
        names = pg.locator("#prompt-picker option").all_inner_texts()
        browser.close()

    assert "Sea captain" in names and "Pirate" not in names and "Translator" not in names
    assert errors == []


def test_import_button_replaces_the_conversation(page):
    """#152"""
    exported = [{"role": "user", "content": "imported question", "timestamp": "2026-12-01T10:00:00Z"},
                {"role": "assistant", "content": "imported answer", "timestamp": "2026-12-01T10:00:05Z"}]
    page.on("dialog", lambda dialog: dialog.accept())
    with page.expect_navigation():
        page.set_input_files("#import-file", files=[{"name": "chat.json", "mimeType": "application/json",
                                                       "buffer": json.dumps(exported).encode()}])
    page.wait_for_load_state("networkidle")

    text = page.inner_text("#chat-history")
    assert "imported question" in text and "imported answer" in text
    assert page.errors == []


def test_streamed_reply_shows_cache_hits(live_server, web_app, monkeypatch):
    """#153"""
    async def reply(messages, **kwargs):
        yield {"type": "content", "text": REPLY}
        yield {"type": "usage", "prompt_tokens": 1300, "completion_tokens": 45, "prompt_cache_hit_tokens": 1100}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply)
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        pg.goto(live_server + "/")
        pg.wait_for_load_state("networkidle")
        pg.fill("#user_message", "hello")
        pg.click("#send-btn")
        pg.wait_for_selector("#chat-history .usage-note", timeout=15000)
        note = pg.inner_text("#chat-history .usage-note")
        browser.close()

    assert note == "1,345 tokens (1,300 in, 1,100 from cache, 45 out)"


def test_stop_button_stops_a_reply_while_the_message_box_is_empty(page, web_app, monkeypatch):
    # The message box is required and is emptied on send; the Stop button
    # must still work instead of being blocked by form validation.
    finished = []

    async def slow_events(messages, **kwargs):
        import asyncio

        for i in range(200):
            yield {"type": "content", "text": f"chunk{i} "}
            await asyncio.sleep(0.05)
        finished.append(True)

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", slow_events)
    page.fill("#user_message", "count slowly")
    page.click("#send-btn")
    page.wait_for_function("document.getElementById('chat-history').innerText.includes('chunk2')",
                           timeout=15000)
    assert page.input_value("#user_message") == ""

    page.click("#send-btn")

    page.wait_for_function("!window.__activeStream", timeout=5000)
    history = page.inner_text("#chat-history")
    assert "Stopped" in history
    assert "chunk199" not in history
    assert page.get_attribute("#send-btn", "aria-label") == "Send message"
    assert finished == []
    assert page.errors == []


def ask(page, text):
    page.fill("#user_message", text)
    page.click("#send-btn")
    page.wait_for_function(
        "text => [...document.querySelectorAll('.msg-row.user .content')].some(c => c.innerText === text)",
        arg=text, timeout=15000)
    page.wait_for_function("() => !window.__activeStream", timeout=15000)


def questions(page):
    return page.locator("#question-list button").all_inner_texts()


def wait_for_text(page, text):
    page.wait_for_function("t => document.getElementById('chat-history').innerText.includes(t)",
                           arg=text, timeout=15000)


def open_settings(page, tab):
    page.click("#settings-btn")
    page.click(f".modal-tab-btn[data-tab='{tab}']")


def save_settings(page):
    page.click("#settings-form button[type=submit]")
    page.wait_for_selector("#settings-modal", state="hidden")


def test_the_chat_sits_beside_the_sidebar_and_fills_the_window(page):
    page.set_viewport_size({"width": 1280, "height": 800})
    chat = page.locator("#page").bounding_box()
    rail = page.locator("#sidebar").bounding_box()

    assert (rail["x"], rail["width"]) == (0, 280)
    assert (chat["x"], chat["y"], chat["width"], chat["height"]) == (280, 0, 1000, 800)
    assert page.is_visible("#send-btn")


def test_on_a_phone_the_sidebar_waits_behind_a_button(page):
    page.set_viewport_size({"width": 390, "height": 844})
    ask(page, "hello " + "averylongword" * 12)
    ask(page, "a second question")  # one question alone has no list to jump in

    assert page.locator("#page").bounding_box()["width"] == 390
    assert page.evaluate("document.documentElement.scrollWidth") == 390
    assert page.locator("#user_message").bounding_box()["width"] > 300
    page.wait_for_selector("#settings-btn", state="hidden")  # it slides out when the window shrinks

    page.click("#sidebar-open")
    page.wait_for_selector("#settings-btn", state="visible")
    page.keyboard.press("Escape")
    page.wait_for_selector("#settings-btn", state="hidden")
    assert page.evaluate("document.activeElement.id") == "sidebar-open"

    page.click("#sidebar-open")
    page.click("#question-list button")
    page.wait_for_selector("#settings-btn", state="hidden")
    assert page.errors == []


def test_saved_chats_are_listed_reopened_and_deleted(page, web_app, monkeypatch):
    """#75"""
    ask(page, "first question")
    ask(page, "second question")
    assert questions(page) == ["first question", "second question"]
    address = page.evaluate("location.pathname")
    assert address.startswith("/c/")

    page.click(".new-chat")
    page.wait_for_selector(".empty-chat")
    ask(page, "another chat")
    page.wait_for_function("() => document.querySelectorAll('#saved-list a').length === 2")

    # Everything held in memory is gone, as after a restart.
    store = next(v for v in vars(web_app).values() if isinstance(v, web_app.ConversationStore))
    for chat_id in web_app.saved_chats.ids():
        store.forget(chat_id)
    page.click(f"#saved-list a[href='{address}']")
    page.wait_for_url("**" + address)
    page.wait_for_load_state("networkidle")
    assert questions(page) == ["first question", "second question"]
    assert REPLY in page.inner_text("#chat-history")

    # Deleting asks first, and "Keep" keeps it.
    other = page.locator("#saved-list li", has_text="another chat")
    other.hover()
    other.locator(".delete").click()
    page.click("#saved-list .confirm button:has-text('Keep')")
    assert page.locator("#saved-list a").count() == 2
    other.hover()
    other.locator(".delete").click()
    page.click("#saved-list .confirm button:has-text('Delete')")
    page.wait_for_function("() => document.querySelectorAll('#saved-list a').length === 1")
    page.wait_for_selector("#saved-list .confirm", state="detached")

    # Delete all, from Settings; the open chat was one of them.
    open_settings(page, "chats")
    page.click("#delete-all-btn")
    page.click("#delete-all-yes")
    page.wait_for_selector(".empty-chat")
    assert list(web_app.saved_chats.ids()) == []
    assert page.errors == []


def test_saving_chats_can_be_switched_off(page, web_app):
    open_settings(page, "chats")
    page.wait_for_function("() => document.getElementById('chats-folder').textContent !== ''")
    assert page.is_checked("#save-chats")
    page.uncheck("#save-chats")
    save_settings(page)

    ask(page, "do not keep this")

    assert page.evaluate("location.pathname") == "/"
    assert list(web_app.saved_chats.ids()) == []
    assert "not being saved" in page.inner_text("#saved-note")
    assert page.errors == []


def test_two_tabs_keep_their_own_chats(page, live_server):
    ask(page, "tab one")
    other = page.context.new_page()
    other.goto(live_server + "/")
    other.click(".new-chat")
    other.wait_for_selector(".empty-chat")
    ask(other, "tab two")
    ask(page, "tab one again")
    page.reload()

    assert questions(page) == ["tab one", "tab one again"]
    assert questions(other) == ["tab two"]


def test_try_again_asks_once_more_without_repeating_the_question(page, web_app, monkeypatch):
    from deepseek_wrapper.errors import DeepSeekAPIError

    tries = []

    async def fail_once(messages, **kwargs):
        tries.append([m["content"] for m in messages if m["role"] == "user"])
        if len(tries) == 1:
            raise DeepSeekAPIError("Insufficient Balance", status_code=402)
        yield {"type": "content", "text": REPLY}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fail_once)
    ask(page, "hello")
    assert "out of credit" in page.inner_text(".problem")
    page.reload()  # the card is still there afterwards, and still works
    page.wait_for_load_state("networkidle")
    page.click(".retry-btn")
    wait_for_text(page, REPLY)
    page.wait_for_function("() => !window.__activeStream")

    assert tries == [["hello"], ["hello"]]
    assert page.locator(".problem").count() == 0
    assert questions(page) == ["hello"]


def test_a_message_that_was_not_delivered_is_kept_and_sent_again(page):
    page.route("**/chat/stream*", lambda route: route.abort())
    page.fill("#user_message", "please arrive")
    page.click("#send-btn")
    page.wait_for_selector(".problem")
    assert page.input_value("#user_message") == "please arrive"
    assert questions(page) == []

    page.unroute("**/chat/stream*")
    page.click(".retry-btn")
    wait_for_text(page, REPLY)

    assert page.locator(".problem").count() == 0
    assert page.input_value("#user_message") == ""
    assert questions(page) == ["please arrive"]


def test_the_page_follows_a_reply_until_the_reader_scrolls_up(page, web_app, monkeypatch):
    async def long_reply(messages, **kwargs):
        import asyncio

        for i in range(120):
            yield {"type": "content", "text": f"line {i}\n\n"}
            await asyncio.sleep(0.03)

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", long_reply)
    left = ("(() => { const c = document.getElementById('chat-history');"
            " return c.scrollHeight - c.scrollTop - c.clientHeight; })()")
    top = "document.getElementById('chat-history').scrollTop"
    page.fill("#user_message", "count")
    page.click("#send-btn")
    wait_for_text(page, "line 40")
    assert page.evaluate(left) < 60

    page.mouse.move(700, 300)
    page.mouse.wheel(0, -400)
    page.wait_for_function(left + " > 200")
    page.wait_for_timeout(200)
    reading_at = page.evaluate(top)
    wait_for_text(page, "line 80")
    assert page.evaluate(top) == reading_at

    page.click("#scroll-bottom")
    page.wait_for_function("() => !window.__activeStream", timeout=15000)
    page.wait_for_function(left + " < 5")
    assert page.errors == []


def test_tool_keys_can_be_entered_in_settings(page, monkeypatch):
    monkeypatch.setenv("EMAIL_SMTP_SERVER", "smtp.example.com")
    monkeypatch.delenv("SEARCH_ENGINE_ID", raising=False)
    sent = []
    page.route("**/save_api_keys", lambda route: (sent.append(route.request.post_data_json),
                                                  route.fulfill(json={"success": True})))
    open_settings(page, "tools")
    page.click(".tool[data-tool='web_search'] summary")
    page.fill("#websearch-api-key", "made-up-key")
    page.fill("#websearch-engine-id", "made-up-id")
    page.wait_for_function("() => document.getElementById('email-smtp-server').value === 'smtp.example.com'")
    save_settings(page)

    # Only what was changed is sent, not the server name that was already there.
    assert sent == [{"SEARCH_API_KEY": "made-up-key", "SEARCH_ENGINE_ID": "made-up-id"}]
    assert page.errors == []


def test_appearance_settings_apply_after_a_reload(page):
    ask(page, "hello")
    open_settings(page, "appearance")
    page.check("#appearance-compact-density")
    page.check("#appearance-show-timestamps")
    page.fill("#settings-avatar", "T")
    save_settings(page)
    page.reload()

    look = page.evaluate("""() => {
        const row = document.querySelector('.msg-row.user');
        return { gap: getComputedStyle(document.documentElement).getPropertyValue('--gap').trim(),
                 badge: getComputedStyle(row, '::after').content,
                 time: getComputedStyle(row.querySelector('.timestamp')).opacity };
    }""")
    assert look == {"gap": "12px", "badge": '"T"', "time": "1"}


def test_escape_closes_settings_and_leaves_a_reply_running(page, web_app, monkeypatch):
    async def slow(messages, **kwargs):
        import asyncio

        for i in range(100):
            yield {"type": "content", "text": f"w{i} "}
            await asyncio.sleep(0.05)

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", slow)
    page.fill("#user_message", "go")
    page.click("#send-btn")
    wait_for_text(page, "w3")
    page.click("#settings-btn")
    page.keyboard.press("Escape")
    page.wait_for_selector("#settings-modal", state="hidden")
    assert page.evaluate("window.__activeStream !== null")

    page.keyboard.press("Escape")
    assert page.evaluate("window.__activeStream === null")


def test_a_question_among_the_older_messages_can_be_opened(live_server, web_app, monkeypatch):
    seeded = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"msg {i}",
               "timestamp": f"2026-12-10T12:{i:02d}:00Z"} for i in range(50)]
    monkeypatch.setattr(web_app, "load_history", lambda request: [dict(m) for m in seeded])
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        pg.add_init_script("localStorage.setItem('ds_history_window', '30')")
        pg.goto(live_server + "/")
        pg.wait_for_load_state("networkidle")
        before = pg.locator(".msg-row:visible").count()
        pg.locator("#question-list button").first.click()
        pg.wait_for_timeout(300)
        after = pg.locator(".msg-row:visible").count()
        in_view = pg.evaluate("() => { const r = document.querySelector('.msg-row').getBoundingClientRect();"
                              " return r.top >= 0 && r.bottom <= innerHeight; }")
        browser.close()

    assert (before, after, in_view) == (30, 50, True)


def test_a_question_picked_in_the_sidebar_is_the_one_marked(page):
    """Short answers leave several questions in view; the picked one counts, not the last."""
    for text in ("first question", "second question", "third question"):
        ask(page, text)

    page.click("#question-list li:nth-child(2) button")
    page.wait_for_timeout(200)

    assert page.inner_text("#question-list [aria-current]") == "second question"


def test_a_long_question_is_folded_until_asked_for(page):
    text = "why does this fail?\n" + "\n".join(f"line {i}" for i in range(60))
    ask(page, text)
    for _ in range(2):  # as sent, and as rendered by the server
        height = "document.querySelector('.msg-row.user .content').clientHeight"
        assert page.evaluate(height) < 300
        page.click("text=Show all")
        assert page.evaluate(height) > 1000
        page.click("text=Show less")
        assert page.evaluate(height) < 300
        page.reload()
        page.wait_for_load_state("networkidle")
    assert page.errors == []


def test_the_buttons_of_a_question_never_cover_its_words(page):
    page.set_viewport_size({"width": 860, "height": 700})
    ask(page, "a question that is long enough to reach the end of its line " * 3)
    page.hover(".msg-row.user")

    words, buttons = (page.locator(f".msg-row.user {part}").bounding_box() for part in (".content", ".message-actions"))

    assert words["x"] + words["width"] <= buttons["x"]


def test_the_text_does_not_move_when_a_reply_finishes(page, web_app, monkeypatch):
    done = threading.Event()

    async def events(messages, **kwargs):
        yield {"type": "content", "text": "The whole reply."}
        while not done.is_set():
            await asyncio.sleep(0.02)

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", events)
    page.fill("#user_message", "hello")
    page.click("#send-btn")
    page.wait_for_selector(".msg-row.assistant .content p")
    writing = page.locator(".msg-row.assistant .content p").bounding_box()
    done.set()
    page.wait_for_function("document.getElementById('send-btn').dataset.streaming === 'false'")

    assert page.locator(".msg-row.assistant .content p").bounding_box() == writing


def test_nothing_is_saved_when_one_value_is_refused(page, web_app):
    """Settings said "Not saved" but had already stored the other changes."""
    open_settings(page, "model")
    page.wait_for_function("document.getElementById('model-max-tokens').value !== ''")
    page.fill("#model-temperature", "1.5")
    page.fill("#model-max-tokens", "999999")
    page.evaluate("switchTab('appearance')")
    page.check("#appearance-compact-density")
    page.click("#settings-form footer .main")
    page.wait_for_selector(".toast.error")

    assert "whole number from 1 to 393,216" in page.inner_text(".toast.error")
    assert page.evaluate("getPref('ds_compact_density')") is False
    assert web_app.load_config()["temperature"] == 0.7
    assert page.evaluate("document.getElementById('settings-modal').open")


def test_an_emptied_number_goes_back_to_the_default(page, web_app):
    web_app.update_config("temperature", 1.5)
    open_settings(page, "model")
    page.wait_for_function("document.getElementById('model-temperature').value === '1.5'")
    page.fill("#model-temperature", "")
    save_settings(page)
    assert web_app.load_config()["temperature"] == 0.7


def test_refreshing_the_models_keeps_an_unsaved_choice(page, web_app, monkeypatch):
    monkeypatch.setattr(web_app.client, "_fetch_models", lambda: ["deepseek-flash", "deepseek-v4-pro", "deepseek-next"])
    open_settings(page, "model")
    current = web_app.client.get_default_model()
    page.locator(f"#model-selection-container input:not([value='{current}'])").first.check()
    chosen = page.input_value("#model-selection-container input:checked")
    page.click("#refresh-models")
    page.wait_for_selector("#model-selection-container input[value='deepseek-next']")
    assert page.input_value("#model-selection-container input:checked") == chosen
    monkeypatch.setattr(web_app.client, "_models_cache", None)


def test_a_key_nobody_tested_is_not_called_ready(page):
    label = lambda tool: page.evaluate("t => TOOL_STATES[toolState(t)]", tool)
    assert label(None) == "Not set up"
    assert label({"status": "ready", "api_key_validated": False}) == "Key saved, not tested"
    assert label({"status": "ready", "api_key_validated": True}) == "Ready"
    assert label({"status": "error", "api_key_validated": True}) == "The key does not work"
    assert label({"status": "ready", "dry_run": True}) == "Rehearsal only, sends nothing"


def test_enter_in_the_name_of_a_prompt_saves_the_prompt(page):
    open_settings(page, "general")
    page.fill("#settings-system-prompt", "Answer in rhyme.")
    page.fill("#preset-name", "Poet")
    page.press("#preset-name", "Enter")
    assert "Poet" in page.evaluate("getPref('ds_prompt_presets').map(p => p.name)")
    assert page.evaluate("document.getElementById('settings-modal').open")
