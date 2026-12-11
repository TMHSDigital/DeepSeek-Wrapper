import json


SECRET_QUESTION = "my-private-question-8731"
# ~24 KB: far over the ~8 KB URL limits that broke long messages sent as
# a query string.
LONG_MESSAGE = "lorem ipsum dolor sit amet " * 900


def _events(resp):
    return [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]


def _fake_stream(monkeypatch, web_app):
    async def fake_events(messages, **kwargs):
        yield {"type": "content", "text": "ok"}

    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_events)


def test_get_stream_refuses_message_in_query_string(web_client):
    resp = web_client.get("/chat/stream", params={"user_message": SECRET_QUESTION})

    assert resp.status_code == 400
    assert SECRET_QUESTION not in resp.text
    assert _events(resp) == []


def test_get_stream_refuses_system_prompt_in_query_string(web_client):
    resp = web_client.get("/chat/stream", params={"system_prompt": "Answer like a pirate."})

    assert resp.status_code == 400
    assert "pirate" not in resp.text


def test_get_stream_refuses_edit_without_a_body(web_client):
    resp = web_client.get("/chat/stream", params={"edit": "true"})

    assert resp.status_code == 400


def test_post_stream_keeps_message_out_of_the_url(web_app, web_client, monkeypatch):
    _fake_stream(monkeypatch, web_app)

    resp = web_client.post("/chat/stream", json={"user_message": SECRET_QUESTION})

    assert resp.status_code == 200
    assert SECRET_QUESTION not in str(resp.request.url)
    assert "user_message" not in str(resp.request.url)
    events = _events(resp)
    assert events[-1]["type"] == "complete"
    assert events[0]["message"]["content"] == SECRET_QUESTION


def test_post_stream_accepts_system_prompt_in_the_body(web_app, web_client, monkeypatch):
    seen = []

    async def fake_stream(messages, **kwargs):
        seen.append(messages)
        yield {"type": "content", "text": "ok"}

    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)

    resp = web_client.post(
        "/chat/stream", json={"user_message": "hi", "system_prompt": "Answer like a pirate."})

    assert resp.status_code == 200
    assert "system_prompt" not in str(resp.request.url)
    assert seen[0][0]["content"].startswith("Answer like a pirate.")


def test_long_message_streams_via_post(web_app, web_client, monkeypatch):
    _fake_stream(monkeypatch, web_app)

    resp = web_client.post("/chat/stream", json={"user_message": LONG_MESSAGE})

    assert resp.status_code == 200
    events = _events(resp)
    assert events[-1]["type"] == "complete"
    assert events[0]["message"]["content"] == LONG_MESSAGE


def test_get_stream_still_regenerates_from_history(web_app, web_client, monkeypatch):
    _fake_stream(monkeypatch, web_app)
    web_client.post("/chat/stream", json={"user_message": "first"})

    resp = web_client.get("/chat/stream", params={"regenerate": "true"})

    assert resp.status_code == 200
    assert _events(resp)[-1]["type"] == "complete"
