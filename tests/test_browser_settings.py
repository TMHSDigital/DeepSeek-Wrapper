"""Headless browser tests for the Settings page. See test_browser_smoke.py for what they need."""
import re
from pathlib import Path

import pytest
from browser import ask, back_to_chat, open_settings, saved_line, until

from deepseek_wrapper.client import DeepSeekClient
from deepseek_wrapper.errors import DeepSeekAuthError
from deepseek_wrapper.tools.weather import WeatherTool


def pref(page, key):
    return page.evaluate("key => getPref(key)", key)


def side(page, section):
    return page.inner_text(f"#settings-sections li:has(.name:text-is('{section}')) .value")


def section(page, name):
    return page.locator(f"#settings section:has(> h2:text-is('{name}'))")


@pytest.fixture(autouse=True)
def _keep_env(monkeypatch):
    import os
    before = dict(os.environ)
    for name in list(os.environ):
        if name.startswith(("EMAIL_", "SEARCH_", "OPENWEATHERMAP_", "WOLFRAM_")):
            del os.environ[name]
    os.environ["EMAIL_DRY_RUN"] = "true"
    yield
    os.environ.clear()
    os.environ.update(before)


def test_choosing_a_model_switches_it_everywhere_and_undo_puts_it_back(page, web_app, monkeypatch):
    monkeypatch.setattr(web_app.client, "config", web_app.client.config)
    original = web_app.client.get_default_model()
    page.click("#settings-btn")
    other = page.locator("[aria-label=Model] input:not(:checked)").first
    name = other.get_attribute("value")
    try:
        other.check()
        saved_line(page, f"Saved. Model: {name}.")
        assert web_app.client.get_default_model() == name
        assert side(page, "Replies") == name.replace("deepseek-", "")
        assert page.evaluate("document.getElementById('model-picker').value") == name
        page.click("#settings-saved button")
        saved_line(page, "Put back as it was.")
        assert web_app.client.get_default_model() == original
        assert page.errors == []
    finally:
        web_app.client.set_default_model(original)


def test_reasoning_variety_and_the_longest_reply_are_saved(page, web_app):
    open_settings(page)
    assert page.is_disabled("#settings input[type=range]")
    page.click("[aria-label=Reasoning] label:has-text('Off')")
    saved_line(page, "Reasoning: Off")
    page.locator("#settings input[type=range]").press("ArrowRight")
    saved_line(page, "Variety: 1.1")
    longest = page.get_by_label("Longest reply, in tokens")
    for wrong in ("0", "393,217", "12.5", "many"):
        longest.fill(wrong)
        longest.press("Tab")
        assert "whole number from 1 to 393,216" in section(page, "Replies").inner_text()
    longest.fill("4,000")
    longest.press("Tab")
    saved_line(page, "Longest reply: 4,000 tokens")
    config = web_app.load_config()
    assert (config["reasoning"], config["temperature"], config["max_tokens"]) == ("off", 1.1, 4000)

    longest.fill("")
    longest.press("Tab")
    saved_line(page, "Longest reply: DeepSeek decides")
    assert web_app.load_config()["max_tokens"] is None
    assert page.errors == []


def test_a_change_that_could_not_be_saved_says_so(page, web_app):
    open_settings(page)
    page.route("**/api/set-config", lambda route: route.abort())
    page.click("[aria-label=Reasoning] label:has-text('Low')")
    saved_line(page, "Not saved: The app did not answer.")
    assert page.is_checked("[aria-label=Reasoning] input[value=high]")


def test_automatic_colors_follow_the_computer(page):
    look = "document.documentElement.dataset.theme"
    page.emulate_media(color_scheme="dark")
    until(page, look + " === 'dark'")
    open_settings(page, "Chat page")
    page.click("[aria-label=Colors] label:has-text('Light')")
    until(page, look + " === 'light'")
    page.reload()
    assert page.evaluate(look) == "light"
    page.wait_for_selector("#settings section")  # the address opens Settings again
    page.click("[aria-label=Colors] label:has-text('Automatic')")
    until(page, look + " === 'dark'")
    page.emulate_media(color_scheme="light")
    until(page, look + " === 'light'")


