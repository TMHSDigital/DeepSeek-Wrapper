"""#152: import a conversation from a JSON export."""
import json

import pytest


@pytest.fixture
def model(web_app, monkeypatch):
    async def fake_stream(messages, **kwargs):
        yield {"type": "reasoning", "text": "thinking"}
        yield {"type": "content", "text": "the answer"}
        yield {"type": "usage", "prompt_tokens": 7, "completion_tokens": 3}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])


def _import(client, payload, **kwargs):
    body = payload if isinstance(payload, (str, bytes)) else json.dumps(payload)
    return client.post("/api/import", content=body, headers={"Content-Type": "application/json", **kwargs})


def test_export_then_import_round_trips_the_conversation(web_app, web_client, model):
    web_client.get("/chat/stream", params={"user_message": "first question"})
    exported = web_client.get("/api/export?format=json").json()
    web_client.post("/reset")
    assert "first question" not in web_client.get("/").text

    resp = _import(web_client, exported)

    assert resp.status_code == 200 and resp.json() == {"success": True, "messages": 2, "missing_files": 0}
    again = web_client.get("/api/export?format=json").json()
    assert [(m["role"], m["content"]) for m in again] == [("user", "first question"), ("assistant", "the answer")]
    assert again[1]["reasoning"] == "thinking"
    assert again[1]["usage"] == {"prompt_tokens": 7, "completion_tokens": 3}
    assert again[0]["timestamp"] == exported[0]["timestamp"]
    assert again[0]["id"] != exported[0]["id"]  # fresh ids
    page = web_client.get("/").text
    assert "first question" in page and "the answer" in page


def test_imported_conversation_can_be_continued(web_app, web_client, model):
    _import(web_client, [{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "reply"}])
    resp = web_client.get("/chat/stream", params={"user_message": "next"})
    assert '"type": "complete"' in resp.text
    assert [m["content"] for m in web_client.get("/api/export?format=json").json()] == \
        ["earlier", "reply", "next", "the answer"]


def test_unknown_fields_are_dropped_and_text_is_escaped(web_client):
    _import(web_client, [{"role": "user", "content": "<script>alert(1)</script>", "html": "<b>x</b>",
                          "content_html": "<img src=x onerror=alert(1)>"},
                         {"role": "assistant", "content": "ok", "tools": [
                             {"name": "<b>calc</b>", "arguments": {"expression": "1+1"}, "success": True}]}])

    stored = web_client.get("/api/export?format=json").json()
    assert set(stored[0]) == {"role", "content", "timestamp", "id"}
    page = web_client.get("/").text
    assert "<script>alert(1)</script>" not in page and "onerror=alert(1)>" not in page
    assert "&lt;b&gt;calc&lt;/b&gt;(expression: 1+1) ok" in page


@pytest.mark.parametrize("payload, message", [
    ("{not json", "not valid JSON"),
    ({"messages": []}, "a list of messages"),
    ([], "a list of messages"),
    (["text"], "message 1 is not an object"),
    ([{"role": "system", "content": "x"}], "role must be user or assistant"),
    ([{"role": "user", "content": 5}], "content must be text"),
    ([{"role": "user", "content": "x" * 200_001}], "at most 200,000 characters"),
    ([{"role": "assistant", "content": "x", "usage": {"prompt_tokens": -1}}], "whole number"),
    ([{"role": "assistant", "content": "x", "tools": [{"name": "t", "arguments": {"a": {"b": 1}}}]}],
     "simple values"),
])
def test_bad_imports_are_refused_and_change_nothing(web_client, payload, message):
    _import(web_client, [{"role": "user", "content": "keep me"}])

    resp = _import(web_client, payload)

    assert resp.status_code == 400
    assert message in resp.json()["error"]
    assert [m["content"] for m in web_client.get("/api/export?format=json").json()] == ["keep me"]


def test_too_many_messages_or_bytes_are_refused(web_app, web_client, monkeypatch):
    monkeypatch.setattr(web_app, "MAX_IMPORT_MESSAGES", 3)
    assert _import(web_client, [{"role": "user", "content": "x"}] * 4).status_code == 400

    monkeypatch.setattr(web_app, "MAX_IMPORT_BYTES", 100)
    assert _import(web_client, [{"role": "user", "content": "x" * 200}]).status_code == 413


def test_uploads_are_kept_only_when_the_file_is_still_there(web_app, web_client):
    resp = web_client.post("/upload", files={"file": ("notes.txt", b"file text", "text/plain")})
    kept = resp.json()["url"].rsplit("/", 1)[1]
    exported = web_client.get("/api/export?format=json").json()
    exported.append({"role": "user", "content": "", "file": {"filename": "gone.txt",
                                                            "stored_name": "a" * 32 + ".txt"}})
    exported.append({"role": "user", "content": "", "file": {"filename": "evil.txt",
                                                            "stored_name": "../../etc/passwd"}})

    resp = _import(web_client, exported)

    assert resp.json()["missing_files"] == 2
    files = [m["file"]["stored_name"] for m in web_client.get("/api/export?format=json").json() if "file" in m]
    assert files == [kept]


def test_import_needs_json_and_refuses_other_sites(web_client):
    resp = web_client.post("/api/import", content="[]", headers={"Content-Type": "text/plain"})
    assert resp.status_code == 415

    resp = _import(web_client, [{"role": "user", "content": "x"}], **{"Sec-Fetch-Site": "cross-site"})
    assert resp.status_code == 403


def test_imported_file_entries_cannot_point_outside_the_upload_folder(web_app, web_client, tmp_path):
    outside = tmp_path / "data" / "outside.txt"  # UPLOAD_DIR is tmp_path/data/uploads
    outside.write_text("not an upload")

    resp = _import(web_client, [{"role": "user", "content": "", "file": {"filename": "x.txt",
                                                                       "stored_name": "../outside.txt"}}])

    assert resp.json()["missing_files"] == 1
    assert not any("file" in m for m in web_client.get("/api/export?format=json").json())
