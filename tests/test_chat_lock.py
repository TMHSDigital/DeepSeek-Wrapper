"""An app of somebody's own opens nothing, chats least of all, before the browser has shown the access code."""
import json
import os
import re

import pytest
from fastapi.testclient import TestClient

from deepseek_wrapper.local_access import CODE_FILE, LocalAccess

CHAT, NEW = "a" * 32, "b" * 32
PICTURE = "c" * 32 + ".png"
PRIVATE = "The private question"
PAGE = {"Accept": "text/html,application/xhtml+xml"}
OPEN = {"/static", "/api/local-access", "/healthz"}


@pytest.fixture
def app(web_app, monkeypatch):
    """An app with one saved chat from before, written by an earlier version, and a picture in it."""
    async def reply(messages, **kwargs):
        web_app.asked.append(messages[-1]["content"])
        yield {"type": "content", "text": "answer"}

    monkeypatch.setattr(web_app, "asked", [], raising=False)
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    folder = web_app.saved_chats.folder
    os.makedirs(folder)
    messages = [{"role": "user", "content": PRIVATE, "timestamp": "2026-01-02T03:04:05+00:00"},
                {"role": "assistant", "content": "The **old** answer", "timestamp": "2026-01-02T03:04:09+00:00"},
                {"role": "user", "content": "", "timestamp": "2026-01-02T03:05:00+00:00",
                 "file": {"filename": "plan.png", "stored_name": PICTURE, "content_type": "image/png"}}]
    with open(os.path.join(folder, CHAT + ".json"), "w", encoding="utf-8") as f:
        json.dump({"version": 1, "id": CHAT, "title": PRIVATE, "updated": "2026-01-02T03:05:00+00:00",
                   "messages": messages}, f)
    with open(os.path.join(web_app.UPLOAD_DIR, PICTURE), "wb") as f:
        f.write(b"private picture")
    monkeypatch.setattr(web_app.app.router.routes[[r.path for r in web_app.app.router.routes].index("/uploads")].app,
                        "all_directories", [web_app.UPLOAD_DIR])
    return web_app


def browser(app, address="127.0.0.1", base="http://127.0.0.1:8010", **headers):
    """A browser on this computer that has shown nothing yet."""
    sent = {"Origin": base, **{name.replace("_", "-"): value for name, value in headers.items()}}
    return TestClient(app.app, base_url=base, client=(address, 50000), follow_redirects=False,
                      headers={k: v for k, v in sent.items() if v is not None})


def show_code(app, client):
    code = app.local_access.code(app.LOCAL_ACCESS_DIR)
    assert client.post("/api/local-access", json={"code": code}).status_code == 200
    return client


def ways_in(app):
    """Every route of the app that is not open to all, with a path that would work."""
    for route in app.app.routes:
        if route.path in OPEN:
            continue
        path = route.path.replace("{chat_id}", CHAT).replace("{kind}", "weather").replace("{tool}", "weather")
        path = re.sub(r"\{\w+\}", "weather", path)
        if path == "/uploads":
            path += "/" + PICTURE
        for method in getattr(route, "methods", None) or {"GET"}:
            for query in ("", f"?chat={CHAT}", f"?chat={NEW}&new=1"):
                yield method, path + query


def stays_shut(app, client, needs=None):
    before = open(os.path.join(app.saved_chats.folder, CHAT + ".json"), encoding="utf-8").read()
    config = app.load_config()
    tried = set()
    for method, path in ways_in(app):
        for extra in ({}, PAGE):
            resp = client.request(method, path, headers=extra)
            assert resp.status_code == 403, (method, path, resp.status_code)
            assert not any(w in resp.text for w in (PRIVATE, "old</strong>", "**old**", "private picture", CHAT, PICTURE)), (method, path)
            if needs and method != "HEAD" and not extra:
                assert resp.json()["needs"] == needs, (method, path)
        tried.add(path.split("?")[0])
    assert {"/", f"/c/{CHAT}", "/chat", "/chat/stream", "/upload", "/reset", f"/uploads/{PICTURE}", "/api/import",
            "/api/export", "/api/conversations", f"/api/conversations/{CHAT}", "/api/set-config", "/api/set-model",
            "/api/models", "/openapi.json"} <= tried
    assert client.post(f"/chat/stream?chat={CHAT}", json={"user_message": "spend"}).status_code == 403
    assert client.post("/chat", data={"user_message": "spend"}).status_code == 403
    assert client.post("/api/import", json=[{"role": "user", "content": "x"}]).status_code == 403
    assert client.post("/upload", files={"file": ("a.txt", b"x", "text/plain")}).status_code == 403
    assert client.get("/healthz?deep=1").status_code == 403
    assert app.asked == [] and os.listdir(app.UPLOAD_DIR) == [PICTURE] and app.saved_chats.ids() == [CHAT]
    assert open(os.path.join(app.saved_chats.folder, CHAT + ".json"), encoding="utf-8").read() == before
    assert app.load_config() == config


