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


import asyncio

import pytest


def _request(session):
    scope = {"type": "http", "method": "GET", "path": "/chat/stream", "headers": [],
             "query_string": b"", "session": session}
    return Request(scope)


async def _open_stream(web_app, session, **params):
    args = dict(user_message=None, system_prompt=None, user_name=None, user_avatar=None,
                regenerate=False, edit=False)
    args.update(params)
    response = await web_app.chat_stream(_request(session), **args)
    return response.body_iterator


async def _take(gen, n):
    return [json.loads((await gen.__anext__())[6:]) for _ in range(n)]


@pytest.fixture
def upstream(web_app, monkeypatch):
    """Model events to stream; an Exception in the list is raised at that point."""
    events = []

    async def fake_events(messages, **kwargs):
        for event in events:
            if isinstance(event, BaseException):
                raise event
            yield event
            await asyncio.sleep(0)

    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_events)
    monkeypatch.setattr(Request, "is_disconnected", lambda self: _false())
    return events


def _stored(web_app, session):
    return web_app.conversations.get(session["conversation_id"])


@pytest.mark.asyncio
async def test_closing_the_stream_keeps_the_partial_reply_once(web_app, upstream):
    upstream.extend({"type": "content", "text": w} for w in ["one ", "two ", "three "])
    session = {}
    gen = await _open_stream(web_app, session, user_message="count")
    await _take(gen, 4)  # user_msg_received, assistant_msg_start, two chunks
    await gen.aclose()

    history = _stored(web_app, session)
    assert [m["role"] for m in history] == ["user", "assistant"]
    assert history[-1]["content"] == "one two " and history[-1]["stopped"] is True


@pytest.mark.asyncio
async def test_closing_during_reasoning_keeps_the_reasoning(web_app, upstream):
    upstream.extend({"type": "reasoning", "text": w} for w in ["think ", "more "])
    session = {}
    gen = await _open_stream(web_app, session, user_message="why")
    await _take(gen, 3)
    await gen.aclose()

    reply = _stored(web_app, session)[-1]
    assert reply["content"] == "" and reply["reasoning"] == "think " and reply["stopped"] is True


@pytest.mark.asyncio
async def test_cancellation_saves_the_partial_reply_not_an_error(web_app, upstream):
    upstream.extend([{"type": "content", "text": "half "}, asyncio.CancelledError()])
    session = {}
    gen = await _open_stream(web_app, session, user_message="go")
    await _take(gen, 3)
    with pytest.raises(asyncio.CancelledError):
        await gen.__anext__()

    history = _stored(web_app, session)
    assert len(history) == 2
    assert history[-1]["content"] == "half " and "error" not in history[-1]


@pytest.mark.asyncio
async def test_without_a_message_the_last_user_message_is_answered_once(web_app, upstream):
    upstream.append({"type": "content", "text": "answer"})
    session = {}
    gen = await _open_stream(web_app, session, user_message="question")
    gen_events = [e async for e in gen]
    assert gen_events[-1].startswith("data: ") and json.loads(gen_events[-1][6:])["type"] == "complete"

    # Resend with no message while the last stored message is the user's.
    web_app.conversations.save(session["conversation_id"], _stored(web_app, session)[:1])
    gen = await _open_stream(web_app, session)
    [e async for e in gen]
    assert [m["role"] for m in _stored(web_app, session)] == ["user", "assistant"]


@pytest.mark.asyncio
async def test_without_a_message_after_a_reply_is_refused(web_app, upstream):
    upstream.append({"type": "content", "text": "answer"})
    session = {}
    gen = await _open_stream(web_app, session, user_message="question")
    [e async for e in gen]
    response = await web_app.chat_stream(_request(session), user_message=None, system_prompt=None,
                                         user_name=None, user_avatar=None, regenerate=False, edit=False)
    assert response.status_code == 400
