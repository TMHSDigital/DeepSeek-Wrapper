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
    assert resp.json()["warning"] is None  # parsed without error; a blank page has no text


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
    stream = web_client.get("/chat/stream", params={"user_message": "Summarize the file"})
    events = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "complete"

    user_texts = [m["content"] for m in seen if m["role"] == "user"]
    assert user_texts[-1] == "Summarize the file"
    file_msgs = [t for t in user_texts if t.startswith("[File: notes.txt]")]
    assert len(file_msgs) == 1
    assert "Quarterly figures." in file_msgs[0] and "MARKER-END" in file_msgs[0]
