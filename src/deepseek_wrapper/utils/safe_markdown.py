"""Render chat Markdown to HTML that is safe to insert into the page.

Raw HTML in the source is shown as text, links may only use http, https
or mailto URLs (or relative ones), images are shown only from this site
(others become links), and only a fixed set of attributes survives on the
generated elements.
"""
import functools
import html
import re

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


class _SafeHtmlExtension(Extension):
    def extendMarkdown(self, md):
        md.preprocessors.deregister("html_block", strict=False)
        md.inlinePatterns.deregister("html", strict=False)
        # Run last, after attr_list and the other tree processors.
        md.treeprocessors.register(_AttributeFilter(md), "safe_attributes", 0)


@functools.lru_cache(maxsize=2048)
def render_markdown(text: str) -> str:
    """Safe HTML for Markdown text. Cached: stored replies are rendered once, not on every page load."""
    return markdown.markdown(text or "", extensions=["extra", "sane_lists", _SafeHtmlExtension()])
