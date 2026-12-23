"""The page that asks for the access code, in a real browser."""
import http.server
import threading

import pytest
from browser import ask, launch, sync_api, until

from deepseek_wrapper.local_access import LocalAccess


@pytest.fixture
def chromium():
    with sync_api.sync_playwright() as p:
        browser = launch(p)
        yield browser
        browser.close()


def tab(context):
    pg = context.new_page()
    pg.set_default_timeout(10000)
    return pg


def enter_code(pg, web_app):
    pg.wait_for_selector("#code")
    pg.fill("#code", web_app.local_access.code(web_app.LOCAL_ACCESS_DIR))
    pg.keyboard.press("Enter")
    pg.wait_for_selector("#user_message")


def test_the_launchers_link_opens_the_chat_in_one_go(chromium, opened, live_server):
    context = chromium.new_context()
    pg = tab(context)
    asked = []
    pg.on("domcontentloaded", lambda page: asked.append(page.is_visible("#code")))
    pg.goto(opened())
    pg.wait_for_selector("#user_message")
    assert not any(asked) and pg.url == live_server + "/"
    # A second start of the launcher, while the first tab is open.
    second = tab(context)
    second.goto(opened())
    second.wait_for_selector("#user_message")


def test_opened_by_hand_it_asks_once_in_each_browser(chromium, live_server, web_app):
    one = chromium.new_context()
    pg = tab(one)
    pg.goto(live_server + "/")
    pg.wait_for_selector("#code")
    assert "local-access-code.txt" in pg.inner_text("main") and pg.evaluate("document.activeElement.id") == "code"
    pg.click("button.main")
    assert pg.inner_text("#code-error") == "Paste the code first."
    pg.fill("#code", "wrong")
    pg.click("button.main")
    until(pg, "() => document.getElementById('code-error').textContent.includes('not the code')")
    enter_code(pg, web_app)
    ask(pg, "hello")
    address = pg.url
    assert "/c/" in address

    again = tab(one)
    again.goto(address)
    again.wait_for_selector("#user_message")
    assert "hello" in again.inner_text("#chat-history")

    other = tab(chromium.new_context())
    other.goto(address)
    other.wait_for_selector("#code")
    assert "hello" not in other.content()
    enter_code(other, web_app)
    assert other.url == address and "hello" in other.inner_text("#chat-history")


def test_a_closed_browser_is_not_asked_again_while_the_app_runs(chromium, live_server, web_app):
    context = chromium.new_context()
    pg = tab(context)
    pg.goto(live_server + "/")
    enter_code(pg, web_app)
    context.clear_cookies()  # what closing the browser does to this cookie
    pg.goto(live_server + "/")
    pg.wait_for_selector("#user_message")


def test_a_link_on_another_site_opens_the_chat_but_shows_that_site_nothing(chromium, live_server, web_app):
    """Another program on this computer counts as the same site for cookies, so this is the harder case."""
    class Other(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(f'<a href="{live_server}/">chat</a><img src="{live_server}/">'.encode())

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Other)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        pg = tab(chromium.new_context())
        pg.goto(live_server + "/")
        enter_code(pg, web_app)
        pg.goto(f"http://127.0.0.1:{server.server_port}/")
        statuses = []
        pg.on("response", lambda r: statuses.append(r.status) if r.url.endswith("/api/conversations") else None)
        pg.evaluate("url => fetch(url + '/api/conversations', { mode: 'no-cors', credentials: 'include' })", live_server)
        assert statuses == [403]
        pg.click("a")
        pg.wait_for_selector("#user_message")
        pg.reload()
        pg.wait_for_selector("#user_message")
    finally:
        server.shutdown()


def test_after_a_restart_an_open_page_asks_and_keeps_the_message(chromium, opened, web_app, monkeypatch):
    pg = tab(chromium.new_context())
    pg.goto(opened())
    pg.wait_for_selector("#user_message")
    ask(pg, "before")
    address = pg.url
    monkeypatch.setattr(web_app, "local_access", LocalAccess())
    monkeypatch.setattr(web_app, "conversations", web_app.ConversationStore())
    pg.fill("#user_message", "written during the restart")
    pg.click("#send-btn")
    enter_code(pg, web_app)
    assert pg.url == address and "before" in pg.inner_text("#chat-history")
    assert pg.input_value("#user_message") == "written during the restart"
    ask(pg, "written during the restart")


@pytest.mark.parametrize("saving", ["true", "false"])
def test_the_page_loads_once_when_save_chats_is_set(chromium, opened, monkeypatch, saving):
    monkeypatch.setenv("SAVE_CHATS", saving)
    pg = tab(chromium.new_context())
    loads = []
    pg.on("domcontentloaded", lambda page: loads.append(page.url))
    pg.goto(opened())
    pg.wait_for_selector("#user_message")
    pg.wait_for_load_state("networkidle")
    pg.wait_for_timeout(1000)
    assert len(loads) == 2  # the page that uses the ticket, then the chat


def test_the_code_never_leads_to_another_site(chromium, live_server, web_app):
    pg = tab(chromium.new_context())
    pg.goto(live_server + "//other.example/x")
    pg.wait_for_selector("#code")
    pg.fill("#code", web_app.local_access.code(web_app.LOCAL_ACCESS_DIR))
    with pg.expect_navigation():
        pg.keyboard.press("Enter")
    assert pg.url.startswith(live_server + "/")


def test_a_browser_that_keeps_no_cookies_is_told_so(chromium, live_server, web_app):
    pg = tab(chromium.new_context())
    pg.route("**/api/local-access", lambda route: route.fulfill(
        json={"success": True, "pass": web_app.local_access.browser_pass(web_app.LOCAL_ACCESS_DIR)}))
    pg.goto(live_server + "/")
    pg.fill("#code", web_app.local_access.code(web_app.LOCAL_ACCESS_DIR))
    pg.click("button.main")
    until(pg, "() => document.getElementById('code-error').textContent.includes('cookies')")
