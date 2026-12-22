"""Error, edit and answer-extraction paths of /chat/stream and POST /chat (#61)."""
import json

import pytest

from deepseek_wrapper.config_manager import update_config
from deepseek_wrapper.errors import DeepSeekAPIError


def _events(resp):
    return [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]


def _history(web_app):
    return web_app.conversations.get(next(reversed(web_app.conversations._items)))


@pytest.fixture
def model(web_app, monkeypatch):
    """Set what the model does: a list of events, with an exception instance meaning 'raise'."""
    script = {"events": []}

    async def fake_stream(messages, **kwargs):
        for event in script["events"]:
            if isinstance(event, Exception):
                raise event
            yield event

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    return script


@pytest.mark.parametrize("before_error", [[], [{"type": "content", "text": "half "}]])
def test_stream_error_is_reported_and_stored(web_app, web_client, model, before_error):
    model["events"] = before_error + [DeepSeekAPIError("upstream down", status_code=503)]
    events = _events(web_client.post("/chat/stream", json={"user_message": "hi"}))

    assert events[-1] == {"type": "error", "error": "DeepSeek is not available right now.",
                          "hint": "This usually passes. Wait a moment, then try again. Details: upstream down"}
    assert [e["chunk"] for e in events if e["type"] == "content_chunk"] == [e["text"] for e in before_error]
    history = _history(web_app)
    assert [m["role"] for m in history] == ["user", "assistant"]
    reply = history[-1]
    # The partial text is kept and the error is recorded beside it, not as the answer (#87).
    assert reply["content"] == "".join(e["text"] for e in before_error)
    assert reply["error"] == "DeepSeek is not available right now." and reply["stopped"] is True
    page = web_client.get("/").text
    assert "<strong>DeepSeek is not available right now.</strong>" in page
    assert "Details: upstream down" in page and ">Try again</button>" in page


def test_a_failed_reply_is_not_sent_back_to_the_model(web_app, web_client, model):
    model["events"] = [DeepSeekAPIError("upstream down", status_code=503)]
    web_client.post("/chat/stream", json={"user_message": "hi"})
    messages = web_app.build_api_messages(_history(web_app))
    assert [m["content"] for m in messages[1:]] == ["hi"]


def test_edit_without_a_message_is_refused(web_app, web_client, model):
    model["events"] = [{"type": "content", "text": "answer"}]
    web_client.post("/chat/stream", json={"user_message": "first"})
    before = _history(web_app)

    resp = web_client.post("/chat/stream", json={"edit": "true"})

    assert resp.status_code == 400
    assert _history(web_app) == before


def test_no_message_and_no_history_is_refused(web_client, model):
    resp = web_client.post("/chat/stream", json={})

    assert resp.status_code == 400


def test_answer_extraction_replaces_the_streamed_text(web_app, web_client, model):
    update_config("extract_answer_only", True)
    model["events"] = [{"type": "content", "text": "Let me think.\n\nAnswer: 42"}]
    events = _events(web_client.post("/chat/stream", json={"user_message": "q"}))

    assert {"type": "replace_content", "content": "42"} in events
    assert _history(web_app)[-1]["content"] == "42"


def test_no_answer_extraction_when_reasoning_is_separate(web_app, web_client, model):
    update_config("extract_answer_only", True)
    model["events"] = [{"type": "reasoning", "text": "thinking"},
                       {"type": "content", "text": "Let me think.\n\nAnswer: 42"}]
    events = _events(web_client.post("/chat/stream", json={"user_message": "q"}))

    assert not any(e["type"] == "replace_content" for e in events)
    assert _history(web_app)[-1]["content"] == "Let me think.\n\nAnswer: 42"


def test_post_chat_error_is_shown_and_stored(web_app, web_client, model):
    model["events"] = [DeepSeekAPIError("upstream down", status_code=503)]
    page = web_client.post("/chat", data={"user_message": "hello"}).text

    assert "upstream down" in page
    history = _history(web_app)
    assert [m["content"] for m in history] == ["hello", ""]
    assert history[-1]["error"] == "DeepSeek is not available right now."


