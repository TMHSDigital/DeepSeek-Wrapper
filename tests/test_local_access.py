"""Keys, passwords, real email and automatic deletion can only be changed at the computer that runs the app."""
import logging
import os

import pytest
from fastapi.testclient import TestClient

from deepseek_wrapper import local_access
from deepseek_wrapper.local_access import CODE_FILE, LocalAccess, is_local_host, is_loopback, page_address

SENSITIVE = [
    ("POST", "/save_api_keys", {"OPENWEATHERMAP_API_KEY": "new"}),
    ("POST", "/api/save-api-keys", {"OPENWEATHERMAP_API_KEY": "new"}),
    ("POST", "/api/tools/weather", {"OPENWEATHERMAP_API_KEY": "new"}),
    ("POST", "/api/tools/weather/test", {}),
    ("DELETE", "/api/tools/weather", None),
    ("POST", "/api/email-sending", {"on": True}),
    ("POST", "/api/deepseek-key", {"api_key": "sk-new"}),
    ("POST", "/api/deepseek-key/check", {}),
    ("GET", "/api/chat-retention?days=30", None),
    ("POST", "/api/chat-retention", {"days": 30, "would_delete": 0}),
]


@pytest.fixture
def untouched(web_app, monkeypatch):
    """Fails the test if a refused request asked any service, or changed a file or setting."""
    def asked(*args, **kwargs):
        raise AssertionError("a refused request reached a service")

    monkeypatch.setenv("OPENWEATHERMAP_API_KEY", "old")
    monkeypatch.setattr("requests.get", asked)
    monkeypatch.setattr(web_app, "ask_about_key", asked)
    before = web_app.client
    yield web_app
    assert os.environ["OPENWEATHERMAP_API_KEY"] == "old"
    assert web_app.client is before
    assert not os.path.exists(web_app.ENV_FILE)
    assert web_app.load_config()["chat_retention_days"] == 0


def visitor(web_app, address="127.0.0.1", base="http://localhost", code=True, **headers):
    sent = {"Origin": base}
    if code:
        sent["X-Local-Access"] = web_app.local_access.browser_pass(web_app.LOCAL_ACCESS_DIR)
    sent.update({name.replace("_", "-"): value for name, value in headers.items()})
    return TestClient(web_app.app, base_url=base, client=(address, 50000),
                      headers={k: v for k, v in sent.items() if v is not None})


def refuses_everything(client, needs=None):
    for method, path, body in SENSITIVE:
        resp = client.request(method, path, json=body)
        assert resp.status_code in ((403,) if needs else (400, 403)), (method, path, resp.status_code)
        if needs:
            assert resp.json()["needs"] == needs, (method, path)


@pytest.mark.parametrize("address", ["192.168.1.20", "172.17.0.1", "10.0.0.5", "2001:db8::1", "testclient", ""])
def test_other_computers_and_containers_are_refused_even_with_the_code(untouched, address):
    # 172.17.0.1 is what the app sees in Docker, whoever is asking.
    refuses_everything(visitor(untouched, address), needs="elsewhere")


@pytest.mark.parametrize("header", [
    "X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "Forwarded", "Via", "X-Real-IP", "CF-Connecting-IP",
    "Tailscale-User-Login", "True-Client-IP", "x-original-forwarded-for"])
def test_a_proxy_that_names_itself_is_refused_even_with_a_local_address(untouched, header):
    refuses_everything(visitor(untouched, **{header: "127.0.0.1"}), needs="elsewhere")


def test_a_silent_proxy_looks_local_but_does_not_have_the_code(untouched):
    refuses_everything(visitor(untouched, code=False), needs="code")
    code = untouched.local_access.code(untouched.LOCAL_ACCESS_DIR)
    earlier = LocalAccess().browser_pass(untouched.LOCAL_ACCESS_DIR)  # from another run of the app
    for wrong in ("x" * 64, code, earlier):
        refuses_everything(visitor(untouched, code=False, X_Local_Access=wrong), needs="code")


@pytest.mark.parametrize("headers", [
    {"Origin": "https://other.example"}, {"Origin": "http://localhost:3000"}, {"Origin": "null"},
    {"Origin": "http://127.0.0.1"}, {"Sec_Fetch_Site": "cross-site"}, {"Sec_Fetch_Site": "same-site"},
    {"Sec_Fetch_Site": "none"}])
def test_other_websites_in_the_same_browser_are_refused(untouched, headers):
    refuses_everything(visitor(untouched, **headers))


def test_a_change_without_an_origin_is_refused(untouched):
    client = visitor(untouched, Origin=None)
    for method, path, body in SENSITIVE:
        if method != "GET":
            assert client.request(method, path, json=body).status_code == 403, path


