"""Headless browser smoke tests for the chat page and the Settings page.

These run the real page scripts (chat-page.js, settings.js and the others) in a
browser, against the app served on localhost with the DeepSeek client
stubbed out. They catch script errors that string checks on the page
source miss.

They need Playwright and a browser: ``pip install playwright`` and
``python -m playwright install chromium``. Without them the tests are
skipped. CI runs them in the "Browser smoke test" job.
"""
import asyncio
import json
import threading

from browser import REPLY, ask, back_to_chat, launch as _launch, open_settings, saved_line, sync_api, until


def test_chat_page_loads_and_shows_a_streamed_reply(page):
    page.fill("#user_message", "hello")
    page.click("#send-btn")

    until(page,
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


def test_images_from_other_sites_in_replies_are_links(opened, web_app, monkeypatch):
    async def reply_with_image(messages, **kwargs):
        yield {"type": "content", "text": "See ![chart](https://img.example/chart.png) here"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply_with_image)
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        requested = []
        pg.route("https://img.example/**", lambda route: (requested.append(route.request.url), route.abort()))
        pg.goto(opened())
        pg.wait_for_selector("#user_message")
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
    until(page,
        "text => document.getElementById('chat-history').innerText.includes(text)", arg=REPLY, timeout=15000)
    until(page,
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


def test_code_block_copy_button_copies_the_code(opened, web_app, monkeypatch):
    async def reply_with_code(messages, **kwargs):
        yield {"type": "content", "text": "Here:\n\n```python\nprint('hi')\n```\n"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply_with_code)
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        pg.goto(opened())
        pg.wait_for_selector("#user_message")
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
        until(pg, "() => window.__copied.length > 0", timeout=5000)
        copied = pg.evaluate("() => window.__copied")
        browser.close()

    assert copied[-1].strip() == "print('hi')"


def test_stream_error_keeps_the_partial_reply_and_ends_thinking(opened, web_app, monkeypatch):
    from deepseek_wrapper.errors import DeepSeekAPIError

    async def reply_then_fail(messages, **kwargs):
        yield {"type": "content", "text": "Partial answer"}
        raise DeepSeekAPIError("upstream down", status_code=503)

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply_then_fail)
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        pg.goto(opened())
        pg.wait_for_selector("#user_message")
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


def test_a_reply_renders_the_same_before_and_after_reload(opened, web_app, monkeypatch):
    text = "# Title\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- item\n\n```python\nx = 1\n```\n"

    async def reply(messages, **kwargs):
        yield {"type": "content", "text": text}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply)
    shown = "() => { const c = [...document.querySelectorAll('#chat-history .msg-row .content')].pop();" \
            " return {html: c.innerHTML.replace(/\\s+/g, ' '), copy: c.querySelectorAll('.code-copy-btn').length}; }"
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        pg.goto(opened())
        pg.wait_for_selector("#user_message")
        pg.wait_for_load_state("networkidle")
        pg.fill("#user_message", "table please")
        pg.click("#send-btn")
        pg.wait_for_selector("#chat-history table", timeout=15000)
        until(pg, "() => !window.__activeStream", timeout=15000)
        pg.wait_for_timeout(300)
        live = pg.evaluate(shown)
        pg.reload()
        pg.wait_for_load_state("networkidle")
        pg.wait_for_timeout(300)
        reloaded = pg.evaluate(shown)
        browser.close()

    assert live == reloaded
    assert live["copy"] == 1


def test_no_empty_date_labels_above_hidden_messages(opened, web_app, monkeypatch):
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
        pg.goto(opened())
        pg.wait_for_selector("#user_message")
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


def test_reply_says_when_older_messages_were_not_sent(opened, web_app, monkeypatch):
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
        pg.goto(opened())
        pg.wait_for_selector("#user_message")
        pg.wait_for_load_state("networkidle")
        pg.fill("#user_message", "new question")
        pg.click("#send-btn")
        pg.wait_for_selector("#chat-history .context-note", timeout=15000)
        note = pg.inner_text("#chat-history .context-note")
        browser.close()

    assert "oldest messages in this chat were not sent to the model" in note
    assert errors == []