def test_the_look_of_the_chat_page_applies_at_once_and_after_a_reload(page):
    ask(page, "hello")
    open_settings(page, "Chat page")
    page.check("text=Compact spacing")
    page.check("text=Always show message times")
    saved_line(page, "Message times: on")
    look = """() => ({ gap: getComputedStyle(document.documentElement).getPropertyValue('--gap').trim(),
                       time: getComputedStyle(document.querySelector('.msg-row.user .timestamp')).opacity })"""
    back_to_chat(page)
    until(page, f"() => ({look})().time === '1'")
    page.reload()
    assert page.evaluate(look) == {"gap": "12px", "time": "1"}


def test_search_finds_settings_and_single_tools(page):
    open_settings(page)
    page.fill("#settings-find", "wolfram")
    assert page.locator("#settings section:visible h2").all_inner_texts() == ["Tools"]
    assert page.locator(".tool:visible").count() == 1 and page.is_visible(".tool[data-tool=wolfram_alpha] form")
    page.fill("#settings-find", "temperature")
    assert page.locator("#settings h3:visible").all_inner_texts() == ["Reasoning"]
    page.fill("#settings-find", "zebra <b>")
    assert page.inner_text("#settings-nothing") == 'No setting matches "zebra <b>".'
    page.fill("#settings-find", "")
    assert page.locator("#settings section:visible").count() == 7


def test_the_key_is_checked_replaced_only_when_it_works_and_never_shown(page, web_app, monkeypatch):
    def fetch(self):
        if self.config.api_key == "sk-wrong":
            raise DeepSeekAuthError("no", status_code=401)
        return ["deepseek-flash", "deepseek-v4-pro"]

    monkeypatch.setattr(DeepSeekClient, "_fetch_models", fetch)
    monkeypatch.setattr(DeepSeekClient, "account_balance", lambda self: {
        "balance_infos": [{"currency": "USD", "total_balance": "11.02"}]})
    before = web_app.client
    try:
        open_settings(page, "DeepSeek key")
        page.click("text=Check key and balance")
        page.wait_for_selector("text=11.02 USD left on the account.")
        page.click("text=Replace the key")
        page.keyboard.type("sk-wrong")
        page.keyboard.press("Enter")
        page.wait_for_selector("text=The key you had is still in use.")
        assert web_app.client is before
        page.get_by_label("New key").fill("sk-made-up-new")
        page.click("text=Save and check")
        saved_line(page, "The new key is in use.")
        assert web_app.client.config.api_key == "sk-made-up-new"
        assert "sk-made-up-new" not in page.content()
        assert page.evaluate("JSON.stringify({...localStorage}).includes('sk-')") is False
        assert page.errors == []
    finally:
        web_app.client = before


def test_without_the_code_the_page_asks_for_it_once(page, web_app):
    page.evaluate("localStorage.removeItem('ds_local_access')")
    open_settings(page, "DeepSeek key")
    code = page.get_by_label("Access code")
    code.fill("not the code")
    code.press("Enter")
    page.wait_for_selector("text=That is not the code in local-access-code.txt.")
    assert page.locator(".tool form").count() == 0
    code.fill(Path(web_app.LOCAL_ACCESS_DIR, "local-access-code.txt").read_text())
    code.press("Enter")
    page.wait_for_selector("text=Replace the key")
    assert page.locator(".tool form").count() == 4
    page.reload()
    page.wait_for_selector("text=Replace the key")


def test_the_launchers_ticket_leaves_the_address(page):
    assert "#" not in page.url and pref(page, "ds_local_access")


def test_a_visitor_elsewhere_sees_states_but_no_fields(page, web_app, monkeypatch):
    monkeypatch.setattr(web_app, "is_personal", lambda *a: False)
    monkeypatch.setattr(web_app, "looks_local", lambda *a, **k: False)
    open_settings(page, "DeepSeek key")
    page.wait_for_selector("text=in a browser on the computer that runs the app")
    assert page.locator(".tool form, .key button, .key input").count() == 0
    page.click("[aria-label=Reasoning] label:has-text('Low')")  # what is not sensitive still works
    saved_line(page, "Reasoning: Low")


