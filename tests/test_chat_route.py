"""POST /chat shares the streaming path's messages and model call (#52)."""
from deepseek_wrapper.utils.response_processor import process_model_response


def _fake_stream(seen, events):
    async def fake(messages, **kwargs):
        seen.append(messages)
        for event in events:
            yield event
    return fake


def test_chat_route_uses_the_streaming_call_and_saves_reasoning(web_app, web_client, monkeypatch):
    seen = []
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", _fake_stream(seen, [
        {"type": "reasoning", "text": "thinking"},
        {"type": "content", "text": "Hello "},
        {"type": "content", "text": "there"},
    ]))

    web_client.post("/chat", data={"user_message": "hi"})

    sent = seen[0]
    assert sent[0]["role"] == "system" and "Today is" in sent[0]["content"]
    assert sent[-1] == {"role": "user", "content": "hi"}
    page = web_client.get("/").text
    assert "Hello there" in page
    assert "thinking" in page


def test_stream_and_chat_send_the_same_messages(web_app, web_client, monkeypatch):
    seen = []
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events",
                        _fake_stream(seen, [{"type": "content", "text": "ok"}]))

    web_client.post("/chat", data={"user_message": "first"})
    web_client.post("/reset")
    web_client.get("/chat/stream", params={"user_message": "first"})
    assert seen[0] == seen[1]


def test_answer_extraction_no_longer_depends_on_the_model_name():
    text = "Let me think.\n\nAnswer: 42"
    assert process_model_response(text, "deepseek-flash", True) == "42"
    assert process_model_response(text, "deepseek-flash", False) == text