def test_without_the_code_every_route_stays_shut(app):
    stays_shut(app, browser(app), needs="code")


def test_what_stays_open_shows_nothing_private(app):
    client = browser(app)
    assert set(client.get("/healthz").json()) == {"status", "version", "api_key_set"}
    assert client.get("/static/locked.js").status_code == 200
    for path in (f"/static/../uploads/{PICTURE}", f"/static/%2e%2e/uploads/{PICTURE}", f"//uploads/{PICTURE}",
                 f"/static/..%2f..%2fsaved_chats/{CHAT}.json", f"/healthz/../c/{CHAT}", "/api/local-access/"):
        assert PRIVATE not in client.get(path).text and "private picture" not in client.get(path).text, path


def test_the_page_says_where_the_code_is(app):
    page = browser(app).get(f"/c/{CHAT}", headers=PAGE)
    assert page.status_code == 403 and page.headers["cache-control"] == "no-store"
    assert CODE_FILE in page.text and "in the folder the app was started in" in page.text
    assert "script-src 'self'" in page.headers["content-security-policy"]
    folder, code = app.LOCAL_ACCESS_DIR, app.local_access.code(app.LOCAL_ACCESS_DIR)
    assert folder not in page.text and code not in page.text  # a visitor through a tunnel reads this page too


def test_the_code_opens_everything_for_that_browser_only(app):
    mine, other = show_code(app, browser(app)), browser(app)

    page = mine.get(f"/c/{CHAT}", headers=PAGE).text
    assert PRIVATE in page and "<strong>old</strong>" in page and f"/uploads/{PICTURE}" in page
    assert mine.get(f"/uploads/{PICTURE}").content == b"private picture"
    assert [c["id"] for c in mine.get("/api/conversations").json()["conversations"]] == [CHAT]
    assert PRIVATE in mine.get(f"/api/export?chat={CHAT}&format=json").text
    assert '"complete"' in mine.post(f"/chat/stream?chat={CHAT}", json={"user_message": "go on"}).text
    assert app.asked == ["go on"] and len(app.saved_chats.load(CHAT)) == 5
    app.asked.clear()

    stays_shut(app, other, needs="code")
    assert mine.delete(f"/api/conversations/{CHAT}").status_code == 200


def test_the_cookie_is_kept_from_scripts_and_other_sites_and_changes_no_key(app):
    client = browser(app)
    code = app.local_access.code(app.LOCAL_ACCESS_DIR)
    answer = client.post("/api/local-access", json={"code": code})
    [cookie] = [c for c in answer.headers.get_list("set-cookie") if c.startswith("ds_chats_8010=")]
    assert "HttpOnly" in cookie and "samesite=strict" in cookie.lower() and "max-age" not in cookie.lower()
    value = cookie.split("=", 1)[1].split(";")[0]
    assert value != answer.json()["pass"] and code not in cookie

    # The cookie opens the chats. Keys need the pass, which only this app's own page can send.
    assert client.get("/api/settings").json()["needs"] == "code"
    assert client.post("/api/deepseek-key", json={"api_key": "sk-new"}).status_code == 403
    assert client.post("/api/local-access", json={"pass": value}).status_code == 403
    assert client.get("/api/settings", headers={"X-Local-Access": value}).json()["needs"] == "code"


def test_an_earlier_pass_brings_the_cookie_back(app):
    given = app.local_access.browser_pass(app.LOCAL_ACCESS_DIR)
    client = browser(app)
    assert client.post("/api/local-access", json={"pass": given}).json()["pass"] == given
    assert PRIVATE in client.get(f"/c/{CHAT}").text
    for wrong in ("x" * 64, "", None, 5, LocalAccess().browser_pass(app.LOCAL_ACCESS_DIR)):
        assert browser(app).post("/api/local-access", json={"pass": wrong}).status_code == 403