def test_a_tool_is_saved_tested_and_removed(page, web_app, monkeypatch):
    monkeypatch.setattr(WeatherTool, "check_settings", lambda self: None)
    open_settings(page, "Tools")
    page.click(".tool[data-tool=weather] summary")
    weather = page.locator(".tool[data-tool=weather]")
    weather.get_by_text("Save and test").click()
    page.wait_for_selector("text=OpenWeatherMap API key is missing.")
    weather.get_by_label("OpenWeatherMap API key").fill("made-up-key")
    weather.get_by_text("Save and test").click()
    page.wait_for_selector("text=OpenWeatherMap answered just now.")
    assert side(page, "Tools") == "1 of 4 set up"
    assert "made-up-key" in Path(web_app.ENV_FILE).read_text() and "made-up-key" not in page.content()

    weather.get_by_text("Remove", exact=True).click()
    page.click("text=Remove Weather and its saved key? >> xpath=.. >> .danger")
    saved_line(page, "Weather removed.")
    assert "OPENWEATHERMAP" not in Path(web_app.ENV_FILE).read_text()
    assert page.errors == []


def test_email_asks_for_the_password_again_and_sends_only_when_told(page, web_app, monkeypatch):
    from contextlib import nullcontext

    from deepseek_wrapper.tools.email_tool import EmailTool
    monkeypatch.setattr(EmailTool, "_signed_in", lambda self: nullcontext())
    open_settings(page, "Tools")
    page.click(".tool[data-tool=email] summary")
    email = page.locator(".tool[data-tool=email]")
    email.get_by_label("Mail server").fill("smtp.example.com")
    email.get_by_label("User name").fill("ines@example.com")
    email.get_by_label("Password").fill("made-up")
    email.get_by_text("Save and test").click()
    page.wait_for_selector("text=smtp.example.com accepted the sign-in just now.")

    email.get_by_label("Mail server").fill("mail.other.test")
    assert email.get_by_label("Password").get_attribute("placeholder") == "Enter it again for this account"
    email.get_by_text("Save and test").click()
    page.wait_for_selector("text=Enter the email password again.")
    email.get_by_role("switch").click()
    page.wait_for_selector("text=Save your other changes first.")
    assert not email.get_by_role("switch").is_checked()

    email.get_by_label("Mail server").fill("smtp.example.com")
    email.get_by_role("switch").click()
    saved_line(page, "Emails are now sent for real.")
    assert 'EMAIL_DRY_RUN="false"' in Path(web_app.ENV_FILE).read_text()


def test_old_chats_are_deleted_only_after_a_question_that_names_the_number(page, web_app):
    import os
    import time
    ask(page, "an old question")
    [chat] = web_app.saved_chats.ids()
    path = Path(web_app.saved_chats.folder, chat + ".json")
    old = time.time() - 50 * 86400
    os.utime(path, (old, old))

    open_settings(page, "Saved chats")
    choose = page.get_by_label("Delete old chats")
    choose.select_option(label="After a year")
    page.wait_for_selector("text=No chat is that old yet")
    page.click("text=Leave it")
    assert choose.input_value() == "0"
    choose.select_option(label="After 30 days")
    page.wait_for_selector("text=1 chat is that old now and will be deleted at once.")
    assert path.exists() and web_app.load_config()["chat_retention_days"] == 0
    page.click("text=Delete 1 chat and switch on")
    page.wait_for_selector("text=No chats are saved.")
    assert not path.exists() and web_app.load_config()["chat_retention_days"] == 30


def test_reset_puts_settings_back_and_keeps_the_prompts(page, web_app):
    web_app.update_config("max_tokens", 500)
    page.evaluate("""() => { setPref('ds_compact_density', true); setPref('ds_reduced_motion', true);
        setPref('ds_history_window', 100); setPref('ds_system_prompt', 'Be brief.');
        setPref('ds_prompt_presets', [{name: 'Brief', prompt: 'Be brief.'}]); }""")
    open_settings(page, "About")
    page.click("text=Reset settings")
    page.click(".about .sure .danger")
    saved_line(page, "Settings are back to how they came.")
    assert web_app.load_config()["max_tokens"] is None
    assert not pref(page, "ds_compact_density") and not pref(page, "ds_reduced_motion")
    assert pref(page, "ds_history_window") == 50 and side(page, "Prompts") == "Brief"
    page.click("#settings-saved button")
    saved_line(page, "Put back as it was.")
    assert web_app.load_config()["max_tokens"] == 500
    assert pref(page, "ds_compact_density") and pref(page, "ds_history_window") == 100


