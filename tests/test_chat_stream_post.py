"""POST /chat/stream keeps chat text out of URLs (#29, from #36)."""
import json

import pytest

MARKER = "private-marker-4471"


@pytest.fixture
def streaming(web_app, monkeypatch):
    sent = []

    async def fake_events(messages, **kwargs):
        sent.append(messages)
        yield {"type": "content", "text": "ok"}

    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_events)
    return sent


def _events(resp):
    return [json.loads(l[6:]) for l in resp.text.splitlines() if l.startswith("data: ")]


def test_message_and_system_prompt_travel_in_the_body(web_client, streaming):
    resp = web_client.post("/chat/stream", json={"user_message": MARKER, "system_prompt": "pirate " + MARKER})

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert MARKER not in str(resp.request.url)
    assert [e["type"] for e in _events(resp)][-1] == "complete"
    assert streaming[0][0]["content"].startswith("pirate " + MARKER)
    assert streaming[0][-1] == {"role": "user", "content": MARKER}


def test_long_message_streams(web_client, streaming):
    resp = web_client.post("/chat/stream", json={"user_message": "x" * 24_000})

    assert resp.status_code == 200
    assert streaming[0][-1]["content"] == "x" * 24_000


def test_message_over_the_limit_is_refused(web_app, web_client, streaming):
    resp = web_client.post("/chat/stream", json={"user_message": "x" * (web_app.MAX_MESSAGE_CHARS + 1)})

    assert resp.status_code == 400
    assert "longer than" in resp.json()["error"]
    assert streaming == []


def test_oversized_body_is_refused_before_parsing(web_app, web_client, streaming):
    payload = json.dumps({"user_message": "x" * 10, "pad": "y" * (web_app.MAX_STREAM_BODY_BYTES + 1)})
    resp = web_client.post("/chat/stream", content=payload, headers={"Content-Type": "application/json"})

    assert resp.status_code == 413
    assert streaming == []


@pytest.mark.parametrize("payload", ["not json", "[1, 2]", '{"user_message": 5}', '{"regenerate": "maybe"}'])
def test_malformed_body_is_refused(web_client, streaming, payload):
    resp = web_client.post("/chat/stream", content=payload, headers={"Content-Type": "application/json"})

    assert resp.status_code == 400
    assert "error" in resp.json()
    assert streaming == []


def test_get_is_refused_and_changes_nothing(web_client, streaming):
    resp = web_client.get("/chat/stream", params={"user_message": MARKER})

    assert resp.status_code == 405
    assert streaming == []


@pytest.mark.parametrize("headers", [
    {"Sec-Fetch-Site": "cross-site"},
    {"Origin": "http://other.example"},
])
def test_cross_site_post_is_refused(web_client, streaming, headers):
    resp = web_client.post("/chat/stream", json={"user_message": "hi"}, headers=headers)

    assert resp.status_code == 403
    assert streaming == []


@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded"])
def test_body_that_a_plain_html_form_could_send_is_refused(web_client, streaming, content_type):
    # A form can POST without a CORS preflight only with these types; the
    # stream needs a JSON body, so a form on another page cannot start a chat.
    resp = web_client.post("/chat/stream", content=json.dumps({"user_message": "hi"}),
                           headers={"Content-Type": content_type})

    assert resp.status_code == 415
    assert streaming == []


def test_regenerate_and_edit_use_the_body(web_client, streaming):
    web_client.post("/chat/stream", json={"user_message": "first"})

    regen = web_client.post("/chat/stream", json={"regenerate": True})
    edit = web_client.post("/chat/stream", json={"user_message": "fixed", "edit": True})

    assert regen.status_code == 200 and edit.status_code == 200
    assert streaming[1][-1]["content"] == "first"
    assert streaming[2][-1]["content"] == "fixed"


def test_edit_without_text_is_refused(web_client, streaming):
    web_client.post("/chat/stream", json={"user_message": "first"})

    resp = web_client.post("/chat/stream", json={"edit": True})

    assert resp.status_code == 400
    assert resp.json() == {"error": "No message provided"}
