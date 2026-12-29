"""
Scores written per bundle must reach every reader (digest, news, search, stats, retention).

Rule under test: an item shows its own score or the score of one of its enabled bundles,
whichever has the highest urgency; all score fields come from that one winner.
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest
import respx


async def _bundle(name: str, enabled: int = 1) -> int:
    from aiwatcher_mcp.database import get_db

    async with get_db() as db:
        cur = await db.execute(
            "INSERT INTO bundles(name, system_prompt, enabled) VALUES (?, 'p', ?)", (name, enabled)
        )
        await db.commit()
        assert cur.lastrowid is not None
        return cur.lastrowid


async def _item(guid: str, *, age_days: int = 0, own: float | None = None, **fields) -> int:
    from aiwatcher_mcp.database import get_db, upsert_item

    item = {"guid": guid, "title": f"Title {guid}", "summary": f"raw feed text {guid}", **fields}
    if own is not None:
        item |= {
            "urgency_score": own,
            "relevance_score": own,
            "distilled_at": "2026-12-01T00:00:00",
            "distilled_summary": f"own summary {guid}",
        }
    assert await upsert_item(1, item)
    async with get_db() as db:
        await db.execute(
            "UPDATE items SET fetched_at=datetime('now', ?) WHERE guid=?",
            (f"-{age_days} days", guid),
        )
        await db.commit()
        async with db.execute("SELECT id FROM items WHERE guid=?", (guid,)) as cur:
            row = await cur.fetchone()
    assert row is not None
    return int(row[0])


async def _score(bundle_id: int, item_id: int, urgency: float, relevance: float = 5.0) -> None:
    from aiwatcher_mcp.database import update_bundle_item_scores

    await update_bundle_item_scores(
        bundle_id=bundle_id,
        item_id=item_id,
        relevance=relevance,
        urgency=urgency,
        summary=f"summary of bundle {bundle_id}",
        tags=["t"],
        reason=f"reason of bundle {bundle_id}",
        llm_provider="ollama",
    )


@pytest.mark.asyncio
async def test_bundle_items_carry_that_bundles_score_and_summary():
    from aiwatcher_mcp.database import get_bundle_recent_items

    low, high = await _bundle("low"), await _bundle("high")
    item_id = await _item("a", truncated=True)
    await _score(low, item_id, 3.0, relevance=4.0)
    await _score(high, item_id, 9.0)

    (item,) = await get_bundle_recent_items(low)
    assert item["urgency_score"] == 3.0
    assert item["relevance_score"] == 4.0
    assert item["distilled_summary"] == f"summary of bundle {low}"
    assert item["score_reason"] == f"reason of bundle {low}"
    assert item["distilled_at"]
    assert item["truncated"] == 1
    assert not [k for k in item if k.startswith("best_")]


@pytest.mark.asyncio
async def test_recent_items_show_the_bundle_with_the_highest_urgency():
    from aiwatcher_mcp.database import get_recent_items

    low, high = await _bundle("low"), await _bundle("high")
    item_id = await _item("a")
    await _score(high, item_id, 9.0, relevance=2.0)
    await _score(low, item_id, 3.0, relevance=8.0)

    (item,) = await get_recent_items()
    assert item["urgency_score"] == 9.0
    assert item["relevance_score"] == 2.0
    assert item["distilled_summary"] == f"summary of bundle {high}"
    assert not [k for k in item if k.startswith("best_")]


@pytest.mark.asyncio
async def test_recent_items_are_ranked_by_bundle_urgency_before_the_limit():
    from aiwatcher_mcp.database import get_recent_items

    bundle = await _bundle("b")
    urgent = await _item("urgent", age_days=1)
    await _item("newer-unscored")
    await _score(bundle, urgent, 7.0)

    (item,) = await get_recent_items(hours=48, limit=1)
    assert item["guid"] == "urgent"


@pytest.mark.asyncio
async def test_own_score_wins_a_tie_and_loses_to_a_higher_bundle_score():
    from aiwatcher_mcp.database import get_recent_items

    bundle = await _bundle("b")
    tie, beaten = await _item("tie", own=8.0), await _item("beaten", own=4.0)
    await _score(bundle, tie, 8.0, relevance=10.0)
    await _score(bundle, beaten, 6.0)

    items = {i["guid"]: i for i in await get_recent_items()}
    assert items["tie"]["distilled_summary"] == "own summary tie"
    assert items["beaten"]["urgency_score"] == 6.0
    assert items["beaten"]["distilled_summary"] == f"summary of bundle {bundle}"


@pytest.mark.asyncio
async def test_disabled_bundles_do_not_score_items():
    from aiwatcher_mcp.database import get_recent_items

    item_id = await _item("a")
    await _score(await _bundle("off", enabled=0), item_id, 9.0)

    (item,) = await get_recent_items()
    assert item["urgency_score"] is None
    assert item["distilled_summary"] is None


@pytest.mark.asyncio
async def test_digest_prompt_uses_bundle_scores_and_keeps_the_teaser_label(monkeypatch):
    from aiwatcher_mcp.distillation import generate_digest

    bundle = await _bundle("b")
    await _score(bundle, await _item("a", truncated=True), 9.0)
    llm = AsyncMock(return_value=json.dumps({"subject": "s", "html_body": "h", "text_body": "t"}))

    with patch("aiwatcher_mcp.distillation._get_llm_response", new=llm):
        await generate_digest(hours=24)

    assert llm.await_args is not None
    prompt = llm.await_args.args[1]
    assert '"urgency": 9.0' in prompt
    assert f'"summary": "[teaser only] summary of bundle {bundle}"' in prompt
    assert '"truncated": true' in prompt


@pytest.mark.asyncio
async def test_search_results_carry_bundle_scores():
    from aiwatcher_mcp.database import search_items

    await _score(await _bundle("b"), await _item("a", title="Zorblatt ships"), 7.0)

    (item,) = await search_items("Zorblatt")
    assert item["urgency_score"] == 7.0


@pytest.mark.asyncio
async def test_stats_count_an_item_critical_in_two_bundles_once():
    from aiwatcher_mcp.database import get_stats

    item_id = await _item("a")
    await _score(await _bundle("b1"), item_id, 9.0)
    await _score(await _bundle("b2"), item_id, 8.6)

    assert (await get_stats())["critical_items"] == 1


@pytest.mark.asyncio
async def test_feed_quality_averages_bundle_scores():
    from aiwatcher_mcp.feed_quality import get_feed_quality_map

    await _score(await _bundle("b"), await _item("a"), 6.0)

    quality = (await get_feed_quality_map())[1]
    assert quality["scored_count_30d"] == 1
    assert quality["avg_urgency_30d"] == 6.0


@pytest.mark.asyncio
async def test_retention_keeps_items_a_bundle_scored_critical():
    from aiwatcher_mcp.database import expire_old_items, get_recent_items

    bundle = await _bundle("b")
    await _score(bundle, await _item("critical", age_days=100), 9.0)
    await _score(bundle, await _item("minor", age_days=100), 2.0)

    assert await expire_old_items(retention_days=90) == 1
    assert [i["guid"] for i in await get_recent_items(hours=24 * 200)] == ["critical"]


@pytest.mark.asyncio
async def test_breaking_news_brief_survives_unscored_items():
    from aiwatcher_mcp.server import breaking_news_brief

    await _item("a")

    assert "[0/10] Title a" in await breaking_news_brief()


@pytest.mark.asyncio
async def test_bundle_scores_never_enter_the_alert_job():
    """Weeks of high bundle scores sit unalerted in the DB; they must not page in a burst.

    Fresh bundle hits are pushed by surge_fanout when they are scored.
    """
    from aiwatcher_mcp.alerting import process_alerts
    from aiwatcher_mcp.database import get_alert_candidates

    bundle = await _bundle("b")
    for n in range(3):
        await _score(bundle, await _item(f"i{n}", age_days=n), 10.0)

    assert await get_alert_candidates(8.5) == []
    with respx.mock(assert_all_called=False) as mock:
        assert await process_alerts() == []
        assert mock.calls.call_count == 0