@pytest.mark.parametrize("saved, used", [
    ({"theme": "dark", "ds_system_prompt": "Answer in rhyme.", "ds_avatar": "T", "ds_extract_answer_only": "true",
      "ds_auto_scroll": "true", "ds_reduced_motion": "true", "ds_history_window": "25"}, "My prompt"),
    ({"theme": "dark", "ds_system_prompt": " Answer in rhyme.\n", "ds_badge": "T", "ds_reduced_motion": "true",
      "ds_history_window": "25",
      "ds_prompt_presets": '[{"name": "Poet", "prompt": "Answer in rhyme."}, {"name": "Poet", "prompt": "b"}, null]'},
     "Poet")])
def test_what_earlier_versions_kept_in_the_browser_still_counts(page, saved, used):
    page.evaluate("saved => { localStorage.clear(); for (const k in saved) localStorage.setItem(k, saved[k]); }", saved)
    page.reload()
    page.wait_for_load_state("networkidle")
    root = page.evaluate("({...document.documentElement.dataset})")
    assert root["theme"] == "dark" and "reducedMotion" in root
    assert pref(page, "ds_history_window") == 25
    # A text that was in use without a name is in the list now, and still in use.
    assert page.input_value("#prompt-picker") == used
    open_settings(page, "Prompts")
    assert side(page, "Prompts") == used and "Answer in rhyme." in section(page, "Prompts").inner_text()
    assert page.errors == []


def test_unsaved_words_in_a_prompt_are_not_lost(page):
    open_settings(page, "Prompts")
    page.click("text=New prompt")
    page.keyboard.type("Half")
    for leave in (lambda: page.click("#settings-rail .back"), lambda: page.keyboard.press("Escape"),
                  lambda: page.evaluate("history.back()")):
        leave()
        page.wait_for_selector("text=Discard your edits to this prompt?")
        page.click("text=Keep editing")
        assert page.is_visible("#settings-view") and page.input_value(".prompt-edit input") == "Half"
    page.evaluate("history.back()")
    page.click(".sure .danger")
    page.wait_for_selector("#user_message")
    assert "#settings" not in page.url


def test_the_browsers_back_button_leads_to_the_chat_and_focus_returns(page):
    page.focus("#settings-btn")
    page.keyboard.press("Enter")
    page.wait_for_selector("#settings section")
    assert page.url.endswith("#settings") and not page.is_visible("#user_message")
    page.go_back()
    page.wait_for_selector("#user_message")
    assert page.evaluate("document.activeElement.id") == "settings-btn"


@pytest.mark.parametrize("width", [320, 390])
def test_on_a_phone_everything_fits_and_the_sections_are_a_drawer(page, width):
    page.set_viewport_size({"width": width, "height": 700})
    page.evaluate("openSettings()")
    page.wait_for_selector("#settings section")
    page.evaluate("document.querySelectorAll('.tool').forEach(t => { t.open = true; })")
    assert page.evaluate("document.documentElement.scrollWidth") == width
    assert page.evaluate("document.getElementById('settings').scrollWidth") <= width
    page.click("#settings-rail-open")
    page.wait_for_selector("#settings-rail .back")
    page.keyboard.press("Escape")
    page.wait_for_selector("#settings-rail .back", state="hidden")
    assert page.evaluate("document.activeElement.id") == "settings-rail-open"
    page.click("#settings-rail-open")
    page.click("#settings-sections button:has-text('Tools')")
    assert page.evaluate("document.activeElement.textContent") == "Tools"
    assert page.errors == []


def test_everything_can_be_reached_with_the_keyboard_and_has_a_name(page):
    open_settings(page)
    page.evaluate("document.querySelectorAll('.tool').forEach(t => { t.open = true; })")
    nameless = page.evaluate("""() => [...document.querySelectorAll('#settings-rail :is(a, button), #settings-view :is(a, button, input, select, textarea, summary)')]
        .filter(e => e.offsetParent && !(e.getAttribute('aria-label') || e.labels?.length || e.textContent.trim()))
        .map(e => e.outerHTML.slice(0, 90))""")
    assert nameless == []
    page.focus("#settings-find")
    reached = set()
    for _ in range(60):
        page.keyboard.press("Tab")
        where = page.evaluate("""() => { const e = document.activeElement, s = e.closest('section');
            const ring = getComputedStyle(e.matches('.choice input') ? e.nextElementSibling : e);
            return [s?.querySelector('h2').textContent, ring.outlineStyle !== 'none' || ring.boxShadow !== 'none', e.outerHTML.slice(0, 80)]; }""")
        if where[0] is None:
            break
        reached.add(where[0])
        assert where[1], "no visible focus: " + where[2]
    assert reached == {"Replies", "Prompts", "Chat page", "DeepSeek key", "Tools", "Saved chats", "About"}