def test_a_restart_or_a_new_code_shuts_it_again(app, monkeypatch):
    client = show_code(app, browser(app))
    monkeypatch.setattr(app, "local_access", LocalAccess())
    stays_shut(app, client, needs="code")
    show_code(app, client)
    assert client.get("/api/conversations").status_code == 200
    os.remove(os.path.join(app.LOCAL_ACCESS_DIR, CODE_FILE))
    stays_shut(app, client, needs="code")


@pytest.mark.parametrize("header", ["X-Forwarded-For", "X-Real-IP", "Forwarded", "Via", "CF-Connecting-IP", "X-Forwarded-Host"])
def test_a_proxy_is_refused_even_with_a_stolen_cookie_and_pass(app, header):
    client = show_code(app, browser(app))
    client.headers[header] = "127.0.0.1"
    client.headers["X-Local-Access"] = app.local_access.browser_pass(app.LOCAL_ACCESS_DIR)
    stays_shut(app, client, needs="elsewhere")


@pytest.mark.parametrize("address", ["203.0.113.9", "10.0.0.5", "", "unknown"])
def test_an_address_from_a_proxys_header_does_not_turn_the_lock_off(app, address):
    # uvicorn puts the address from X-Forwarded-For in place of the proxy's own.
    client = browser(app, address)
    client.headers["X-Local-Access"] = app.local_access.browser_pass(app.LOCAL_ACCESS_DIR)
    stays_shut(app, client, needs="elsewhere")


def test_uvicorn_really_leaves_the_address_the_app_was_reached_at(app):
    import asyncio

    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    seen = {}

    async def inner(scope, receive, send):
        seen.update(scope)

    scope = {"type": "http", "client": ("127.0.0.1", 5), "server": ("127.0.0.1", 8010), "scheme": "http",
             "headers": [(b"x-forwarded-for", b"203.0.113.9"), (b"x-forwarded-host", b"other.example")]}
    asyncio.run(ProxyHeadersMiddleware(inner, trusted_hosts="127.0.0.1")(scope, None, None))
    assert seen["client"][0] == "203.0.113.9" and seen["server"] == ("127.0.0.1", 8010)


@pytest.mark.parametrize("headers", [
    {"Sec_Fetch_Site": "cross-site"}, {"Sec_Fetch_Site": "same-site"},  # same-site: another port on this computer
    {"Origin": "http://127.0.0.1:3000"}, {"Origin": "https://other.example"}, {"Origin": "null"}])
def test_other_sites_in_the_same_browser_are_refused(app, headers):
    client = show_code(app, browser(app))
    client.headers.update({name.replace("_", "-"): value for name, value in headers.items()})
    stays_shut(app, client)


@pytest.mark.parametrize("host", ["localhost.other.example", "127.0.0.1.other.example", "user@127.0.0.1", "0.0.0.0"])
def test_a_faked_host_is_refused(app, host):
    client = show_code(app, browser(app))
    cookie = dict(client.cookies)
    faked = browser(app, Host=host, Origin="http://" + host)
    faked.headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookie.items())
    for path in ("/", f"/c/{CHAT}", "/api/conversations", f"/uploads/{PICTURE}"):
        assert faked.get(path).status_code in (400, 403), path


def test_a_typed_address_works_once_the_code_was_shown(app):
    client = show_code(app, browser(app))
    client.headers.pop("Origin")
    client.headers["Sec-Fetch-Site"] = "none"
    assert PRIVATE in client.get(f"/c/{CHAT}").text
    assert client.post("/reset").status_code == 403


def test_forcing_saving_on_does_not_open_the_lock(app, monkeypatch):
    monkeypatch.setenv("SAVE_CHATS", "true")
    stays_shut(app, browser(app), needs="code")
    stays_shut(app, browser(app, "203.0.113.9"), needs="elsewhere")


def test_in_a_container_visitors_chat_but_never_reach_the_owners_chats(app):
    """The app cannot tell visitors of a container apart, so it has no lock there, and no saved chats either."""
    owner = show_code(app, browser(app))
    owner.get(f"/c/{CHAT}")  # in memory now
    guest = browser(app, "172.17.0.1", "http://localhost:8000")
    assert '"complete"' in guest.post("/chat/stream", json={"user_message": "guest"}).text
    assert guest.get("/api/conversations").json()["available"] is False
    # Even knowing the ids does not help.
    for query in (f"?chat={CHAT}", f"?chat={CHAT}&new=1"):
        assert guest.get("/api/export" + query + "&format=json").status_code == 404
        assert guest.post("/chat/stream" + query, json={"user_message": "x"}).status_code == 404
        assert guest.post("/upload" + query, files={"file": ("a.txt", b"x", "text/plain")}).status_code == 404
    assert PRIVATE not in guest.get(f"/c/{CHAT}", follow_redirects=True).text
    assert guest.get(f"/uploads/{PICTURE}").status_code == 404
    guest.post(f"/reset?chat={CHAT}")
    assert len(app.saved_chats.load(CHAT)) == 3
    # Their own files work.
    url = guest.post("/upload", files={"file": ("a.txt", b"mine", "text/plain")}).json()["url"]
    assert guest.get(url).content == b"mine"