@pytest.mark.parametrize("host", ["other.example", "localhost.other.example", "127.0.0.1.other.example",
                                  "user@localhost", "localhost:80:80", "192.168.1.20", "0.0.0.0"])
def test_a_faked_host_is_refused(untouched, host):
    refuses_everything(visitor(untouched, Host=host, Origin="http://" + host))


def test_an_app_that_other_names_may_reach_refuses(untouched, monkeypatch):
    monkeypatch.setenv("ALLOWED_HOSTS", "localhost,chat.example")
    refuses_everything(visitor(untouched), needs="elsewhere")


def test_the_code_file_is_there_when_the_page_asks_for_it(web_app):
    path = os.path.join(web_app.LOCAL_ACCESS_DIR, CODE_FILE)
    assert visitor(web_app, "10.0.0.5", code=False).get("/api/settings").json()["needs"] == "elsewhere"
    assert not os.path.exists(path)
    assert visitor(web_app, code=False).get("/api/settings").json()["needs"] == "code"
    assert os.path.exists(path)


def test_the_right_visitor_is_let_in(web_app, local_client):
    assert local_client.get("/api/chat-retention?days=30").status_code == 200


@pytest.mark.parametrize("host, local", [
    ("localhost", True), ("localhost:8010", True), ("127.0.0.1:8010", True), ("[::1]:8010", True), ("", False),
    ("localhost:", True), ("localhost:x", False), ("localhost/", False), ("a@localhost", False), ("[::1", False)])
def test_local_hosts(host, local):
    assert is_local_host(host) is local


def test_loopback_addresses():
    assert all(is_loopback(a) for a in ("127.0.0.1", "127.0.0.2", "::1", "::ffff:127.0.0.1"))
    assert not any(is_loopback(a) for a in ("", None, "localhost", "::ffff:10.0.0.1", "0.0.0.0", "1.1.1.1"))


def test_settings_tells_visitors_elsewhere_only_the_states(web_app, monkeypatch):
    monkeypatch.setenv("EMAIL_USERNAME", "ines@example.com")
    monkeypatch.setenv("EMAIL_PASSWORD", "made-up-password")
    monkeypatch.setenv("SEARCH_ENGINE_ID", "my-engine")
    for client in (visitor(web_app, "10.0.0.5"), visitor(web_app, code=False)):
        for path in ("/api/settings", "/api/key-status", "/api/config", "/api/tool-status", "/api/models", "/healthz"):
            text = client.get(path).text
            for private in ("ines@example.com", "made-up-password", "my-engine", "test-key", CODE_FILE[:-4] + "-"):
                assert private not in text, path
    # Without the code there is nothing at all. In a container, which has no lock, there are the states.
    assert visitor(web_app, code=False).get("/api/settings").status_code == 403
    body = visitor(web_app, "10.0.0.5").get("/api/settings").json()
    assert set(body["tools"]["email"]) == {"state", "sending"} and set(body["key"]) == {"state"}


def test_the_code_file(tmp_path):
    access, path = LocalAccess(), tmp_path / CODE_FILE
    code = access.code(str(tmp_path))
    assert len(code) >= 32 and path.read_text().strip() == code
    if os.name != "nt":
        assert path.stat().st_mode & 0o077 == 0
    assert LocalAccess().code(str(tmp_path)) == code  # the same after a restart
    assert access.is_code(str(tmp_path), code)
    assert not any(access.is_code(str(tmp_path), wrong) for wrong in ("", None, 5, code[:-1], code + "x", "é" * 32))

    path.unlink()  # taking the file away takes back every access given with it
    assert not access.is_code(str(tmp_path), code)
    path.write_text("")
    assert len(access.code(str(tmp_path))) >= 32  # an emptied file never means "no code needed"


def test_nobody_gets_in_when_the_code_cannot_be_kept(tmp_path):
    missing = str(tmp_path / "missing")
    assert LocalAccess().code(missing) is None
    assert not LocalAccess().is_code(missing, "x" * 32)


def test_a_pass_ends_with_the_app_or_the_file(tmp_path):
    folder, access = str(tmp_path), LocalAccess()
    given = access.browser_pass(folder)
    assert access.is_pass(folder, given) and access.code(folder) not in given
    assert not any(access.is_pass(folder, wrong) for wrong in ("", None, 5, given[:-1], "\u00e9" * 64, access.code(folder)))
    assert not LocalAccess().is_pass(folder, given)
    (tmp_path / CODE_FILE).unlink()
    assert not access.is_pass(folder, given)