def test_no_words_from_the_old_dialog_are_left():
    static = Path(__file__).parents[1] / "src" / "deepseek_wrapper" / "static"
    for path in static.glob("*.*s"):
        assert not re.search(r"settings-modal|openSettingsModal|ds_badge|ds_avatar", path.read_text(encoding="utf-8")), path.name


def edit_prompt(page, name, text):
    page.click(f"[aria-label='Edit {name}']")
    page.fill(".prompt-edit textarea", text)


def prompts(page):
    return {p["name"]: p["prompt"] for p in pref(page, "ds_prompt_presets")}


def test_undo_restores_an_edited_prompt_that_is_in_use(page):
    open_settings(page, "Prompts")
    page.click("#settings .model-option:has-text('Translator')")
    saved_line(page, "Prompt: Translator")
    before = pref(page, "ds_system_prompt"), prompts(page)
    edit_prompt(page, "Translator", "Only French.")
    page.click("text=Save prompt")
    saved_line(page, "Prompt saved: Translator.")
    assert pref(page, "ds_system_prompt") == "Only French."
    page.click("#settings-saved button")
    saved_line(page, "Put back as it was.")
    assert (pref(page, "ds_system_prompt"), prompts(page)) == before
    assert side(page, "Prompts") == "Translator"


def test_another_tab_is_followed_and_never_costs_written_words(page, live_server):
    open_settings(page, "Prompts")
    edit_prompt(page, "Translator", "My long edit.")
    other = page.context.new_page()
    other.goto(live_server + "/")
    other.evaluate("""() => { setPref('ds_prompt_presets', [{name: 'Renamed', prompt: 'x'}]); setPref('theme', 'dark'); }""")
    until(page, "document.documentElement.dataset.theme === 'dark'")
    assert page.is_checked("[aria-label=Colors] input[value=dark]")
    page.click("text=Save prompt")
    saved_line(page, "Prompt saved: Translator.")
    assert prompts(page) == {"Renamed": "x", "Translator": "My long edit."}
    assert page.errors == []


def test_a_prompt_the_browser_cannot_store_stays_in_the_editor(page):
    open_settings(page, "Prompts")
    page.evaluate("() => { Storage.prototype.setItem = () => { throw new Error('full'); }; }")
    edit_prompt(page, "Translator", "Too much.")
    page.click("text=Save prompt")
    page.wait_for_selector("text=Not saved. This browser could not store it.")
    assert page.input_value(".prompt-edit textarea") == "Too much."


def test_leaving_shows_an_edited_prompt_that_a_search_hides(page):
    open_settings(page, "Prompts")
    edit_prompt(page, "Translator", "Changed.")
    page.click(".prompt-edit >> text=Delete")
    page.fill("#settings-find", "theme")
    page.click("#settings-rail .back")
    page.wait_for_selector("text=Discard your edits to this prompt?")
    assert page.locator(".sure:visible").count() == 1


def test_escape_closes_a_list_and_not_settings(page):
    open_settings(page, "Saved chats")
    page.get_by_label("Delete old chats").click()
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    assert page.is_visible("#settings-view")


def test_the_model_chosen_elsewhere_is_shown(page, web_app):
    open_settings(page)
    back_to_chat(page)
    original = web_app.client.get_default_model()
    try:
        web_app.client.set_default_model("deepseek-v4-pro")
        open_settings(page)
        page.wait_for_selector("[aria-label=Model] input[value=deepseek-v4-pro]:checked")
        until(page, "document.getElementById('model-picker').value === 'deepseek-v4-pro'")
    finally:
        web_app.client.set_default_model(original)


def test_deleting_the_open_chat_is_confirmed_after_the_page_is_loaded_again(page):
    ask(page, "hello")
    open_settings(page, "Saved chats")
    page.click("text=Delete the saved chat")
    with page.expect_navigation():
        page.click(".sure .danger")
    saved_line(page, "All saved chats deleted.")
    until(page, "document.activeElement.textContent === 'Saved chats'")


