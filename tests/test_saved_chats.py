"""#75: chats are kept on disk, only for the person on this computer, and can be deleted."""
import json
import logging
import os
import re

import pytest
from fastapi.testclient import TestClient

ID = "a" * 32
OTHER = "b" * 32


@pytest.fixture
def local(web_app, monkeypatch):
    """Make clients that connect from this computer; the model answers "reply to <message>"."""
    async def fake_stream(messages, **kwargs):
        yield {"type": "content", "text": "reply to " + messages[-1]["content"]}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    def client(host="127.0.0.1"):
        shown = web_app.local_access.browser_pass(web_app.LOCAL_ACCESS_DIR)
        return TestClient(web_app.app, base_url="http://localhost", client=(host, 50000),
                          headers={"Origin": "http://localhost", "X-Local-Access": shown})
    return client


def _ask(client, text, chat="", **body):
    return client.post("/chat/stream" + chat, json={"user_message": text, **body})


def _chats(client):
    return client.get("/api/conversations").json()["conversations"]


def _page_chat(client, path="/"):
    return re.search(r'data-chat-id="([0-9a-f]{32})"', client.get(path).text).group(1)


def _restart(web_app, monkeypatch):
    """What a restart loses: everything in memory. The files stay."""
    monkeypatch.setattr(web_app, "conversations", web_app.ConversationStore())
    monkeypatch.setattr(web_app, "saved_chats", web_app.SavedChats(web_app.saved_chats.folder))


def test_a_chat_survives_a_restart_and_can_be_reopened_and_continued(web_app, local, monkeypatch):
    first = local()
    _ask(first, "What is a monad?")
    _ask(first, "And a functor?")
    _restart(web_app, monkeypatch)

    # A new client: the session cookie does not survive a restart either.
    client = local()
    assert "monad" not in client.get("/").text
    [chat] = _chats(client)
    assert chat["title"] == "What is a monad?" and chat["messages"] == 4
    page = client.get("/c/" + chat["id"]).text
    assert "reply to What is a monad?" in page and "reply to And a functor?" in page

    _ask(client, "third", f"?chat={chat['id']}")
    assert [c["messages"] for c in _chats(client)] == [6]


def test_new_chat_keeps_the_saved_one_and_its_files(web_app, local):
    client = local()
    stored = client.post("/upload", files={"file": ("notes.txt", b"hello", "text/plain")}).json()["url"].split("/")[-1]
    _ask(client, "first chat")
    client.post("/reset")

    assert "first chat" not in client.get("/").text
    assert os.path.exists(os.path.join(web_app.UPLOAD_DIR, stored))
    _ask(client, "second chat")
    assert {c["title"] for c in _chats(client)} == {"first chat", "second chat"}


def test_deleting_a_chat_removes_its_file_its_uploads_and_its_page(web_app, local):
    client = local()
    stored = client.post("/upload", files={"file": ("notes.txt", b"hello", "text/plain")}).json()["url"].split("/")[-1]
    _ask(client, "delete me")
    [chat] = _chats(client)

    assert client.delete("/api/conversations/" + chat["id"]).json() == {"success": True}

    assert _chats(client) == []
    assert os.listdir(web_app.saved_chats.folder) == [".gitignore"]
    assert not os.path.exists(os.path.join(web_app.UPLOAD_DIR, stored))
    assert "delete me" not in client.get("/").text
    assert "delete me" not in client.get("/c/" + chat["id"]).text
    assert client.delete("/api/conversations/" + chat["id"]).status_code == 404


def test_delete_all_removes_every_saved_chat_but_no_other_file(web_app, local):
    client = local()
    for text in ("one", "two", "three"):
        _ask(client, text)
        client.post("/reset")
    folder = web_app.saved_chats.folder
    mine = os.path.join(folder, "my-notes.json")
    leftover = os.path.join(folder, f".{ID}.x1.tmp")
    for path in (mine, leftover):
        open(path, "w").close()

    assert client.delete("/api/conversations").json() == {"success": True, "deleted": 3}
    assert sorted(os.listdir(folder)) == [".gitignore", "my-notes.json"]


