import os

import pytest


def _files_under(root):
    found = []
    for dirpath, _, files in os.walk(root):
        found.extend(os.path.join(dirpath, f) for f in files)
    return found


@pytest.mark.parametrize(
    "filename",
    ["../notes.txt", "..\\notes.txt", "../../notes.txt", "/tmp/notes.txt", "C:\\temp\\notes.txt"],
)
def test_upload_stores_files_inside_upload_dir(web_app, web_client, tmp_path, filename):
    resp = web_client.post("/upload", files={"file": (filename, b"hello", "text/plain")})

    assert resp.status_code == 200
    upload_root = os.path.realpath(web_app.UPLOAD_DIR)
    written = [p for p in _files_under(tmp_path) if p.endswith(".txt")]
    assert written, "the upload was not stored"
    for path in written:
        assert os.path.dirname(os.path.realpath(path)) == upload_root
    body = resp.json()
    assert body["filename"] == "notes.txt"
    assert body["url"].startswith("/uploads/")
    assert "notes" not in body["url"]


def test_upload_rejects_disallowed_extension(web_app, web_client):
    resp = web_client.post("/upload", files={"file": ("page.html", b"<p>hi</p>", "text/html")})

    assert resp.status_code == 400
    assert os.listdir(web_app.UPLOAD_DIR) == []


def test_upload_rejects_oversized_file(web_app, web_client, monkeypatch):
    monkeypatch.setattr(web_app, "MAX_UPLOAD_BYTES", 10)
    resp = web_client.post("/upload", files={"file": ("big.txt", b"x" * 11, "text/plain")})

    assert resp.status_code == 413
    assert os.listdir(web_app.UPLOAD_DIR) == []


def test_uploaded_text_is_added_to_history(web_client):
    resp = web_client.post("/upload", files={"file": ("a.txt", b"some text", "text/plain")})

    assert resp.status_code == 200
    assert resp.json()["extracted"] is True
    page = web_client.get("/")
    assert resp.json()["url"] in page.text


