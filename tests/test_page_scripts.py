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