def test_prompts_can_be_written_used_renamed_and_deleted(page, web_app, monkeypatch):
    """#150: one list in Settings, and the same one next to the message box."""
    seen = []

    async def record(messages, **kwargs):
        seen.append(messages[0]["content"])
        yield {"type": "content", "text": REPLY}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", record)
    options = page.locator("#prompt-picker option").all_inner_texts()
    assert options[0] == "No prompt" and "Code reviewer" in options

    open_settings(page, "Prompts")
    page.click("text=New prompt")
    page.keyboard.type("Pirate")
    page.click("text=Save prompt")
    assert "Write the prompt first." in page.inner_text(".prompt-edit .error")
    page.keyboard.type("Answer like a pirate.")
    page.click("text=Save prompt")
    saved_line(page, "Prompt saved: Pirate.")
    back_to_chat(page)
    assert page.input_value("#prompt-picker") == "Pirate"  # a new prompt is used at once
    ask(page, "hello")
    assert seen[-1].startswith("Answer like a pirate.")

    page.select_option("#prompt-picker", label="No prompt")
    until(page, "() => localStorage.getItem('ds_system_prompt') === null")

    open_settings(page, "Prompts")
    page.click("[aria-label='Edit Pirate']")
    page.keyboard.press("Control+a")
    page.keyboard.type("Sea captain")
    page.keyboard.press("Enter")
    saved_line(page, "Prompt saved: Sea captain.")
    page.click("[aria-label='Edit Translator']")
    page.click(".prompt-edit >> text=Delete")
    page.click(".prompt-edit .sure .danger")
    saved_line(page, "Prompt deleted: Translator.")
    page.reload()
    page.wait_for_load_state("networkidle")
    names = page.evaluate("[...document.querySelectorAll('#prompt-picker option')].map(o => o.text)")
    assert "Sea captain" in names and "Pirate" not in names and "Translator" not in names
    assert page.evaluate("getPref('ds_system_prompt')") == ""
    assert page.errors == []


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


def test_streamed_reply_shows_cache_hits(opened, web_app, monkeypatch):
    """#153"""
    async def reply(messages, **kwargs):
        yield {"type": "content", "text": REPLY}
        yield {"type": "usage", "prompt_tokens": 1300, "completion_tokens": 45, "prompt_cache_hit_tokens": 1100}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply)
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        pg.goto(opened())
        pg.wait_for_selector("#user_message")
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
    until(page, "document.getElementById('chat-history').innerText.includes('chunk2')",
                           timeout=15000)
    assert page.input_value("#user_message") == ""

    page.click("#send-btn")

    until(page, "!window.__activeStream", timeout=5000)
    history = page.inner_text("#chat-history")
    assert "Stopped" in history
    assert "chunk199" not in history
    assert page.get_attribute("#send-btn", "aria-label") == "Send message"
    assert finished == []
    assert page.errors == []


def questions(page):
    return page.locator("#question-list button").all_inner_texts()


def wait_for_text(page, text):
    until(page, "t => document.getElementById('chat-history').innerText.includes(t)",
                           arg=text, timeout=15000)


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
    until(page, "() => document.querySelectorAll('#saved-list a').length === 2")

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
    until(page, "() => document.querySelectorAll('#saved-list a').length === 1")
    page.wait_for_selector("#saved-list .confirm", state="detached")

    # Delete all, from Settings; the open chat was one of them.
    open_settings(page, "Saved chats")
    page.click("text=Delete the saved chat")
    page.click(".sure .danger")
    page.wait_for_selector("text=No chats are saved.")
    page.evaluate("closeSettings()")
    page.wait_for_selector(".empty-chat")
    assert list(web_app.saved_chats.ids()) == []
    assert page.errors == []


def test_saving_chats_can_be_switched_off(page, web_app):
    open_settings(page, "Saved chats")
    page.uncheck(".chats [role=switch]")
    saved_line(page, "Save chats: off")
    back_to_chat(page)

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
    until(page, "() => !window.__activeStream")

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
    until(page, left + " > 200")
    page.wait_for_timeout(200)
    reading_at = page.evaluate(top)
    wait_for_text(page, "line 80")
    assert page.evaluate(top) == reading_at

    page.click("#scroll-bottom")
    until(page, "() => !window.__activeStream", timeout=15000)
    until(page, left + " < 5")
    assert page.errors == []


def test_escape_leaves_settings_and_leaves_a_reply_running(page, web_app, monkeypatch):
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
    page.wait_for_selector("#settings section")
    page.keyboard.press("Escape")
    page.wait_for_selector("#settings-view", state="hidden")
    assert page.evaluate("window.__activeStream !== null")

    page.keyboard.press("Escape")
    assert page.evaluate("window.__activeStream === null")


def test_a_question_among_the_older_messages_can_be_opened(opened, web_app, monkeypatch):
    seeded = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"msg {i}",
               "timestamp": f"2026-12-10T12:{i:02d}:00Z"} for i in range(50)]
    monkeypatch.setattr(web_app, "load_history", lambda request: [dict(m) for m in seeded])
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        pg = browser.new_page()
        pg.add_init_script("localStorage.setItem('ds_history_window', '30')")
        pg.goto(opened())
        pg.wait_for_selector("#user_message")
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
    until(page, "document.getElementById('send-btn').dataset.streaming === 'false'")

    assert page.locator(".msg-row.assistant .content p").bounding_box() == writing