def test_nothing_is_written_while_saving_is_off(web_app, local):
    client = local()
    assert client.get("/api/conversations").json()["saving"] is True
    assert client.post("/api/set-config", json={"key": "save_chats", "value": False}).json()["success"]

    resp = _ask(client, "do not keep this")

    assert '"saved"' not in resp.text
    assert client.get("/api/conversations").json()["saving"] is False
    assert not os.path.exists(web_app.saved_chats.folder)
    assert "do not keep this" in client.get("/").text  # the open chat still works
    client.post("/reset")
    assert "do not keep this" not in client.get("/").text


def test_chats_saved_earlier_can_still_be_opened_and_deleted_while_saving_is_off(local):
    client = local()
    _ask(client, "kept earlier")
    client.post("/api/set-config", json={"key": "save_chats", "value": False})
    [chat] = _chats(client)
    _ask(client, "said while off", f"?chat={chat['id']}")

    assert [c["messages"] for c in _chats(client)] == [2]
    assert client.delete("/api/conversations/" + chat["id"]).status_code == 200


@pytest.mark.parametrize("host, hosts", [
    ("192.168.1.20", None),                    # another computer on the network
    ("172.17.0.1", None),                      # a container's gateway
    ("127.0.0.1", "chat.example.com"),         # a reverse proxy for a public name
    ("127.0.0.1", "localhost,chat.example.com"),
    ("127.0.0.1", "*"),
])
def test_other_visitors_never_see_or_save_chats(web_app, local, monkeypatch, host, hosts):
    owner = local()
    _ask(owner, "private question")
    [chat] = _chats(owner)
    web_app.conversations.forget(chat["id"])
    if hosts:
        monkeypatch.setenv("ALLOWED_HOSTS", hosts)

    visitor = local(host)
    data = visitor.get("/api/conversations").json()
    assert data["available"] is False and data["conversations"] == [] and "folder" not in data
    assert "private question" not in visitor.get("/c/" + chat["id"]).text
    assert _ask(visitor, "hi", f"?chat={chat['id']}").status_code == 404
    assert visitor.delete("/api/conversations/" + chat["id"]).status_code == 403
    assert visitor.delete("/api/conversations").status_code == 403
    assert visitor.post("/api/set-config", json={"key": "save_chats", "value": False}).status_code == 403
    _ask(visitor, "visitor question")
    assert web_app.saved_chats.ids() == [chat["id"]]


def test_the_environment_can_force_saving_on_or_off(local, monkeypatch):
    monkeypatch.setenv("SAVE_CHATS", "true")
    remote = local("192.168.1.20")
    data = remote.get("/api/conversations").json()
    assert data["available"] and data["saving"] and data["locked"]
    assert remote.post("/api/set-config", json={"key": "save_chats", "value": False}).status_code == 409

    monkeypatch.setenv("SAVE_CHATS", "false")
    data = local().get("/api/conversations").json()
    assert data["available"] and not data["saving"] and data["locked"]


def test_two_tabs_with_different_chats_do_not_mix(web_app, local):
    client = local()
    _ask(client, "tab one")
    one = _page_chat(client)
    client.post("/reset")
    _ask(client, "tab two")
    two = _page_chat(client)
    assert one != two

    _ask(client, "more in one", f"?chat={one}")
    _ask(client, "more in two", f"?chat={two}")

    def questions(cid):
        return [m["content"] for m in client.get(f"/api/export?format=json&chat={cid}").json() if m["role"] == "user"]
    assert questions(one) == ["tab one", "more in one"]
    assert questions(two) == ["tab two", "more in two"]


