"""Stub detection: teasers and headline-only feed items must not be summarized as full articles."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import aiosqlite
import pytest
import respx
from httpx import Response

FULL = "The lab published the weights and a detailed training report. " * 12

FEED = f"""<?xml version="1.0"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
  <channel><title>T</title><link>https://example.com</link>
    <item><title>Headline only story</title><link>https://example.com/a</link><guid>a</guid>
      <description>&lt;a href="https://example.com/a"&gt;Headline only story&lt;/a&gt; Reuters</description>
    </item>
    <item><title>Complete weights article</title><link>https://example.com/b</link><guid>b</guid>
      <description>The lab published the weights and&#8230;</description>
      <content:encoded><![CDATA[<p>{FULL}</p>]]></content:encoded>
    </item>
  </channel>
</rss>
"""


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Regulator opens probe into chip maker Reuters",
        FULL + "Then the company said that…",
        FULL + "Then the company said that [...]",
        FULL + "Then it stopped [&#8230;] The post Big News appeared first on Example.",
        FULL + "Subscribe to continue reading.",
        FULL + "Already a subscriber? Sign in",
        FULL + "Read more",
    ],
)
def test_stub_is_detected(text):
    from aiwatcher_mcp.stub_detection import is_stub, plain_text

    assert is_stub(plain_text(text))


@pytest.mark.parametrize(
    "text",
    [
        FULL,
        # Words that also occur in ordinary prose, away from the end or without a wall.
        "Users must sign in to continue reading their mail. " + FULL,
        FULL + "Subscribe to our blog for more.",
        # A long post that ends with a self-promotion link is still the whole post.
        FULL * 5 + "Read more",
    ],
)
def test_complete_text_is_not_a_stub(text):
    from aiwatcher_mcp.stub_detection import is_stub

    assert not is_stub(text)


def test_plain_text_drops_markup_but_keeps_comparisons():
    from aiwatcher_mcp.stub_detection import plain_text

    assert plain_text("<p>Q&amp;A:</p>\n<b>if a < b and c > d</b>") == "Q&A: if a < b and c > d"


def test_article_text_uses_full_content_when_summary_is_a_teaser():
    from aiwatcher_mcp.stub_detection import article_text

    item = {"title": "T", "summary": "The lab published…", "content_html": f"<p>{FULL}</p>"}
    assert article_text(item) == FULL.strip()


def test_article_text_keeps_a_complete_summary():
    from aiwatcher_mcp.stub_detection import article_text

    item = {"title": "T", "summary": FULL, "content_html": f"<p>{FULL * 3}</p>"}
    assert article_text(item) == FULL.strip()


def test_article_text_falls_back_to_title():
    from aiwatcher_mcp.stub_detection import article_text

    assert article_text({"title": "Only a title", "summary": None}) == "Only a title"


async def _poll() -> dict[str, dict]:
    """Poll FEED into a real feed row and return the stored items by guid."""
    from aiwatcher_mcp.database import get_bundles, get_db, get_recent_items, link_feed_to_bundle
    from aiwatcher_mcp.ingestion import poll_feed

    url = "https://example.com/stub-rss"
    async with get_db() as db:
        cur = await db.execute("INSERT INTO feeds(name, url) VALUES ('Stub Feed', ?)", (url,))
        await db.commit()
        feed_id = cur.lastrowid
    assert feed_id is not None
    await link_feed_to_bundle(feed_id, (await get_bundles(enabled_only=True))[0]["id"])
    with respx.mock() as mock:
        mock.get(url).mock(return_value=Response(200, text=FEED))
        await poll_feed(feed_id, url, "Stub Feed")
    return {i["guid"]: i for i in await get_recent_items(feed_id=feed_id)}


async def test_poll_feed_stores_truncated_flag():
    items = await _poll()
    assert {guid: i["truncated"] for guid, i in items.items()} == {"a": 1, "b": 0}


async def test_old_database_gets_the_truncated_column():
    from aiwatcher_mcp.database import clear_db_init_guard, get_db, init_db

    async with get_db() as db:
        await db.execute("ALTER TABLE items DROP COLUMN truncated")
        await db.commit()
        with pytest.raises(aiosqlite.OperationalError):
            await db.execute("SELECT truncated FROM items")
    clear_db_init_guard()
    await init_db()
    async with get_db() as db:
        await db.execute("SELECT truncated FROM items")


async def test_scoring_tells_the_model_and_labels_the_summary():
    from aiwatcher_mcp import distillation
    from aiwatcher_mcp.database import get_db

    await _poll()
    reply = json.dumps({"relevance_score": 5, "urgency_score": 1, "summary": "It happened."})
    llm = AsyncMock(return_value=reply)
    with patch.object(distillation, "_get_llm_response", llm):
        assert await distillation.distill_items() == 2

    prompts = {("a" if "Headline only" in c.args[1] else "b"): c.args[1] for c in llm.mock_calls}
    assert distillation.TEASER_NOTE in prompts["a"]
    assert distillation.TEASER_NOTE not in prompts["b"]
    assert FULL.strip() in prompts["b"]

    async with get_db() as db:
        sql = "SELECT i.guid, b.summary FROM bundle_item_distillations b JOIN items i ON i.id=b.item_id"
        rows = {r[0]: r[1] for r in await db.execute_fetchall(sql)}
    assert rows == {"a": "[teaser only] It happened.", "b": "It happened."}


async def test_flash_scoring_tells_the_model():
    from aiwatcher_mcp import distillation

    llm = AsyncMock(return_value='{"relevance_score": 1, "urgency_score": 1}')
    item = {"id": 1, "bundle_id": 1, "title": "T", "summary": "Short.", "truncated": 1}
    with patch.object(distillation, "_get_llm_response", llm):
        await distillation._score_one_flash(item)
        await distillation._score_one_flash({**item, "truncated": 0})
    first, second = (c.args[1] for c in llm.mock_calls)
    assert distillation.TEASER_NOTE in first
    assert distillation.TEASER_NOTE not in second


async def test_digest_prompt_labels_teasers_and_uses_full_text():
    from aiwatcher_mcp import distillation

    await _poll()
    llm = AsyncMock(return_value='{"subject": "s", "html_body": "h", "text_body": "t"}')
    with patch.object(distillation, "_get_llm_response", llm):
        await distillation.generate_digest()
    system, prompt = llm.mock_calls[0].args
    assert "[teaser only]" in system
    assert prompt.count("[teaser only]") == 1
    assert "[teaser only] Headline only story Reuters" in prompt
    assert "detailed training report" in prompt


async def test_digest_prompt_is_not_filled_by_one_long_item():
    from aiwatcher_mcp import distillation
    from aiwatcher_mcp.database import get_db, upsert_item

    async with get_db() as db:
        cur = await db.execute("INSERT INTO feeds(name, url) VALUES ('Long', 'https://x.test/f')")
        await db.commit()
    assert cur.lastrowid is not None
    for name in ("first", "second"):
        item = {"guid": name, "title": f"{name} story", "summary": FULL * 20}
        await upsert_item(cur.lastrowid, item)
    llm = AsyncMock(return_value='{"subject": "s", "html_body": "h", "text_body": "t"}')
    with patch.object(distillation, "_get_llm_response", llm):
        await distillation.generate_digest()
    prompt = llm.mock_calls[0].args[1]
    assert "first story" in prompt
    assert "second story" in prompt


def test_fallback_digest_labels_teasers():
    from aiwatcher_mcp.distillation import _build_fallback_digest

    items = [{"title": "One", "truncated": True}, {"title": "Two", "truncated": False}]
    result = _build_fallback_digest(items, hours=24)
    for body in (result["html_body"], result["text_body"]):
        assert body.count("[teaser only]") == 1


def test_hn_link_story_is_truncated_because_only_the_headline_is_known():
    from aiwatcher_mcp.hn_ingestion import _story_to_item

    story = {"objectID": "1", "title": "T", "url": "https://example.com/x", "points": 5}
    item = _story_to_item(story, star_velocity=0.0, gh_stars=None, source_tag="front")
    assert item["truncated"] is True
