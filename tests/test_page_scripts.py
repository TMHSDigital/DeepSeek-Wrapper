import re


def test_head_script_does_not_touch_body_elements_before_they_exist(web_client):
    """Script in <head> runs before the body is parsed; it must wait for DOMContentLoaded."""
    page = web_client.page()
    head = page.split("</head>", 1)[0]

    # Remove DOMContentLoaded handlers, then look for direct lookups of body elements.
    without_deferred = re.sub(r"document\.addEventListener\('DOMContentLoaded'.*?\n    \}\);", "", head, flags=re.S)
    for selector in ("getElementById('theme-toggle').addEventListener", "querySelector('.model-indicator').addEventListener"):
        assert selector not in without_deferred


def test_theme_toggle_is_wired_after_its_button(web_client):
    page = web_client.page()

    button = page.index('id="theme-toggle"')
    wiring = page.index("themeToggle.addEventListener('click'")
    assert wiring > button


def test_saving_a_model_refreshes_the_header_indicator(web_client):
    page = web_client.page()
    assert "async function loadCurrentModel()" in page

    # Windows checkouts may have CRLF line endings.
    script = web_client.get("/static/settings-modal.js").text.replace("\r\n", "\n")
    save = script[script.index("async function setModel(model)"):]
    save = save[:save.index("\n}\n")]
    success = save[save.index("if (data.success)"):save.index("} else {")]
    assert "loadCurrentModel()" in success


def test_cdn_assets_are_pinned_with_integrity_hashes(web_client):
    page = web_client.page()
    tags = re.findall(r"<(?:script|link)\b[^>]*https://cdn\.jsdelivr\.net[^>]*>", page)
    assert len(tags) >= 3
    for tag in tags:
        assert 'integrity="sha384-' in tag, tag
        assert 'crossorigin="anonymous"' in tag, tag
    # The npm "highlight.js" package has no browser build at lib/highlight.min.js (404).
    assert "highlight.js@11.9.0/lib/" not in page


def test_page_has_no_inline_script_blocks(web_client):
    """#107: the page's script lives in static files, not in the template."""
    import re

    html = web_client.get("/").text
    scripts = re.findall(r"<script\b([^>]*)>", html)
    assert scripts and all("src=" in attrs for attrs in scripts), scripts
    for src in re.findall(r'<script src="(/static/[^"]+)"', html):
        assert web_client.get(src).status_code == 200, src


def test_preferences_are_read_only_through_prefs_js():
    """#107: one table in prefs.js holds every preference default."""
    from pathlib import Path

    static = Path(__file__).resolve().parents[1] / "src" / "deepseek_wrapper" / "static"
    readers = [p.name for p in static.glob("*.js")
               if p.name != "prefs.js" and "localStorage.getItem(" in p.read_text(encoding="utf-8")]
    assert readers == []


def test_static_files_are_versioned_by_content(web_client):
    """#31: a browser that cached a script before an update must not keep running it."""
    import os
    import re

    html = web_client.get("/").text
    urls = re.findall(r'(?:src|href)="(/static/[^"]+)"', html)
    # The preloaded font has the address style.css uses for it, or it would be fetched twice.
    fonts = [u for u in urls if u.endswith(".woff2")]
    assert all(os.path.basename(u) in web_client.get("/static/style.css").text for u in fonts)
    urls = [u for u in urls if u not in fonts]
    assert urls and all(re.search(r"\?v=[0-9a-f]{12}$", u) for u in urls), urls
    resp = web_client.get(urls[0])
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-cache"


def test_static_version_changes_with_the_file(web_app, tmp_path, monkeypatch):
    import os

    monkeypatch.setattr(web_app, "STATIC_DIR", str(tmp_path))
    monkeypatch.setattr(web_app, "_static_versions", {})
    script = tmp_path / "app.js"
    script.write_text("one")
    first = web_app.static_url("app.js")
    script.write_text("two")
    os.utime(script, ns=(1, 1))
    assert web_app.static_url("app.js") != first
    assert web_app.static_url("missing.js") == "/static/missing.js"