def test_a_tab_whose_chat_was_deleted_says_so_instead_of_writing_elsewhere(web_app, local):
    client = local()
    _ask(client, "old")
    old = _page_chat(client)
    client.delete("/api/conversations/" + old)
    _ask(client, "current")

    for resp in (_ask(client, "lost?", f"?chat={old}"),
                 client.post(f"/upload?chat={old}", files={"file": ("a.txt", b"x", "text/plain")})):
        assert resp.status_code == 404 and "deleted or is no longer open" in resp.json()["error"]
    assert os.listdir(web_app.UPLOAD_DIR) == []
    assert [c["title"] for c in _chats(client)] == ["current"]
    assert client.post(f"/reset?chat={old}").status_code == 200


def test_an_empty_page_still_works_after_a_restart(web_app, local, monkeypatch):
    blank = _page_chat(local())
    _restart(web_app, monkeypatch)

    client = local()
    assert '"type": "complete"' in _ask(client, "hello", f"?chat={blank}&new=1").text
    assert [c["id"] for c in _chats(client)] == [blank]


@pytest.mark.parametrize("chat", ["../config", "A" * 32, "a" * 31, "..%2f..%2fconfig", ""])
def test_only_chat_ids_are_accepted(web_app, local, chat):
    client = local()
    assert _ask(client, "x", f"?chat={chat}&new=1").status_code == 404
    assert client.delete("/api/conversations/" + (chat or "x")).status_code in (404, 405)
    assert not web_app.saved_chats.has(chat)
    with pytest.raises(ValueError):
        web_app.saved_chats.save(chat, [])


def test_deleting_from_another_site_is_refused(web_app, local):
    client = local()
    _ask(client, "keep")
    [chat] = _chats(client)
    headers = {"Sec-Fetch-Site": "cross-site"}
    assert client.delete("/api/conversations", headers=headers).status_code == 403
    assert client.delete("/api/conversations/" + chat["id"], headers=headers).status_code == 403
    assert len(_chats(client)) == 1


def test_a_reply_that_finishes_after_new_chat_goes_to_its_own_chat(web_app, local, monkeypatch):
    client = local()

    async def reply(messages, **kwargs):
        yield {"type": "content", "text": "late "}
        client.post("/reset")
        yield {"type": "content", "text": "answer"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply)
    _ask(client, "slow one")
    [chat] = _chats(client)
    assert web_app.saved_chats.load(chat["id"])[-1]["content"] == "late answer"


def test_a_reply_to_a_chat_deleted_meanwhile_does_not_bring_it_back(web_app, local, monkeypatch):
    client = local()

    async def reply(messages, **kwargs):
        yield {"type": "content", "text": "late "}
        client.delete("/api/conversations")
        yield {"type": "content", "text": "answer"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply)
    _ask(client, "slow one")
    assert _chats(client) == [] and web_app.saved_chats.ids() == []


def test_importing_leaves_the_open_saved_chat_alone(local):
    client = local()
    _ask(client, "mine")
    resp = client.post("/api/import", json=[{"role": "user", "content": "imported"}])
    assert resp.json()["success"]
    assert "imported" in client.get("/").text
    assert {c["title"] for c in _chats(client)} == {"mine", "imported"}


def test_chat_text_is_never_logged(web_app, local, caplog, capsys, monkeypatch):
    client = local()
    with caplog.at_level(logging.DEBUG):
        _ask(client, "SECRET-QUESTION")
        [chat] = _chats(client)
        client.get("/c/" + chat["id"])
        # A chat that cannot be read, and one that cannot be written.
        path = os.path.join(web_app.saved_chats.folder, ID + ".json")
        with open(path, "w", encoding="utf-8") as f:
            f.write('{"messages": "SECRET-BROKEN')
        assert "Unreadable chat" in {c["title"] for c in _chats(client)}
        monkeypatch.setattr("deepseek_wrapper.saved_chats.os.replace",
                            lambda *a: (_ for _ in ()).throw(PermissionError("SECRET-PATH")))
        resp = _ask(client, "SECRET-UNSAVED")
    assert '"saved": false' in resp.text and '"type": "complete"' in resp.text  # the page can say so
    logged = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
    out = capsys.readouterr()
    assert "Could not save chat" in logged and "could not be read" in logged
    assert "SECRET" not in logged + out.out + out.err
    assert not [n for n in os.listdir(web_app.saved_chats.folder) if n.endswith(".tmp")]


