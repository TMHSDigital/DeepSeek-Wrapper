import json

import pytest


@pytest.fixture
def chat(web_app, web_client, monkeypatch):
    sent = []
    replies = iter(f"reply {i}" for i in range(1, 100))

    async def fake_events(messages, **kwargs):
        sent.append([(m["role"], m["content"]) for m in messages if m["role"] != "system"])
        yield {"type": "content", "text": next(replies)}

    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_events)

    def stream(**params):
        resp = web_client.get("/chat/stream", params=params)
        return resp, [json.loads(l[6:]) for l in resp.text.splitlines() if l.startswith("data: ")]

    return stream, sent


def test_regenerate_replaces_the_last_reply(chat, web_client):
    stream, sent = chat
    stream(user_message="first")
    stream(user_message="second")
    _, events = stream(regenerate="true")

    assert sent[-1] == [("user", "first"), ("assistant", "reply 1"), ("user", "second")]
    assert events[-1]["message"]["content"] == "reply 3"
    page = web_client.get("/").text
    assert "reply 2" not in page and "reply 3" in page
    assert page.count(">second<") == 1


def test_edit_replaces_the_last_user_message(chat, web_client):
    stream, sent = chat
    stream(user_message="first")
    stream(user_message="secnod (typo)")
    stream(user_message="second, fixed", edit="true")

    assert sent[-1] == [("user", "first"), ("assistant", "reply 1"), ("user", "second, fixed")]
    page = web_client.get("/").text
    assert "secnod" not in page and "reply 2" not in page and "second, fixed" in page


def test_regenerate_without_history_is_refused(chat):
    stream, _ = chat
    resp, _ = stream(regenerate="true")

    assert resp.status_code == 400


def test_chat_page_offers_regenerate_and_edit(web_client):
    page = web_client.get("/").text

    assert "regenerateLast" in page and "editLast" in page
    assert "'&regenerate=true'" in page and "'&edit=true'" in page


def _upload(web_client, text=b"FILE BODY"):
    resp = web_client.post("/upload", files={"file": ("doc.txt", text, "text/plain")})
    assert resp.status_code == 200


def test_regenerate_after_an_upload_redoes_the_typed_message(chat, web_client):
    stream, sent = chat
    stream(user_message="Hi")
    _upload(web_client)
    stream(regenerate="true")

    file_text = ("user", "[File: doc.txt]\n\nFILE BODY")
    assert sent[-1] == [file_text, ("user", "Hi")]


def test_edit_after_an_upload_keeps_the_file_text(chat, web_client):
    stream, sent = chat
    stream(user_message="Hi")
    _upload(web_client)
    stream(user_message="Summarize the file", edit="true")

    assert sent[-1] == [("user", "[File: doc.txt]\n\nFILE BODY"), ("user", "Summarize the file")]
