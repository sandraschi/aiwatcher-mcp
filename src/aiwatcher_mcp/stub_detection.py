"""Tell a complete article from a teaser, using only the text the feed supplied."""

from __future__ import annotations

import html
import re
from typing import Any

# Below this a feed entry is a headline or a one-line blurb, not an article.
MIN_ARTICLE_CHARS = 200
# A "read more" link at the end of a longer text is self-promotion, not a cut.
MAX_STUB_CHARS = 2000
_TAIL_CHARS = 120

_TAG = re.compile(r"</?[a-zA-Z][^<>]*>|<!--.*?-->", re.DOTALL)
_WORDPRESS_FOOTER = re.compile(r"\s*The post .{1,300} appeared first on .{1,100}$")
_CUT_OFF = re.compile(r"(?:…|\.\.\.)\s*\]?$")
_WALL = re.compile(
    r"\b(?:(?:continue|keep) reading"
    r"|read more"
    r"|read the (?:full|rest)"
    r"|(?:subscribe|sign in|log in|register) to (?:continue|keep|read|unlock)"
    r"|already a (?:subscriber|member)"
    r"|(?:subscribers|members)[- ]only)\b",
    re.IGNORECASE,
)


def plain_text(value: str | None) -> str:
    """Feed HTML as one line of plain text."""
    return " ".join(html.unescape(_TAG.sub(" ", value or "")).split())


def is_stub(text: str) -> bool:
    """True when plain text is a headline, a blurb, or an article that was cut off."""
    text = _WORDPRESS_FOOTER.sub("", text.strip())
    if len(text) < MIN_ARTICLE_CHARS or _CUT_OFF.search(text):
        return True
    return len(text) <= MAX_STUB_CHARS and _WALL.search(text[-_TAIL_CHARS:]) is not None


def article_text(item: dict[str, Any]) -> str:
    """The best text an item has: the summary, or the full content if the summary is a stub."""
    summary = plain_text(item.get("summary"))
    if is_stub(summary):
        content = plain_text(item.get("content_html"))
        if len(content) > len(summary):
            return content
    return summary or str(item.get("title") or "")