def test_upload_warns_when_pdf_extraction_is_not_installed(web_app, web_client, monkeypatch):
    monkeypatch.setattr(web_app, "PdfReader", None)
    resp = web_client.post("/upload", files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")})

    assert resp.status_code == 200
    assert resp.json()["extracted"] is False
    assert "deepseek-wrapper[files]" in resp.json()["warning"]


def test_upload_explains_doc_files_are_not_read(web_client):
    resp = web_client.post("/upload", files={"file": ("old.doc", b"\xd0\xcf", "application/msword")})

    assert ".docx" in resp.json()["warning"]


def test_text_upload_has_no_warning(web_client):
    resp = web_client.post("/upload", files={"file": ("a.txt", b"text", "text/plain")})

    assert resp.json()["warning"] is None


def test_pdf_text_is_extracted(web_app, web_client):
    pypdf = pytest.importorskip("pypdf")
    import io

    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    resp = web_client.post("/upload", files={"file": ("blank.pdf", buf.getvalue(), "application/pdf")})

    assert resp.status_code == 200
    # Parsed without error, but a page with no text layer gives nothing to the model (#93).
    assert "No text could be read" in resp.json()["warning"]


def test_uploaded_file_text_reaches_the_model(web_app, web_client, monkeypatch):
    # Close to a session cookie's whole size: it used to be lost from the cookie.
    import json
    body = "Quarterly figures. " + "lorem ipsum dolor sit amet " * 135 + "MARKER-END"
    assert 3600 < len(body) <= web_app.MAX_FILE_CHARS
    resp = web_client.post("/upload", files={"file": ("notes.txt", body.encode(), "text/plain")})
    assert resp.status_code == 200 and resp.json()["extracted"]

    seen = []

    async def fake_stream(messages, **kwargs):
        seen.extend(messages)
        yield {"type": "content", "text": "summary"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    stream = web_client.post("/chat/stream", json={"user_message": "Summarize the file"})
    events = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "complete"

    user_texts = [m["content"] for m in seen if m["role"] == "user"]
    assert user_texts[-1] == "Summarize the file"
    file_msgs = [t for t in user_texts if t.startswith("[File: notes.txt]")]
    assert len(file_msgs) == 1
    assert "Quarterly figures." in file_msgs[0] and "MARKER-END" in file_msgs[0]


def _model_file_message(web_app, web_client, monkeypatch, body):
    import json
    resp = web_client.post("/upload", files={"file": ("long.txt", body.encode(), "text/plain")})
    assert resp.status_code == 200
    seen = []

    async def fake_stream(messages, **kwargs):
        seen.extend(messages)
        yield {"type": "content", "text": "ok"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    stream = web_client.post("/chat/stream", json={"user_message": "What is the last line?"})
    events = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "complete"
    [msg] = [m["content"] for m in seen if m["role"] == "user" and m["content"].startswith("[File: long.txt]")]
    return resp.json(), msg


def test_long_upload_is_labeled_as_truncated(web_app, web_client, monkeypatch):
    monkeypatch.setattr(web_app, "MAX_FILE_CHARS", 100)
    body = "x" * 250 + "LAST-LINE"
    data, msg = _model_file_message(web_app, web_client, monkeypatch, body)
    assert data["truncated"] is True
    assert "LAST-LINE" not in msg
    assert "[Truncated: this is the first 100 of 259 characters of the file.]" in msg


def test_upload_within_limit_is_sent_whole(web_app, web_client, monkeypatch):
    monkeypatch.setattr(web_app, "MAX_FILE_CHARS", 100)
    body = "y" * 90 + "LAST-LINE"
    data, msg = _model_file_message(web_app, web_client, monkeypatch, body)
    assert data["truncated"] is False
    assert msg.endswith("LAST-LINE")
    assert "Truncated" not in msg


@pytest.mark.parametrize("value, expected", [(None, 20000), ("5000", 5000), ("abc", 20000), ("0", 1)])
def test_upload_limit_comes_from_the_environment(web_app, monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("UPLOAD_MAX_CHARS", raising=False)
    else:
        monkeypatch.setenv("UPLOAD_MAX_CHARS", value)
    assert web_app.upload_max_chars() == expected


def test_new_chat_deletes_the_conversations_uploads(web_app, web_client):
    resp = web_client.post("/upload", files={"file": ("notes.txt", b"hello", "text/plain")})
    stored = resp.json()["url"].rsplit("/", 1)[-1]
    path = os.path.join(web_app.UPLOAD_DIR, stored)
    assert os.path.exists(path)

    web_client.post("/reset")
    assert not os.path.exists(path)


def test_old_uploads_are_purged(web_app, monkeypatch):
    import time
    old = os.path.join(web_app.UPLOAD_DIR, "a" * 32 + ".txt")
    new = os.path.join(web_app.UPLOAD_DIR, "b" * 32 + ".txt")
    other = os.path.join(web_app.UPLOAD_DIR, "notes.txt")  # not a file the app stored
    for p in (old, new, other):
        open(p, "w").close()
    past = time.time() - 31 * 86400
    os.utime(old, (past, past))
    os.utime(other, (past, past))
    monkeypatch.delenv("UPLOAD_RETENTION_DAYS", raising=False)

    web_app.purge_old_uploads()
    assert not os.path.exists(old) and os.path.exists(new)
    assert os.path.exists(other)  # #89


def test_retention_zero_keeps_uploads(web_app, monkeypatch):
    import time
    old = os.path.join(web_app.UPLOAD_DIR, "old.txt")
    open(old, "w").close()
    past = time.time() - 365 * 86400
    os.utime(old, (past, past))
    monkeypatch.setenv("UPLOAD_RETENTION_DAYS", "0")

    web_app.purge_old_uploads()
    assert os.path.exists(old)


@pytest.mark.parametrize("data", [
    "café ünïcode".encode("utf-16"),
    "café ünïcode".encode("utf-8-sig"),
    "café ünïcode".encode("utf-8"),
])
def test_text_uploads_are_decoded_by_their_encoding(web_app, web_client, data):
    resp = web_client.post("/upload", files={"file": ("notes.txt", data, "text/plain")})
    assert resp.status_code == 200 and resp.json()["warning"] is None
    _assert_uploaded_text(web_app, "café ünïcode")


def test_windows_1252_uploads_are_read_with_a_warning(web_app, web_client):
    resp = web_client.post("/upload", files={"file": ("notes.txt", "café".encode("cp1252"), "text/plain")})
    assert "Windows-1252" in resp.json()["warning"]
    _assert_uploaded_text(web_app, "café")


def _assert_uploaded_text(web_app, expected):
    history = web_app.conversations.get(next(reversed(web_app.conversations._items)))
    texts = [m["content"] for m in history if m.get("upload_text")]
    assert texts and texts[-1].endswith(expected), texts


def test_a_document_with_no_readable_text_gets_a_warning(web_client):
    resp = web_client.post("/upload", files={"file": ("empty.txt", b"", "text/plain")})
    assert resp.status_code == 200
    assert resp.json()["extracted"] is False
    assert "No text could be read" in resp.json()["warning"]


def test_images_say_the_model_cannot_read_them(web_client):
    resp = web_client.post("/upload", files={"file": ("pic.png", b"\x89PNG\r\n\x1a\n", "image/png")})
    assert "cannot read images" in resp.json()["warning"]


@pytest.mark.parametrize("name", ["notes.md", "data.csv", "config.json", "script.py", "app.log"])
def test_text_formats_reach_the_model(web_app, web_client, name):
    resp = web_client.post("/upload", files={"file": (name, b"col,value", "text/plain")})
    assert resp.status_code == 200 and resp.json()["extracted"] is True
    _assert_uploaded_text(web_app, "col,value")


def test_html_uploads_are_still_refused(web_client):
    resp = web_client.post("/upload", files={"file": ("page.html", b"<p>x</p>", "text/html")})
    assert resp.status_code == 400


def test_file_input_accepts_what_the_server_accepts(web_app, web_client):
    import re
    accept = re.search(r'id="file-input"[^>]*accept="([^"]+)"', web_client.page()).group(1).split(",")
    listed = {a for a in accept if a.startswith(".")}
    assert listed == web_app.ALLOWED_UPLOAD_EXTENSIONS - web_app.IMAGE_UPLOAD_EXTENSIONS
    assert "image/*" in accept


def test_page_shows_the_servers_upload_error(web_client):
    page = web_client.page()
    assert "JSON.parse(xhr.responseText)" in page and "reason = data.error" in page


def test_pdf_reading_stops_once_there_is_enough_text(web_app, monkeypatch):
    read = []

    class Page:
        def __init__(self, n):
            self.n = n

        def extract_text(self):
            read.append(self.n)
            return "x" * 60

    class Reader:
        def __init__(self, f):
            self.pages = [Page(n) for n in range(100)]

    monkeypatch.setattr(web_app, "PdfReader", Reader)
    monkeypatch.setattr(web_app, "MAX_FILE_CHARS", 100)
    path = os.path.join(web_app.UPLOAD_DIR, "d" * 32 + ".pdf")
    open(path, "wb").close()

    text, note, complete = web_app.extract_upload(path)
    assert complete is False and len(read) == 2 and len(text) > 100


def test_upload_parsing_runs_in_a_worker_thread(web_app, web_client, monkeypatch):
    calls = []
    real = web_app.asyncio.to_thread

    async def recording_to_thread(func, *args, **kwargs):
        calls.append(func.__name__)
        return await real(func, *args, **kwargs)

    monkeypatch.setattr(web_app.asyncio, "to_thread", recording_to_thread)
    resp = web_client.post("/upload", files={"file": ("a.txt", b"hello", "text/plain")})
    assert resp.status_code == 200 and "store_upload" in calls