def test_a_reply_cut_off_at_the_limit_is_marked(web_app, web_client, model):
    model["events"] = [{"type": "content", "text": "Half an answer"}, {"type": "finish", "reason": "length"}]
    events = _events(web_client.post("/chat/stream", json={"user_message": "write a lot"}))

    assert events[-1]["type"] == "complete" and events[-1]["message"]["truncated"] == "length"
    assert _history(web_app)[-1]["truncated"] == "length"
    assert "cut off before it finished" in web_client.page()


def test_tools_used_are_saved_and_shown_under_the_reply(web_app, web_client, model):
    model["events"] = [
        {"type": "tool_call", "name": "weather", "arguments": {"location": "Paris"}},
        {"type": "tool_result", "name": "weather", "success": True},
        {"type": "content", "text": "Sunny."},
    ]
    events = _events(web_client.post("/chat/stream", json={"user_message": "weather?"}))

    assert events[-1]["message"]["tools"] == [{"name": "weather", "arguments": {"location": "Paris"}, "success": True}]
    assert "Tools used: weather(location: Paris) ok" in web_client.page()


def test_token_usage_is_summed_and_shown(web_app, web_client, model):
    model["events"] = [
        {"type": "usage", "prompt_tokens": 100, "completion_tokens": 5},
        {"type": "content", "text": "Done."},
        {"type": "usage", "prompt_tokens": 1200, "completion_tokens": 40},
    ]
    events = _events(web_client.post("/chat/stream", json={"user_message": "go"}))

    assert events[-1]["message"]["usage"] == {"prompt_tokens": 1300, "completion_tokens": 45}
    assert "1,345 tokens (1,300 in, 45 out)" in web_client.page()


def test_no_fixed_delay_before_the_reply(web_app, web_client, model, monkeypatch):
    delays = []
    real_sleep = web_app.asyncio.sleep

    async def recording_sleep(seconds, *args, **kwargs):
        delays.append(seconds)
        return await real_sleep(0)

    monkeypatch.setattr(web_app.asyncio, "sleep", recording_sleep)
    model["events"] = [{"type": "content", "text": "hi"}]
    _events(web_client.post("/chat/stream", json={"user_message": "hello"}))
    assert all(d == 0 for d in delays)


def test_export_from_server_history(web_app, web_client, model):
    model["events"] = [{"type": "reasoning", "text": "thinking"},
                       {"type": "content", "text": "```py\nprint(1)\n```"}]
    web_client.post("/chat/stream", json={"user_message": "code?"})

    md = web_client.get("/api/export?format=md")
    assert md.status_code == 200 and "attachment" in md.headers["content-disposition"]
    assert "```py\nprint(1)\n```" in md.text and "Reasoning" in md.text and "thinking" in md.text
    assert "## User (20" in md.text  # ISO timestamp with the date

    data = web_client.get("/api/export?format=json").json()
    assert [m["role"] for m in data] == ["user", "assistant"]
    assert web_client.get("/api/export?format=pdf").status_code == 400


def test_export_lists_uploads_by_name_without_their_text(web_client):
    """#146"""
    resp = web_client.post("/upload", files={"file": ("notes.txt", b"uploaded file body text", "text/plain")})
    assert resp.status_code == 200

    md = web_client.get("/api/export?format=md").text
    assert "[File: notes.txt]" in md
    assert "uploaded file body text" not in md


def test_export_keeps_the_error_of_a_failed_reply(web_client, model):
    """#146"""
    model["events"] = [{"type": "content", "text": "partial "}, RuntimeError("upstream timed out")]
    web_client.post("/chat/stream", json={"user_message": "hi"})

    md = web_client.get("/api/export?format=md").text
    assert "partial" in md
    assert "*Error: Something went wrong while answering. Details: upstream timed out*" in md
