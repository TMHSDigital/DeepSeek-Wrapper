"""Render chat Markdown to HTML that is safe to insert into the page.

Raw HTML in the source is shown as text, links may only use http, https
or mailto URLs (or relative ones), images are shown only from this site
(others become links), and only a fixed set of attributes survives on the
generated elements. The finished HTML is checked once more, tag by tag, so that
a Markdown extension that writes HTML of its own cannot add anything.
"""
import functools
import html
import re
from html.parser import HTMLParser

import markdown
from markdown.extensions import Extension
from markdown.treeprocessors import Treeprocessor
from markdown.util import AMP_SUBSTITUTE

ALLOWED_SCHEMES = {"http", "https", "mailto"}
# No "id": an element id from a reply would become a global on the page.
ALLOWED_ATTRIBUTES = {"href", "src", "alt", "title", "class", "align", "colspan", "rowspan", "start"}
_TEXT_ALIGN = re.compile(r"^\s*text-align:\s*(left|right|center)\s*;?\s*$", re.IGNORECASE)
_SCHEME = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.\-]*):")
_IGNORED_IN_URL = re.compile(r"[\x00-\x20\x7f]+")


# The only images a reply may show: files uploaded to this app.
_UPLOADED_IMAGE = re.compile(r"/uploads/[0-9a-f]{32}\.(?:png|jpe?g|gif|bmp|webp)", re.IGNORECASE)


def is_same_site_path(url: str) -> bool:
    """True only for an image uploaded to this app ("/uploads/<stored name>"), with no query.

    Any other address, on this site or another, becomes a link instead, so
    rendering a reply never makes the browser request anything else.
    """
    decoded = _IGNORED_IN_URL.sub("", html.unescape((url or "").replace(AMP_SUBSTITUTE, "&")))
    # Browsers read "\\" as "/", so "/\\host" is "//host" (another site).
    normalized = decoded.replace("\\", "/")
    return bool(_UPLOADED_IMAGE.fullmatch(normalized))


def _image_to_link(element) -> None:
    """Turn an <img> that would load from another site into a plain link to it."""
    src = element.attrib.get("src", "")
    label = element.attrib.get("alt") or src
    element.attrib.clear()
    element.tag = "a"
    if is_safe_url(src):
        element.set("href", src)
    element.text = label


def is_safe_url(url: str) -> bool:
    """True for relative URLs and http, https or mailto URLs."""
    # Decode entities the browser would decode (Markdown keeps "&" as a placeholder).
    decoded = html.unescape((url or "").replace(AMP_SUBSTITUTE, "&"))
    match = _SCHEME.match(_IGNORED_IN_URL.sub("", decoded))
    return match is None or match.group(1).lower() in ALLOWED_SCHEMES


class _AttributeFilter(Treeprocessor):
    def run(self, root):
        for element in root.iter():
            if element.tag == "img" and not is_same_site_path(element.attrib.get("src", "")):
                _image_to_link(element)
            for name in list(element.attrib):
                value = element.attrib[name]
                keep = (
                    (name in ALLOWED_ATTRIBUTES and (name not in ("href", "src") or is_safe_url(value)))
                    or (name == "style" and _TEXT_ALIGN.match(value))
                )
                if not keep:
                    del element.attrib[name]


ALLOWED_TAGS = frozenset(
    "a abbr blockquote br code dd del div dl dt em h1 h2 h3 h4 h5 h6 hr img li ol p pre s span strong sub sup "
    "table tbody td tfoot th thead tr ul".split())


class _FinalCheck(HTMLParser):
    """Writes the HTML again with nothing in it but the allowed tags and attributes."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.out = []

    def handle_starttag(self, tag, attrs, end=""):
        if tag not in ALLOWED_TAGS:
            self.out.append(html.escape(self.get_starttag_text() or ""))
            return
        kept = []
        for name, value in attrs:
            value = value or ""
            if name == "style":
                keep = _TEXT_ALIGN.match(value)
            elif name == "src":
                keep = tag == "img" and is_same_site_path(value)
            else:
                keep = name in ALLOWED_ATTRIBUTES and (name != "href" or is_safe_url(value))
            if keep:
                kept.append(f' {name}="{html.escape(value)}"')
        self.out.append(f"<{tag}{''.join(kept)}{end}>")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs, end=" /")

    def handle_endtag(self, tag):
        self.out.append(f"</{tag}>" if tag in ALLOWED_TAGS else html.escape(f"</{tag}>"))

    def handle_data(self, data):
        self.out.append(data.replace("<", "&lt;").replace(">", "&gt;"))

    def handle_entityref(self, name):
        self.out.append(f"&{name};")

    def handle_charref(self, name):
        self.out.append(f"&#{name};")
    # Comments, declarations and processing instructions are left out: Markdown makes none.


def _final_check(text: str) -> str:
    checker = _FinalCheck()
    checker.feed(text)
    checker.close()
    return "".join(checker.out)


class _SafeHtmlExtension(Extension):
    def extendMarkdown(self, md):
        md.preprocessors.deregister("html_block", strict=False)
        md.inlinePatterns.deregister("html", strict=False)
        # "```{.python onclick=...}" would put any attribute on the code block, past the filter below.
        fenced = md.preprocessors["fenced_code_block"]
        fenced.checked_for_deps, fenced.use_attr_list = True, False
        # Run last, after attr_list and the other tree processors.
        md.treeprocessors.register(_AttributeFilter(md), "safe_attributes", 0)


@functools.lru_cache(maxsize=2048)
def render_markdown(text: str) -> str:
    """Safe HTML for Markdown text. Cached: stored replies are rendered once, not on every page load."""
    return _final_check(markdown.markdown(text or "", extensions=["extra", "sane_lists", _SafeHtmlExtension()]))
