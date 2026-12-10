"""Render chat Markdown to HTML that is safe to insert into the page.

Raw HTML in the source is shown as text, links and images may only use
http, https or mailto URLs (or relative ones), and only a fixed set of
attributes survives on the generated elements.
"""
import html
import re

import markdown
from markdown.extensions import Extension
from markdown.treeprocessors import Treeprocessor
from markdown.util import AMP_SUBSTITUTE

ALLOWED_SCHEMES = {"http", "https", "mailto"}
ALLOWED_ATTRIBUTES = {"href", "src", "alt", "title", "class", "id", "align", "colspan", "rowspan", "start"}
_TEXT_ALIGN = re.compile(r"^\s*text-align:\s*(left|right|center)\s*;?\s*$", re.IGNORECASE)
_SCHEME = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.\-]*):")
_IGNORED_IN_URL = re.compile(r"[\x00-\x20\x7f]+")


def is_safe_url(url: str) -> bool:
    """True for relative URLs and http, https or mailto URLs."""
    # Decode entities the browser would decode (Markdown keeps "&" as a placeholder).
    decoded = html.unescape((url or "").replace(AMP_SUBSTITUTE, "&"))
    match = _SCHEME.match(_IGNORED_IN_URL.sub("", decoded))
    return match is None or match.group(1).lower() in ALLOWED_SCHEMES


class _AttributeFilter(Treeprocessor):
    def run(self, root):
        for element in root.iter():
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


def render_markdown(text: str) -> str:
    return markdown.markdown(text or "", extensions=["extra", "sane_lists", _SafeHtmlExtension()])
