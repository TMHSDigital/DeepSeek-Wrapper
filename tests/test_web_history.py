import json

import pytest


@pytest.fixture
def stream_replies(web_app, monkeypatch):
    """Make the model stream back a fixed reply per call."""
    replies = []

    async def fake_stream(messages, **kwargs):
        reply = replies.pop(0) if replies else "ok"
        for part in (reply[: len(reply) // 2], reply[len(reply) // 2:]):
            yield {"type": "content", "text": part}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    return replies


def _stream(client, message):
    resp = client.post("/chat/stream", json={"user_message": message})
    assert resp.status_code == 200
    events = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "complete"
    return events


def test_streamed_replies_are_kept_across_turns(web_app, web_client, stream_replies):
    stream_replies.extend(["first answer", "second answer"])
    _stream(web_client, "question one")
    _stream(web_client, "question two")

    page = web_client.page()
    for text in ("question one", "first answer", "question two", "second answer"):
        assert text in page


def test_earlier_turns_are_sent_to_the_model(web_app, web_client, monkeypatch):
    seen = []

    async def fake_stream(messages, **kwargs):
        seen.append([m["content"] for m in messages if m["role"] != "system"])
        yield {"type": "content", "text": "reply"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    _stream(web_client, "one")
    _stream(web_client, "two")

    assert seen[1] == ["one", "reply", "two"]


def test_long_conversations_survive_and_cookie_stays_small(web_app, web_client, stream_replies):
    stream_replies.extend(["a" * 1500 for _ in range(6)])
    for i in range(6):
        _stream(web_client, f"message {i} " + "q" * 1500)

    page = web_client.page()
    assert "message 0 " in page and "message 5 " in page
    assert len(web_client.cookies.get("session", "")) < 1000


def test_reset_clears_the_conversation(web_app, web_client, stream_replies):
    _stream(web_client, "remember me")
    web_client.post("/reset")

    assert "remember me" not in web_client.page()


def test_conversations_are_separate_per_browser(web_app, stream_replies):
    from fastapi.testclient import TestClient

    alice = TestClient(web_app.app, base_url="http://localhost")
    bob = TestClient(web_app.app, base_url="http://localhost")
    _stream(alice, "alice secret")

    assert "alice secret" not in bob.get("/").text


def test_store_keeps_the_newest_items_within_limits():
    from deepseek_wrapper.web import ConversationStore

    store = ConversationStore(max_conversations=2, max_messages=3)
    store.save("a", [{"content": str(i)} for i in range(5)])
    store.save("b", [])
    store.save("c", [])

    assert store.get("a") == []
    assert [m["content"] for m in store.get("b")] == []
    store.save("b", [{"content": str(i)} for i in range(5)])
    assert [m["content"] for m in store.get("b")] == ["2", "3", "4"]


def test_custom_system_prompt_is_sent_first(web_app, web_client, monkeypatch):
    seen = []

    async def fake_stream(messages, **kwargs):
        seen.append(messages)
        yield {"type": "content", "text": "ok"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    web_client.post("/chat/stream", json={"user_message": "hi", "system_prompt": "Answer like a pirate."})
    web_client.post("/chat/stream", json={"user_message": "hi"})

    assert seen[0][0]["role"] == "system"
    assert seen[0][0]["content"].startswith("Answer like a pirate.")
    assert seen[1][0]["content"].startswith("You are a helpful AI assistant")


def test_chat_page_sends_the_saved_system_prompt(web_client):
    page = web_client.page()

    assert "getPref('ds_system_prompt')" in page
    assert "streamBody.system_prompt = systemPrompt" in page
    # The stream is a POST with a JSON body; nothing builds a /chat/stream URL.
    assert "method: 'POST'" in page and "new EventSource" not in page


def _current_conversation(web_app):
    return next(reversed(web_app.conversations._items))


def _stream_with_change_midway(web_app, web_client, monkeypatch, change):
    """Stream a reply and apply ``change(cid)`` to the stored history while it arrives."""
    async def fake_stream(messages, **kwargs):
        yield {"type": "content", "text": "partial "}
        change(_current_conversation(web_app))
        yield {"type": "content", "text": "rest"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    web_client.post("/chat/stream", json={"user_message": "old question"})


def test_new_chat_during_a_reply_stays_empty(web_app, web_client, monkeypatch):
    _stream_with_change_midway(web_app, web_client, monkeypatch,
                               lambda cid: web_app.conversations.save(cid, [], shared=True))

    page = web_client.page()
    assert "old question" not in page
    assert "partial rest" not in page


def test_upload_during_a_reply_is_kept(web_app, web_client, monkeypatch):
    def upload(cid):
        history = web_app.conversations.get(cid)
        history.append({"role": "user", "content": "[File: notes.txt]\n\nhello"})
        web_app.conversations.save(cid, history, shared=True)

    _stream_with_change_midway(web_app, web_client, monkeypatch, upload)

    history = web_app.conversations.get(_current_conversation(web_app))
    contents = [m["content"] for m in history]
    assert contents == ["old question", "partial rest", "[File: notes.txt]\n\nhello"]


def test_new_chat_during_a_non_streaming_reply_stays_empty(web_app, web_client, monkeypatch):
    async def fake_stream(messages, **kwargs):
        web_app.conversations.save(_current_conversation(web_app), [])
        yield {"type": "content", "text": "late answer"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    web_client.post("/chat", data={"user_message": "old question"})

    assert "old question" not in web_client.page()


def test_message_times_are_stored_as_utc_iso_timestamps(web_app):
    from datetime import datetime, timezone

    stamp = web_app.new_user_message("hi")["timestamp"]
    parsed = datetime.fromisoformat(stamp)

    assert parsed.utcoffset() == timezone.utc.utcoffset(None)
    assert abs((datetime.now(timezone.utc) - parsed).total_seconds()) < 5


def test_rendered_messages_carry_their_timestamp(web_app, web_client, stream_replies):
    _stream(web_client, "hi")

    page = web_client.page()

    assert page.count('data-time="20') == 2  # the user message and the reply


def test_old_messages_are_left_out_beyond_the_token_budget(web_app):
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"message {i} " + "x" * 400}
               for i in range(40)]
    messages = web_app.build_api_messages(history, budget=1500)

    assert messages[0]["role"] == "system"
    contents = [m["content"] for m in messages[1:]]
    assert contents and contents[-1].startswith("message 39 ")
    assert len(contents) < 40
    assert all(c.startswith(f"message {i} ") for i, c in zip(range(40 - len(contents), 40), contents))


def test_short_conversations_are_sent_whole(web_app):
    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
    assert [m["content"] for m in web_app.build_api_messages(history)[1:]] == ["hi", "hello"]
