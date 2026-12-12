import datetime

from deepseek_wrapper.utils.realtime import get_date_context


def test_date_context_has_date_and_offset_but_no_time():
    now = datetime.datetime(2026, 12, 11, 15, 42, 7, tzinfo=datetime.timezone(datetime.timedelta(hours=-5), "EST"))
    text = get_date_context(now)
    assert "Friday, December 11, 2026" in text
    assert "UTC-05:00" in text and "EST" in text
    assert "15:42" not in text and "42:07" not in text


def test_date_context_is_stable_within_a_day():
    tz = datetime.timezone.utc
    morning = datetime.datetime(2026, 12, 11, 8, 0, 1, tzinfo=tz)
    evening = datetime.datetime(2026, 12, 11, 23, 59, 59, tzinfo=tz)
    assert get_date_context(morning) == get_date_context(evening)


def test_system_prompt_is_identical_across_requests(web_app, web_client, monkeypatch):
    import datetime
    import json

    prompts = []
    # Two requests a few seconds apart on the same day; no real waiting.
    moments = iter([datetime.datetime(2026, 12, 11, 10, 0, 1), datetime.datetime(2026, 12, 11, 10, 0, 7)])
    real_context = web_app.get_date_context
    monkeypatch.setattr(web_app, "get_date_context", lambda now=None: real_context(next(moments)))

    async def fake_stream(messages, **kwargs):
        prompts.append(messages[0]["content"])
        yield {"type": "content", "text": "ok"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    for text in ("one", "two"):
        body = web_client.get("/chat/stream", params={"user_message": text}).text
        assert json.loads(body.strip().splitlines()[-1][6:])["type"] == "complete"
    assert prompts[0] == prompts[1]
