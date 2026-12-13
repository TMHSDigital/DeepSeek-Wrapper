"""#148: the reader is told when older messages were not sent to the model."""
import json

import pytest

LONG = "x" * 800  # about 200 tokens each


@pytest.fixture
def model(web_app, monkeypatch):
    sent = []

    async def fake_stream(messages, **kwargs):
        sent.append(messages)
        yield {"type": "content", "text": "ok"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    return sent


def _events(client, message):
    resp = client.get("/chat/stream", params={"user_message": message})
    return [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]


def _fill(client, turns):
    for i in range(turns):
        _events(client, f"message {i} " + LONG)


def test_counted_builder_reports_how_many_messages_were_left_out(web_app):
    history = [{"role": "user", "content": f"m{i} " + LONG} for i in range(40)]
    messages, left_out = web_app.build_api_messages_counted(history, budget=1500)

    assert left_out == 40 - (len(messages) - 1) and left_out > 0
    assert web_app.build_api_messages_counted(history[:2])[1] == 0


def test_stream_announces_and_stores_left_out_messages(web_app, web_client, model, monkeypatch):
    monkeypatch.setenv("MAX_CONTEXT_TOKENS", "1000")
    _fill(web_client, 6)
    events = _events(web_client, "latest question")

    trimmed = [e for e in events if e["type"] == "context_trimmed"]
    assert len(trimmed) == 1
    left_out = trimmed[0]["left_out"]
    assert left_out > 1
    # The model received exactly the kept messages: system + (history - left_out) + the new question.
    history_before = 12  # 6 questions and 6 replies
    assert len(model[-1]) == 1 + (history_before - left_out) + 1
    assert f"The {left_out:,} oldest messages" in trimmed[0]["note"]
    complete = events[-1]
    assert complete["type"] == "complete" and complete["message"]["left_out"] == left_out

    page = web_client.get("/").text
    assert f"The {left_out:,} oldest messages in this chat were not sent to the model" in page


def test_short_chats_get_no_notice(web_client, model):
    events = _events(web_client, "hello")

    assert not [e for e in events if e["type"] == "context_trimmed"]
    assert "left_out" not in events[-1]["message"]
    assert "were not sent to the model" not in web_client.get("/").text


def test_one_left_out_message_reads_naturally(web_app):
    assert web_app.context_note(1).startswith("The oldest message in this chat was not sent")
    assert web_app.context_note(1200).startswith("The 1,200 oldest messages")
