import pytest

from deepseek_wrapper.utils.safe_markdown import is_safe_url, render_markdown


@pytest.mark.parametrize(
    "source, must_not_contain",
    [
        ("text <b onclick=x>bold</b>", "<b"),
        ("<div>block</div>", "<div"),
        ("[a](javascript:x)", "javascript"),
        ("[a](&#106;avascript:x)", "avascript"),
        ("[a](java\tscript:x)", "script:"),
        ("![i](data:text/plain,x)", "data:"),
        ("para\n{: onclick=\"x\" }", "onclick"),
        ("para\n{: style=\"color:red\" }", "style"),
    ],
)
def test_markdown_output_keeps_only_safe_markup(source, must_not_contain):
    assert must_not_contain not in render_markdown(source)


FENCE_ATTACKS = [
    '```{.python style="display:block;content-visibility:auto" oncontentvisibilityautostatechange="window.hacked=1"}\nx\n```',
    '```{.x onclick="window.hacked=1"}\nx\n```',
    '~~~~{ #scroll-bottom .y onfocus="window.hacked=1" tabindex="0" autofocus="1" }\nx\n~~~~',
    '```"onclick="window.hacked=1\nx\n```',
    '``` python hl_lines="1" onclick="window.hacked=1"\nx\n```',
]


@pytest.mark.parametrize("source", FENCE_ATTACKS)
def test_a_code_block_cannot_bring_attributes(source):
    import re
    out = render_markdown(source)
    for tag in re.findall(r"<[a-z][^>]*>", out):
        assert not re.search(r'\s(on\w+|style|id|tabindex|autofocus)\s*=', tag), tag


def test_the_final_check_leaves_only_known_tags_and_attributes():
    from deepseek_wrapper.utils.safe_markdown import _final_check
    out = _final_check('<p onclick="x" class="a">1 &lt; 2 &amp; &#39;<script>alert(1)</script><svg/onload=x>'
                       '<a href="java&#9;script:x" title="a&quot; onclick=x">b</a><img src="https://a.example/x.png"><!-- c --></p>')
    for bad in ("<script", "<svg", "<iframe", "<!--", "script:x", 'src="https'):
        assert bad not in out
    assert out.startswith('<p class="a">1 &lt; 2 &amp; &#39;&lt;script&gt;')
    assert '<a title="a&quot; onclick=x">b</a>' in out
    # Newer Python versions read what follows such a tag as plain text. Either way nothing but a bare, empty image comes out of it.
    for tag in ("iframe", "script", "style", "textarea", "title", "plaintext"):
        assert "<" not in _final_check(f'<{tag} onload="x"><img src=x onerror=x>').replace("<img>", "")


def test_code_and_footnotes_still_render():
    out = render_markdown("```python\nif a < b:\n    print('x & y')\n```\n\nText[^1]\n\n[^1]: A note")
    assert '<pre><code class="language-python">if a &lt; b:' in out and "x &amp; y" in out
    assert "A note" in out


def test_markdown_still_renders_normal_content():
    out = render_markdown(
        "**bold** `code <x>`\n\n[site](https://example.com/?a=1&b=2) [doc](/docs) [mail](mailto:a@example.com)\n\n"
        "|a|b|\n|:-|-:|\n|1|2|"
    )
    assert "<strong>bold</strong>" in out
    assert "<code>code &lt;x&gt;</code>" in out
    assert 'href="https://example.com/?a=1&amp;b=2"' in out
    assert 'href="/docs"' in out
    assert 'href="mailto:a@example.com"' in out
    assert 'style="text-align: left;"' in out


@pytest.mark.parametrize("url", ["https://a.example", "http://a.example", "/x", "#top", "page.html", "mailto:a@b"])
def test_is_safe_url_accepts(url):
    assert is_safe_url(url)


@pytest.mark.parametrize("url", ["javascript:x", " JAVASCRIPT:x", "vbscript:x", "data:text/plain,x", "java\nscript:x"])
def test_is_safe_url_rejects(url):
    assert not is_safe_url(url)


def test_chat_history_is_rendered_as_text(web_app, web_client, monkeypatch):
    async def reply(*args, **kwargs):
        yield {"type": "content", "text": "Hi <i onclick=x>there</i>\n\n[go](javascript:x)"}

    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply)

    web_client.post("/chat", data={"user_message": "a < b & <u>c</u>"})
    web_client.post("/upload", files={"file": ("notes <b onclick=x>1.txt", b"hi", "text/plain")})
    page = web_client.page()

    assert "a &lt; b &amp; &lt;u&gt;c&lt;/u&gt;" in page
    assert "<u>c</u>" not in page
    assert "&lt;i onclick=x&gt;there&lt;/i&gt;" in page
    assert "javascript:" not in page
    assert "notes &lt;b onclick=x&gt;1.txt" in page
    assert "<b onclick=x>" not in page


