import logging

SECRET_QUESTION = "my-private-question-8731"
SECRET_ANSWER = "my-private-answer-5519"


def test_chat_content_is_not_printed_or_logged(web_app, web_client, monkeypatch, capsys, caplog):
    async def fake_events(messages, **kwargs):
        yield {"type": "content", "text": SECRET_ANSWER}

    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_events)

    with caplog.at_level(logging.DEBUG, logger="deepseek_wrapper"):
        resp = web_client.post("/chat/stream", json={"user_message": SECRET_QUESTION})
    assert SECRET_ANSWER in resp.text

    out = capsys.readouterr()
    # The message travels in the POST body, so the request URL never carries it.
    assert SECRET_QUESTION not in str(resp.request.url)
    logged = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("deepseek_wrapper"))
    for text in (out.out, out.err, logged):
        assert SECRET_QUESTION not in text
        assert SECRET_ANSWER not in text
    assert "chat_stream: reply complete" in logged


def test_tool_arguments_are_not_logged(caplog):
    from deepseek_wrapper.tools import CalculatorTool

    with caplog.at_level(logging.DEBUG, logger="deepseek_wrapper"):
        CalculatorTool().run(expression="1234567 + 1")

    assert "1234567" not in "\n".join(r.getMessage() for r in caplog.records)


def test_importing_the_web_app_does_not_force_debug_logging(web_app):
    assert logging.getLogger().level != logging.DEBUG or logging.getLogger().handlers == []
    assert logging.getLogger("deepseek_wrapper").level == logging.INFO


def test_no_part_of_the_api_key_is_logged(web_app, monkeypatch, caplog):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-0123456789abcdefWXYZ")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://someone:secret@api.example/v1")
    monkeypatch.setattr(web_app, "client", None)
    with caplog.at_level("DEBUG"):
        web_app.init_client()
    assert "api.example" in caplog.text
    for part in ("sk-0", "WXYZ", "secret"):
        assert part not in caplog.text