def test_the_folder_ignores_itself_and_the_repo_ignores_it(web_app, local):
    from pathlib import Path
    _ask(local(), "hi")
    assert "\n*\n" in Path(web_app.saved_chats.folder, ".gitignore").read_text(encoding="utf-8")
    root = Path(__file__).resolve().parents[1]
    for name, entry in ((".gitignore", "saved_chats/"), (".dockerignore", "**/saved_chats/"),
                        (".gitignore", "local-access-code.txt"), (".dockerignore", "**/local-access-code.txt")):
        assert entry in (root / name).read_text(encoding="utf-8").split()


def test_old_chats_are_deleted_only_when_a_limit_is_set(web_app, local, monkeypatch):
    client = local()
    _ask(client, "old")
    [chat] = _chats(client)
    past = 1_600_000_000
    os.utime(os.path.join(web_app.saved_chats.folder, chat["id"] + ".json"), (past, past))
    assert len(_chats(client)) == 1
    monkeypatch.setenv("CHAT_RETENTION_DAYS", "30")
    assert _chats(client) == []


def test_titles_are_one_short_line(web_app):
    from deepseek_wrapper.saved_chats import chat_title
    assert chat_title([{"role": "user", "content": "  two\n lines "}]) == "two lines"
    long = chat_title([{"role": "user", "content": "word " * 100}])
    assert len(long) <= 80 and long.endswith("...")
    upload = [{"role": "user", "content": "", "file": {"filename": "cv.pdf"}},
              {"role": "user", "content": "[File: cv.pdf] text", "upload_text": True}]
    assert chat_title(upload) == "cv.pdf"
    assert chat_title(upload + [{"role": "user", "content": "sum it up"}]) == "sum it up"
    assert chat_title([]) == "Untitled chat"


def test_a_file_that_is_no_longer_stored_is_shown_without_a_dead_link(web_app, local):
    client = local()
    stored = client.post("/upload", files={"file": ("pic.png", b"x", "image/png")}).json()["url"].split("/")[-1]
    assert f'src="/uploads/{stored}"' in client.get("/").text
    os.remove(os.path.join(web_app.UPLOAD_DIR, stored))
    page = client.get("/").text
    assert "no longer stored" in page and stored not in page


def test_saved_files_are_plain_json(web_app, local):
    _ask(local(), "caf\u00e9")
    [cid] = web_app.saved_chats.ids()
    with open(os.path.join(web_app.saved_chats.folder, cid + ".json"), encoding="utf-8") as f:
        data = json.load(f)
    assert data["id"] == cid and [m["content"] for m in data["messages"]] == ["caf\u00e9", "reply to caf\u00e9"]


@pytest.mark.parametrize("header", ["X-Forwarded-For", "X-Real-IP", "Forwarded", "Via"])
def test_visitors_through_a_proxy_on_this_computer_get_no_saved_chats(local, header):
    local = local()
    assert local.get("/api/conversations").json()["available"] is True
    refused = local.get("/api/conversations", headers={header: "203.0.113.9"})
    assert refused.status_code == 403 and refused.json()["needs"] == "elsewhere"


def test_new_chat_is_empty_even_if_a_late_answer_restores_the_old_cookie(web_app, local):
    client = local()
    _ask(client, "old question")
    old_cookies = dict(client.cookies)
    answer = client.post("/reset", follow_redirects=False)
    client.cookies.clear()
    client.cookies.update(old_cookies)

    page = client.get(answer.headers["location"]).text

    assert "old question" not in page
    [saved] = _chats(client)
    assert saved["id"] not in page