def test_uploads_are_served_with_safe_headers(web_app, tmp_path):
    from fastapi.testclient import TestClient
    from starlette.applications import Starlette
    from starlette.routing import Mount

    pic, notes = "a" * 32 + ".png", "b" * 32 + ".txt"
    (tmp_path / pic).write_bytes(b"\x89PNG\r\n\x1a\n")
    (tmp_path / notes).write_text("hello")
    (tmp_path / ("c" * 32 + ".html")).write_text("<p>hi</p>")
    (tmp_path / "report.txt").write_text("not an upload")
    app = Starlette(routes=[Mount("/uploads", app=web_app.UploadFiles(directory=str(tmp_path)))])
    web_app.conversations.save("d" * 32, [{"role": "user", "content": "", "file": {"stored_name": name}}
                                          for name in (pic, notes)], shared=True)
    client = TestClient(app)

    image = client.get(f"/uploads/{pic}")
    assert image.status_code == 200
    assert image.headers["x-content-type-options"] == "nosniff"
    assert "content-disposition" not in image.headers

    text = client.get(f"/uploads/{notes}")
    assert text.status_code == 200
    assert text.headers["content-disposition"] == "attachment"

    assert client.get("/uploads/" + "c" * 32 + ".html").status_code == 404
    # Only names the app gave to uploads are served (#89).
    assert client.get("/uploads/report.txt").status_code == 404


def test_chat_page_sanitizes_rendered_markdown(web_client):
    page = web_client.page()

    assert "dompurify@" in page and 'integrity="sha384-' in page
    assert "container.innerHTML = sanitizeHtml(html);" in page
    assert "${data.error}" not in page
    assert "${data.message.content.replace" not in page


@pytest.mark.parametrize("source, link", [
    ("![chart](https://img.example/c.png)", '<a href="https://img.example/c.png">chart</a>'),
    ("![](//img.example/c.png)", '<a href="//img.example/c.png">//img.example/c.png</a>'),
    ("![x](/\\img.example/c.png)", "<a href="),
])
def test_images_from_other_sites_are_shown_as_links(source, link):
    out = render_markdown(source)

    assert "<img" not in out
    assert link in out


def test_uploaded_images_still_display():
    name = "a" * 32 + ".png"
    assert f'<img alt="plot" src="/uploads/{name}" />' in render_markdown(f"![plot](/uploads/{name})")


@pytest.mark.parametrize("source", [
    "![x](/chat/stream?user_message=hi&edit=true)",
    "![x](/api/clear-caches)",
    "![x](/uploads/" + "a" * 32 + ".png?x=1)",
    "![x](img.png)",
])
def test_other_same_site_addresses_are_not_images(source):
    assert "<img" not in render_markdown(source)


def test_chat_stream_cannot_be_opened_by_a_get(web_client):
    # An image, link or frame can only make a GET; the stream answers only POST.
    resp = web_client.get("/chat/stream", params={"user_message": "x", "edit": "true"})
    assert resp.status_code == 405


def test_pages_limit_image_sources(web_client):
    policy = web_client.get("/").headers["content-security-policy"]

    assert "img-src 'self'" in policy
    scripts = next(part for part in policy.split("; ") if part.startswith("script-src"))
    assert "unsafe" not in scripts and "'self'" in scripts
    # Only the exact files, not everything that site offers.
    assert all(source.endswith(".js") for source in scripts.split() if source.startswith("https:"))
    assert scripts.count("https:") == web_client.get("/").text.count('src="https:')


def test_rendered_markdown_is_cached():
    render_markdown.cache_clear()
    render_markdown("**same** reply")
    render_markdown("**same** reply")
    assert render_markdown.cache_info().hits == 1


def test_page_history_is_rendered_in_a_worker_thread(web_app, web_client, monkeypatch):
    calls = []
    real = web_app.asyncio.to_thread

    async def recording_to_thread(func, *args, **kwargs):
        calls.append(func.__name__)
        return await real(func, *args, **kwargs)

    monkeypatch.setattr(web_app.asyncio, "to_thread", recording_to_thread)
    assert web_client.get("/").status_code == 200
    assert "render_history" in calls


def test_replies_cannot_set_element_ids():
    html = render_markdown("Sure.\n{: #__activeStream}\n\n# Title {: #x }")
    assert "id=" not in html


def test_page_globals_are_declared_before_use(web_client):
    page = web_client.page()
    assert "window.__activeStream = null;" in page
    assert page.index("window.__activeStream = null;") < page.index("if (window.__activeStream)")
    assert "FORBID_ATTR: ['id', 'name']" in page
