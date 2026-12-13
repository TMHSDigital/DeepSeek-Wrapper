import re


def test_head_script_does_not_touch_body_elements_before_they_exist(web_client):
    """Script in <head> runs before the body is parsed; it must wait for DOMContentLoaded."""
    page = web_client.get("/").text
    head = page.split("</head>", 1)[0]

    # Remove DOMContentLoaded handlers, then look for direct lookups of body elements.
    without_deferred = re.sub(r"document\.addEventListener\('DOMContentLoaded'.*?\n    \}\);", "", head, flags=re.S)
    for selector in ("getElementById('theme-toggle').addEventListener", "querySelector('.model-indicator').addEventListener"):
        assert selector not in without_deferred


def test_theme_toggle_is_wired_after_its_button(web_client):
    page = web_client.get("/").text

    button = page.index('id="theme-toggle"')
    wiring = page.index("themeToggle.addEventListener('click'")
    assert wiring > button


def test_saving_a_model_refreshes_the_header_indicator(web_client):
    page = web_client.get("/").text
    assert "async function loadCurrentModel()" in page

    # Windows checkouts may have CRLF line endings.
    script = web_client.get("/static/settings-modal.js").text.replace("\r\n", "\n")
    save = script[script.index("async function saveModelSelection()"):]
    save = save[:save.index("\n}\n")]
    success = save[save.index("if (data.success)"):save.index("} else {")]
    assert "loadCurrentModel()" in success


def test_cdn_assets_are_pinned_with_integrity_hashes(web_client):
    page = web_client.get("/").text
    tags = re.findall(r"<(?:script|link)\b[^>]*https://cdn\.jsdelivr\.net[^>]*>", page)
    assert len(tags) >= 4
    for tag in tags:
        assert 'integrity="sha384-' in tag, tag
        assert 'crossorigin="anonymous"' in tag, tag
    # The npm "highlight.js" package has no browser build at lib/highlight.min.js (404).
    assert "highlight.js@11.9.0/lib/" not in page


def test_load_settings_declares_the_history_window_it_reads(web_client):
    """#31: loadSettings read `historyWindow` from another function's scope and threw."""
    script = web_client.get("/static/settings-modal.js").text.replace("\r\n", "\n")
    load_settings = script[script.index("function loadSettings()"):]
    load_settings = load_settings[:load_settings.index("\n}\n")]

    assert "const historyWindow" in load_settings
    assert load_settings.index("const historyWindow") < load_settings.index("String(historyWindow)")