@pytest.fixture
def guest(app):
    return browser(app, "172.17.0.1", "http://localhost:8000")


def test_naming_a_file_in_an_import_is_no_way_to_get_it(app, guest):
    named = [{"role": "user", "content": "", "file": {"filename": "x.png", "stored_name": PICTURE, "content_type": ""}}]
    assert guest.post("/api/import", json=named).json()["missing_files"] == 1
    assert guest.get(f"/uploads/{PICTURE}").status_code == 404
    guest.post("/reset")
    assert os.listdir(app.UPLOAD_DIR) == [PICTURE]


def test_a_file_stays_while_another_chat_shows_it(app):
    owner = show_code(app, browser(app))
    exported = owner.get(f"/api/export?chat={CHAT}&format=json").json()
    copies = []
    for _ in range(2):
        assert owner.post(f"/api/import?chat={CHAT}", json=exported).json()["missing_files"] == 0
        copies.append(next(i for i in app.saved_chats.ids() if i not in [CHAT, *copies]))
    app.conversations.forget(copies[1])
    for chat in (CHAT, copies[0]):
        owner.delete(f"/api/conversations/{chat}")
        assert os.listdir(app.UPLOAD_DIR) == [PICTURE]
    owner.delete(f"/api/conversations/{copies[1]}")
    assert os.listdir(app.UPLOAD_DIR) == []


def test_a_chat_the_owner_goes_on_with_is_private_from_then_on(app, guest, monkeypatch):
    owner, late = show_code(app, browser(app)), []

    async def slow(messages, **kwargs):
        if messages[-1]["content"] == "guest":
            late.append(owner.post(f"/chat/stream?chat={NEW}", json={"user_message": "from the owner"}).status_code)
        yield {"type": "content", "text": "late answer"}

    monkeypatch.setattr(app.client, "async_chat_completion_stream_events", slow)
    guest.post(f"/chat/stream?chat={NEW}&new=1", json={"user_message": "guest"})
    assert late == [200]
    assert guest.get(f"/api/export?chat={NEW}&format=json").status_code == 404
    assert "from the owner" in owner.get(f"/api/export?chat={NEW}&format=json").text


@pytest.mark.parametrize("path", ["%5C%5C127.0.0.1%5Cshare%5Cx.png", "%5C%5C127.0.0.1/share/x.png", "%00", "C:/x", "C:x",
                                  "%5Cx", "..%5Cweb.py", "%2e%2e/web.py", ""])
def test_static_files_are_found_by_plain_names_only(app, monkeypatch, path):
    """Merely looking for a path like the first would make Windows contact the computer it names."""
    monkeypatch.setattr("starlette.staticfiles.StaticFiles.lookup_path", lambda *a: pytest.fail("looked for it"))
    assert browser(app).get("/static/" + path).status_code == 404


@pytest.mark.parametrize("hosts", ["Localhost", "LOCALHOST, 127.0.0.1"])
def test_capital_letters_in_allowed_hosts_do_not_turn_the_lock_off(app, monkeypatch, hosts):
    monkeypatch.setenv("ALLOWED_HOSTS", hosts)
    assert browser(app).get("/api/conversations").json()["needs"] == "code"


def test_behind_a_unix_socket_the_lock_stays_on():
    from starlette.requests import Request

    from deepseek_wrapper.local_access import is_personal
    request = Request({"type": "http", "headers": [], "client": ("203.0.113.9", 0), "server": None})
    assert is_personal(request, ["localhost"])


def test_the_private_code_is_never_logged(app, caplog):
    client = show_code(app, browser(app))
    client.get(f"/c/{CHAT}")
    browser(app).get("/")
    access, folder = app.local_access, app.LOCAL_ACCESS_DIR
    for private in (access.code(folder), access.browser_pass(folder), access.chat_cookie(folder), PRIVATE):
        assert private not in "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
