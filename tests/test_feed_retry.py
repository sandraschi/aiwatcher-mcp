"""Auto-disabled feeds retry after a cooldown; user-disabled feeds stay off.

Regression for 2026-08-03: ~20 feeds hit a transient local error in one minute,
were auto-disabled, and nothing ever retried them.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest


async def _add_feed(name: str, enabled: int = 1, stamp: str | None = None) -> int:
    from aiwatcher_mcp.database import get_db

    async with get_db() as db:
        cur = await db.execute(
            "INSERT INTO feeds(name, url, feed_type, enabled, auto_disabled_at) VALUES (?,?,?,?,?)",
            (name, f"https://example.test/{name}.xml", "rss", enabled, stamp),
        )
        await db.commit()
        return int(cur.lastrowid or 0)


async def _feed(feed_id: int) -> dict:
    from aiwatcher_mcp.database import get_db

    async with get_db() as db, db.execute("SELECT * FROM feeds WHERE id=?", (feed_id,)) as cur:
        return dict(await cur.fetchone())


async def _fail_to_threshold(feed_id: int) -> None:
    from aiwatcher_mcp.database import FEED_AUTO_DISABLE_THRESHOLD, record_feed_failure

    for _ in range(FEED_AUTO_DISABLE_THRESHOLD - 1):
        assert await record_feed_failure(feed_id, "boom") is False
    assert await record_feed_failure(feed_id, "boom") is True


@pytest.mark.asyncio
async def test_threshold_stamps_auto_disabled_at():
    fid = await _add_feed("flaky")
    await _fail_to_threshold(fid)
    row = await _feed(fid)
    assert row["enabled"] == 0
    assert row["auto_disabled_at"]


@pytest.mark.asyncio
async def test_success_reenables_auto_disabled_feed():
    from aiwatcher_mcp.database import record_feed_success

    fid = await _add_feed("recovers")
    await _fail_to_threshold(fid)
    await record_feed_success(fid)
    row = await _feed(fid)
    assert row["enabled"] == 1
    assert row["auto_disabled_at"] is None
    assert row["consecutive_failures"] == 0


@pytest.mark.asyncio
async def test_success_keeps_user_disabled_feed_off():
    from aiwatcher_mcp.database import record_feed_success

    fid = await _add_feed("user-off", enabled=0)
    await record_feed_success(fid)
    assert (await _feed(fid))["enabled"] == 0


def test_feed_due_for_retry_timing():
    from aiwatcher_mcp.database import FEED_AUTO_RETRY_HOURS
    from aiwatcher_mcp.ingestion import feed_due_for_retry

    now = datetime(2026, 12, 6, 12, tzinfo=UTC)
    recent = (now - timedelta(hours=1)).isoformat()
    old = (now - timedelta(hours=FEED_AUTO_RETRY_HOURS + 1)).isoformat()

    assert not feed_due_for_retry({"enabled": 0, "auto_disabled_at": recent}, now)
    assert feed_due_for_retry({"enabled": 0, "auto_disabled_at": old}, now)
    # SQLite datetime('now') form written by the migration backfill (naive UTC)
    assert feed_due_for_retry({"enabled": 0, "auto_disabled_at": "2026-12-04 12:00:00"}, now)
    assert not feed_due_for_retry({"enabled": 0, "auto_disabled_at": None}, now)
    assert not feed_due_for_retry({"enabled": 1, "auto_disabled_at": old}, now)


@pytest.mark.asyncio
async def test_poll_all_feeds_retries_only_due_auto_disabled(monkeypatch):
    import aiwatcher_mcp.config as cfg_mod
    import aiwatcher_mcp.ingestion as ing
    from aiwatcher_mcp.database import get_db

    monkeypatch.setenv("ARXIV_ENABLED", "false")
    monkeypatch.setenv("READLY_ENABLED", "false")
    monkeypatch.setenv("GMAIL_ENABLED", "false")
    cfg_mod._settings = None

    async with get_db() as db:
        await db.execute("UPDATE feeds SET enabled=0, auto_disabled_at=NULL")
        await db.commit()

    old = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    fresh = datetime.now(UTC).isoformat()
    await _add_feed("on")
    await _add_feed("user-off", enabled=0)
    await _add_feed("due", enabled=0, stamp=old)
    await _add_feed("cooling", enabled=0, stamp=fresh)

    polled: list[str] = []

    async def fake_poll(feed_id: int, url: str, name: str) -> int:
        polled.append(name)
        return 0

    monkeypatch.setattr(ing, "poll_feed", fake_poll)
    try:
        await ing.poll_all_feeds()
    finally:
        cfg_mod._settings = None

    assert sorted(polled) == ["due", "on"]
