import json

from starlette.requests import Request


def _events(resp):
    return [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]


def test_disconnect_stops_upstream_and_keeps_partial_reply(web_app, web_client, monkeypatch):
    upstream = {"sent": 0, "closed": False}

    async def fake_events(messages, **kwargs):
        try:
            for word in ["one ", "two ", "three ", "four "]:
                upstream["sent"] += 1
                yield {"type": "content", "text": word}
        finally:
            upstream["closed"] = True

    checks = {"n": 0}

    async def disconnected_after_two(self):
        checks["n"] += 1
        return checks["n"] > 2

    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_events)
    monkeypatch.setattr(Request, "is_disconnected", disconnected_after_two)

    events = _events(web_client.get("/chat/stream", params={"user_message": "count"}))

    assert [e["chunk"] for e in events if e["type"] == "content_chunk"] == ["one ", "two "]
    assert not any(e["type"] == "complete" for e in events)
    assert upstream["closed"] and upstream["sent"] == 3

    monkeypatch.setattr(Request, "is_disconnected", lambda self: _false())
    page = web_client.get("/").text
    assert "one two" in page and "Stopped" in page


async def _false():
    return False


def test_chat_page_has_a_stop_control(web_client):
    page = web_client.get("/").text

    assert "window.__activeStream.stop()" in page
    assert "'Stop generating'" in page
