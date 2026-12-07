"""Silence detector: sources that stop producing must surface, quiet ones must not."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)


def _feed(**kw):
    base = {
        "id": 1,
        "name": "Feed",
        "feed_type": "rss",
        "enabled": 1,
        "auto_disabled_at": None,
        "created_at": (NOW - timedelta(days=90)).strftime("%Y-%m-%d %H:%M:%S"),
        "last_fetched": (NOW - timedelta(minutes=20)).isoformat(),
        "total_items": 500,
        "baseline_items": 280,
        "last_item_at": (NOW - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S"),
    }
    base.update(kw)
    return base


def _codes(feeds):
    from aiwatcher_mcp.silence import evaluate_silence

    return [a["code"] for a in evaluate_silence(feeds, NOW)]


def test_healthy_busy_feed_is_quiet():
    assert _codes([_feed()]) == []


def test_busy_feed_overdue_alerts_after_floor():
    stamp = (NOW - timedelta(hours=80)).strftime("%Y-%m-%d %H:%M:%S")
    assert _codes([_feed(last_item_at=stamp)]) == ["SOURCE_SILENT"]


def test_weekend_gap_under_floor_does_not_alert():
    # arXiv: ~60h without mailings over a weekend is normal
    stamp = (NOW - timedelta(hours=60)).strftime("%Y-%m-%d %H:%M:%S")
    assert _codes([_feed(last_item_at=stamp)]) == []


def test_never_produced_feed_alerts():
    """The HF author watchlist case: feed existed for a month with zero items."""
    assert _codes([_feed(total_items=0, baseline_items=0, last_item_at=None)]) == [
        "SOURCE_NEVER_PRODUCED"
    ]


def test_brand_new_empty_feed_gets_grace_period():
    created = (NOW - timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S")
    feed = _feed(total_items=0, baseline_items=0, last_item_at=None, created_at=created)
    assert _codes([feed]) == []


def test_dried_up_feed_alerts():
    """The HF Daily Papers case: one old item, nothing in the baseline window."""
    stamp = (NOW - timedelta(days=60)).strftime("%Y-%m-%d %H:%M:%S")
    assert _codes([_feed(total_items=1, baseline_items=0, last_item_at=stamp)]) == ["SOURCE_SILENT"]


def test_low_volume_feed_not_held_to_gap_rule():
    stamp = (NOW - timedelta(days=12)).strftime("%Y-%m-%d %H:%M:%S")
    assert _codes([_feed(total_items=6, baseline_items=2, last_item_at=stamp)]) == []


def test_user_disabled_feed_ignored():
    feed = _feed(
        enabled=0,
        total_items=0,
        baseline_items=0,
        last_item_at=None,
        last_fetched=(NOW - timedelta(days=60)).isoformat(),
    )
    assert _codes([feed]) == []


def test_auto_disabled_feed_still_watched():
    stamp = (NOW - timedelta(days=40)).strftime("%Y-%m-%d %H:%M:%S")
    feed = _feed(enabled=0, auto_disabled_at=stamp, baseline_items=0, last_item_at=stamp)
    assert _codes([feed]) == ["SOURCE_SILENT"]


def test_poller_ignoring_enabled_flag_counts_as_active():
    """arXiv/HF papers rows are enabled=0 but still polled; recent polls keep them watched."""
    stamp = (NOW - timedelta(days=40)).strftime("%Y-%m-%d %H:%M:%S")
    feed = _feed(enabled=0, baseline_items=0, last_item_at=stamp)
    assert _codes([feed]) == ["SOURCE_SILENT"]


def test_ignore_list():
    from aiwatcher_mcp.silence import evaluate_silence

    feed = _feed(total_items=0, baseline_items=0, last_item_at=None, name="LimX TRON1")
    assert evaluate_silence([feed], NOW, ignore={"LimX TRON1"}) == []


@pytest.mark.asyncio
async def test_push_dedupes_until_recovery(monkeypatch):
    import aiwatcher_mcp.silence as silence

    silence._pushed_silent.clear()
    alert = {"code": "SOURCE_SILENT", "message": "Feed silent", "detail": {"feed_id": 7}}
    other = {"code": "SOURCE_NEVER_PRODUCED", "message": "Other dead", "detail": {"feed_id": 8}}
    fire = AsyncMock(return_value=True)

    with (
        patch.object(silence, "check_silence", AsyncMock(return_value=[alert, other])),
        patch("aiwatcher_mcp.alerting.fire_robofang_alert", fire),
    ):
        assert await silence.push_new_silence_alerts() == ["Feed silent", "Other dead"]
        assert await silence.push_new_silence_alerts() == []
    assert fire.await_count == 1  # bundled, then deduped
    assert fire.await_args.kwargs["event"] == "SOURCE_SILENT"
    sent = fire.await_args.args[0]
    assert sent["title"] == "2 sources went silent"
    assert "- Feed silent" in sent["summary"] and "- Other dead" in sent["summary"]

    with patch.object(silence, "check_silence", AsyncMock(return_value=[other])):
        await silence.push_new_silence_alerts()
    assert 7 not in silence._pushed_silent  # recovered, may alert again later
    assert 8 in silence._pushed_silent


@pytest.mark.asyncio
async def test_failed_push_is_retried_next_run():
    import aiwatcher_mcp.silence as silence

    silence._pushed_silent.clear()
    alert = {"code": "SOURCE_SILENT", "message": "Feed silent", "detail": {"feed_id": 9}}
    with (
        patch.object(silence, "check_silence", AsyncMock(return_value=[alert])),
        patch("aiwatcher_mcp.alerting.fire_robofang_alert", AsyncMock(return_value=False)),
    ):
        assert await silence.push_new_silence_alerts() == []
    assert 9 not in silence._pushed_silent


@pytest.mark.asyncio
async def test_feed_activity_query_counts_items():
    from aiwatcher_mcp.database import get_db, get_feed_activity, upsert_item

    async with get_db() as db:
        cur = await db.execute(
            "INSERT INTO feeds(name, url, feed_type) VALUES ('Act', 'https://act.test/x', 'rss')"
        )
        await db.commit()
        fid = int(cur.lastrowid or 0)
    await upsert_item(fid, {"guid": "g1", "title": "t1", "url": "https://act.test/1"})
    await upsert_item(fid, {"guid": "g2", "title": "t2", "url": "https://act.test/2"})

    rows = {r["name"]: r for r in await get_feed_activity(28)}
    assert rows["Act"]["total_items"] == 2
    assert rows["Act"]["baseline_items"] == 2
    assert rows["Act"]["last_item_at"]