def test_a_ticket_works_once_on_one_port_and_not_for_long(tmp_path, monkeypatch):
    folder, access = str(tmp_path), LocalAccess()
    before = access.ticket(folder, 8010)
    ticket = LocalAccess().ticket(folder, 8010)  # made by the launcher, another program
    assert access.code(folder) not in ticket
    end, once, signed = ticket.split(".")
    assert not access.use_ticket(folder, 8010, ticket, "::1")
    for wrong in ("other", None, ["x"], ticket + "0", f"{int(end) + 9}.{once}.{signed}", f"{end}.{once}.{'0' * 64}"):
        assert not access.use_ticket(folder, 8010, wrong)
    assert not access.use_ticket(folder, 8011, ticket)
    assert access.use_ticket(folder, 8010, ticket)
    assert not access.use_ticket(folder, 8010, ticket)
    local_access.time.sleep(0.01)
    assert not LocalAccess().use_ticket(folder, 8010, before)  # the app was started again
    (tmp_path / "other").mkdir()
    assert not access.use_ticket(folder, 8010, LocalAccess().ticket(str(tmp_path / "other"), 8010))
    late, now = access.ticket(folder, 8010), local_access.time.time()
    monkeypatch.setattr(local_access.time, "time", lambda: now + local_access.TICKET_SECONDS + 2)
    assert not access.use_ticket(folder, 8010, late)


def test_programs_that_make_the_code_at_once_agree_on_it(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    for i in range(20):
        folder = tmp_path / str(i)
        folder.mkdir()
        with ThreadPoolExecutor(8) as pool:
            codes = set(pool.map(lambda _: LocalAccess().code(str(folder)), range(8)))
        assert len(codes) == 1 and None not in codes
    (tmp_path / CODE_FILE).write_text("")
    assert LocalAccess().code(str(tmp_path))


def test_the_door_takes_no_nonsense(web_app):
    here = visitor(web_app, code=False)
    send = {"Content-Type": "application/json"}
    assert here.post("/api/local-access", content=b"[" * 30000, headers=send).status_code == 400
    assert here.post("/api/local-access", content=b" " * 10**6, headers=send).status_code == 413


def test_a_ticket_or_the_code_opens_the_door_only_for_a_local_page(web_app, caplog):
    caplog.set_level(logging.DEBUG)
    code = web_app.local_access.code(web_app.LOCAL_ACCESS_DIR)
    ticket = web_app.local_access.ticket(web_app.LOCAL_ACCESS_DIR, 80, "localhost")
    here = visitor(web_app, code=False)

    away = visitor(web_app, "10.0.0.5", code=False)
    assert away.post("/api/local-access", json={"ticket": ticket}).status_code == 403
    assert away.post("/api/local-access", json={"code": code}).status_code == 403
    first = here.post("/api/local-access", json={"ticket": ticket})
    assert code not in first.text
    given = first.json()["pass"]
    assert visitor(web_app, code=False, X_Local_Access=given).get("/api/settings").json()["needs"] is None
    again = here.post("/api/local-access", json={"ticket": ticket})
    assert again.status_code == 403 and "pass" not in again.json()
    assert here.post("/api/local-access", json={"code": f" {code}\n"}).json()["pass"] == given
    for wrong in ("x" * 32, "", None, 7):
        assert here.post("/api/local-access", json={"code": wrong}).status_code == 403
    assert not any(private in caplog.text for private in (code, ticket, given))


def test_the_launcher_sends_nothing_to_the_program_on_the_port(monkeypatch, tmp_path):
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "launch_chat.py")
    spec = importlib.util.spec_from_file_location("launch_chat_ticket", path)
    launch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launch)
    monkeypatch.setattr(launch, "ROOT", str(tmp_path))
    app = LocalAccess()
    monkeypatch.setattr("socket.socket.connect", lambda *a: pytest.fail("the launcher contacted a program"))
    address = launch.with_ticket("http://127.0.0.1:8010/", 8010)
    assert LocalAccess().code(str(tmp_path)) not in address
    assert app.use_ticket(str(tmp_path), 8010, address.split("#local=")[1])


def test_the_email_tool_does_not_offer_the_code_as_a_template(tmp_path):
    from deepseek_wrapper.tools import EmailTool
    LocalAccess().code(str(tmp_path))
    (tmp_path / "hello.txt").write_text("Hello")
    assert set(EmailTool(template_dir=str(tmp_path)).templates) == {"hello"}


def test_the_ticket_is_kept_out_of_what_browsers_send():
    assert page_address("http://localhost:8010/", "abc") == "http://localhost:8010/#local=abc"
    assert page_address("http://localhost:8010/", None) == "http://localhost:8010/"