def test_the_heading_keeps_the_focus_when_the_page_is_slow_to_finish(page):
    """The browser goes to the place that #settings names once more when everything has loaded."""
    held = []
    page.route("**/slow.png", lambda route: held.append(route))
    page.add_init_script("""document.addEventListener('DOMContentLoaded', () => {
        const slow = new Image(); slow.src = '/slow.png'; document.body.append(slow); })""")
    page.goto(page.url.split("#")[0] + "?again=1#settings", wait_until="commit")
    page.wait_for_selector("#settings section")
    until(page, "document.activeElement.textContent === 'Settings'")
    page.evaluate("document.getElementById('settings').focus()")  # as the browser does it, at a moment it chooses
    held[0].abort()
    until(page, "document.readyState === 'complete' && document.activeElement.textContent === 'Settings'")


def test_nothing_is_claimed_while_the_app_does_not_answer(page):
    page.route("**/api/settings", lambda route: route.abort())
    page.evaluate("openSettings()")
    page.wait_for_selector("text=The app did not answer.")
    assert page.locator("#settings section").count() == 0
    page.unroute("**/api/settings")
    page.click("text=Try again")
    page.wait_for_selector("#settings section")
    assert page.text_content("#settings-nothing") == ""


def test_an_undo_that_fails_can_be_tried_again(page, web_app):
    away = []
    page.route("**/api/set-config", lambda route: route.abort() if away else route.continue_())
    open_settings(page)
    page.click("[aria-label=Reasoning] label:has-text('Low')")
    saved_line(page, "Reasoning: Low")
    away.append(True)
    page.click("#settings-saved button")
    saved_line(page, "Not put back")
    away.clear()
    page.click("#settings-saved button")
    saved_line(page, "Put back as it was.")
    assert web_app.load_config()["reasoning"] == "high"


def test_focus_on_a_phone_goes_into_the_drawer_and_back(page):
    page.set_viewport_size({"width": 390, "height": 844})
    page.click("#sidebar-open")
    assert page.evaluate("document.activeElement.id") == "sidebar-close"
    page.click("#settings-btn")
    page.wait_for_selector("#settings section")
    page.click("#settings-rail-open")
    assert page.evaluate("!!document.activeElement.closest('#settings-rail')")
    page.click("#settings-rail .back")
    page.wait_for_selector("#user_message")
    assert page.evaluate("document.activeElement.id") == "sidebar-open"


@pytest.mark.parametrize("words, section_name", [
    ("dark mode", "Chat page"), ("delete chats", "Saved chats"), ("keyboard shortcuts", "About"), ("calculator", "Tools"),
    ("export", "About"), ("reset", "About"), ("chat history", "Saved chats"), ("max tokens", "Replies")])
def test_ordinary_words_find_the_setting(page, words, section_name):
    open_settings(page)
    page.fill("#settings-find", words)
    assert page.locator("#settings h2:visible").all_inner_texts() == [section_name]


def test_a_long_prompt_name_does_not_widen_the_chat_page(page):
    page.set_viewport_size({"width": 810, "height": 700})
    page.evaluate("n => { setPref('ds_prompt_presets', [{name: n, prompt: 'x'}]); setPref('ds_system_prompt', 'x'); settingsChanged(); }", "W" * 60)
    assert page.evaluate("document.documentElement.scrollWidth") == 810
    picker, send = (page.locator(s).bounding_box() for s in ("#prompt-picker", "#send-btn"))
    assert picker["x"] + picker["width"] <= send["x"]


def test_a_reply_cannot_run_anything_in_the_page(page, web_app, monkeypatch):
    from test_safe_rendering import FENCE_ATTACKS

    async def attack(messages, **kwargs):
        yield {"type": "content", "text": "\n\n".join(FENCE_ATTACKS) + "\n\nEnd"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", attack)
    ask(page, "hello")
    page.wait_for_selector(".msg-row.assistant >> text=End")
    page.reload()
    page.wait_for_selector(".msg-row.assistant >> text=End")
    page.wait_for_timeout(300)
    assert page.evaluate("window.hacked") is None
    # Even markup that got past the filters could not run a script.
    page.evaluate("""() => { const d = document.createElement('div'); document.body.append(d);
        d.innerHTML = '<img src="/missing.png" onerror="window.hacked = 1">'; }""")
    page.wait_for_timeout(300)
    assert page.evaluate("window.hacked") is None
