"""
Database layer - aiosqlite, schema, CRUD helpers.
Single file for scaffold; split into models/crud if it grows.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import Counter
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from difflib import SequenceMatcher
from typing import Any

import aiosqlite

from aiwatcher_mcp.config import get_settings

log = logging.getLogger(__name__)

_db_initialized = False
_init_lock = asyncio.Lock()
_db_conn: aiosqlite.Connection | None = None
_db_pool_lock = asyncio.Lock()


def clear_db_init_guard() -> None:
    """Reset idempotent init guard (tests that DROP schema must call before init_db)."""
    global _db_initialized
    _db_initialized = False


async def close_db_pool() -> None:
    """Close the shared SQLite connection (tests and shutdown)."""
    global _db_conn
    async with _db_pool_lock:
        if _db_conn is not None:
            await _db_conn.close()
            _db_conn = None


async def _get_pooled_connection() -> aiosqlite.Connection:
    global _db_conn
    cfg = get_settings()
    import os

    os.makedirs(os.path.dirname(cfg.db_path) or ".", exist_ok=True)
    async with _db_pool_lock:
        if _db_conn is None:
            # Orphan-process fix (2026-06-11, corrected 2026-08-15): aiosqlite's
            # worker thread is non-daemon by default, so interpreter shutdown
            # blocks forever on it if lifespan teardown is skipped (hard cancel,
            # EOF races, pytest session end). `connect()` returns the Connection
            # and the thread only starts when the object is awaited, so mark the
            # underlying thread daemon BEFORE awaiting (setting .daemon on the
            # Connection itself is a no-op attribute - it never reaches the thread).
            _pending = aiosqlite.connect(cfg.db_path)
            _pending._thread.daemon = True  # pyright: ignore[reportAttributeAccessIssue]
            _db_conn = await _pending
            _db_conn.row_factory = aiosqlite.Row
            await _db_conn.execute("PRAGMA journal_mode=WAL")
            await _db_conn.execute("PRAGMA foreign_keys=ON")
        return _db_conn


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS feeds (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    name                 TEXT NOT NULL,
    url                  TEXT NOT NULL UNIQUE,
    feed_type            TEXT NOT NULL DEFAULT 'rss',  -- rss | atom | email | custom
    enabled              INTEGER NOT NULL DEFAULT 1,
    last_fetched         TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_error           TEXT,
    auto_disabled_at     TEXT,  -- set only by the failure threshold; NULL = user choice
    created_at           TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS items (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    feed_id           INTEGER REFERENCES feeds(id) ON DELETE CASCADE,
    guid              TEXT NOT NULL UNIQUE,
    title             TEXT NOT NULL,
    url               TEXT UNIQUE,
    summary           TEXT,
    content_html      TEXT,
    published_at      TEXT,
    fetched_at        TEXT NOT NULL DEFAULT (datetime('now')),
    is_read           INTEGER NOT NULL DEFAULT 0,
    relevance_score   REAL,
    urgency_score     REAL,
    tags              TEXT,           -- JSON array
    distilled_at      TEXT,
    distilled_summary TEXT,
    llm_provider      TEXT,
    score_reason      TEXT,
    sent_email        INTEGER NOT NULL DEFAULT 0,
    sent_robofang     INTEGER NOT NULL DEFAULT 0,
    sent_calibre      INTEGER NOT NULL DEFAULT 0,
    truncated         INTEGER NOT NULL DEFAULT 0  -- only a teaser or headline is known
);

CREATE TABLE IF NOT EXISTS digests (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    period_from TEXT NOT NULL,
    period_to   TEXT NOT NULL,
    html_body   TEXT NOT NULL,
    text_body   TEXT NOT NULL,
    item_count  INTEGER NOT NULL DEFAULT 0,
    sent_at     TEXT,
    recipients  TEXT  -- JSON array
);

CREATE TABLE IF NOT EXISTS bundles (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT NOT NULL UNIQUE,
    topic            TEXT,
    system_prompt    TEXT NOT NULL,
    alert_threshold  REAL NOT NULL DEFAULT 8.5,
    enabled          INTEGER NOT NULL DEFAULT 1,
    created_at       TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS bundle_feeds (
    bundle_id INTEGER REFERENCES bundles(id) ON DELETE CASCADE,
    feed_id   INTEGER REFERENCES feeds(id) ON DELETE CASCADE,
    PRIMARY KEY (bundle_id, feed_id)
);

CREATE TABLE IF NOT EXISTS bundle_item_distillations (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    bundle_id         INTEGER REFERENCES bundles(id) ON DELETE CASCADE,
    item_id           INTEGER REFERENCES items(id) ON DELETE CASCADE,
    relevance_score   REAL,
    urgency_score     REAL,
    summary           TEXT,
    tags              TEXT,           -- JSON array
    reason            TEXT,
    llm_provider      TEXT,
    distilled_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(bundle_id, item_id)
);

-- FTS5 virtual table for full-text search over items
CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
    title,
    summary,
    distilled_summary,
    content=items,
    content_rowid=id
);

-- Triggers to keep FTS index in sync
CREATE TRIGGER IF NOT EXISTS items_fts_insert
AFTER INSERT ON items BEGIN
    INSERT INTO items_fts(rowid, title, summary, distilled_summary)
    VALUES (new.id, new.title, coalesce(new.summary,''), coalesce(new.distilled_summary,''));
END;

CREATE TRIGGER IF NOT EXISTS items_fts_update
AFTER UPDATE ON items BEGIN
    INSERT INTO items_fts(items_fts, rowid, title, summary, distilled_summary)
    VALUES ('delete', old.id, old.title, coalesce(old.summary,''), coalesce(old.distilled_summary,''));
    INSERT INTO items_fts(rowid, title, summary, distilled_summary)
    VALUES (new.id, new.title, coalesce(new.summary,''), coalesce(new.distilled_summary,''));
END;

CREATE TRIGGER IF NOT EXISTS items_fts_delete
AFTER DELETE ON items BEGIN
    INSERT INTO items_fts(items_fts, rowid, title, summary, distilled_summary)
    VALUES ('delete', old.id, old.title, coalesce(old.summary,''), coalesce(old.distilled_summary,''));
END;

CREATE INDEX IF NOT EXISTS idx_items_feed    ON items(feed_id);
CREATE INDEX IF NOT EXISTS idx_items_fetched ON items(fetched_at DESC);
CREATE INDEX IF NOT EXISTS idx_items_urgency ON items(urgency_score DESC);
CREATE INDEX IF NOT EXISTS idx_items_read    ON items(is_read);
CREATE INDEX IF NOT EXISTS idx_items_url     ON items(url);
"""

DEFAULT_FEEDS = [
    ("Alpha Signal", "newsletter@alphasignal.ai", "email"),
    ("The Decoder", "https://the-decoder.com/feed/", "rss"),
    ("Import AI (Jack Clark)", "https://importai.substack.com/feed", "rss"),
    (
        "AI News (Reuters)",
        "https://news.google.com/rss/search?q=site:reuters.com+technology&hl=en-US&gl=US&ceid=US:en",
        "rss",
    ),
    ("HN / AI/ML", "https://hnrss.org/newest?q=AI+machine+learning&points=50", "rss"),
    (
        "Anthropic Blog",
        "https://news.google.com/rss/search?q=site:anthropic.com/news+OR+site:anthropic.com/research&hl=en-US&gl=US&ceid=US:en",
        "rss",
    ),
    ("OpenAI Blog", "https://openai.com/blog/rss.xml", "rss"),
    ("Google DeepMind", "https://deepmind.google/blog/rss.xml", "rss"),
    ("Google AI Blog", "https://blog.google/technology/ai/rss/", "rss"),
    ("MIT Tech Review AI", "https://www.technologyreview.com/feed/", "rss"),
    ("MIT News AI", "https://news.mit.edu/rss/topic/artificial-intelligence2", "rss"),
    ("VentureBeat AI", "https://venturebeat.com/category/ai/feed/", "rss"),
    ("Wired AI", "https://www.wired.com/feed/tag/ai/latest/rss", "rss"),
    # -- Fleet dev tools --
    ("Zed Releases", "https://github.com/zed-industries/zed/releases.atom", "rss"),
    ("opencode Releases", "https://github.com/opencode-ai/opencode/releases.atom", "rss"),
    ("astral-sh/ruff Releases", "https://github.com/astral-sh/ruff/releases.atom", "rss"),
    ("astral-sh/uv Releases", "https://github.com/astral-sh/uv/releases.atom", "rss"),
    ("oven-sh/bun Releases", "https://github.com/oven-sh/bun/releases.atom", "rss"),
    ("biomejs/biome Releases", "https://github.com/biomejs/biome/releases.atom", "rss"),
    ("tauri Releases", "https://github.com/tauri-apps/tauri/releases.atom", "rss"),
    ("ruff Releases", "https://github.com/astral-sh/ruff/releases.atom", "rss"),
    # -- Fleet apps --
    ("rustdesk Releases", "https://github.com/rustdesk/rustdesk/releases.atom", "rss"),
    (
        "rustdesk-server Releases",
        "https://github.com/rustdesk/rustdesk-server/releases.atom",
        "rss",
    ),
    ("calibre Releases", "https://github.com/kovidgoyal/calibre/releases.atom", "rss"),
    ("FreeCAD Releases", "https://github.com/FreeCAD/FreeCAD/releases.atom", "rss"),
    ("KiCad Releases", "https://github.com/KiCad/kicad-source-mirror/releases.atom", "rss"),
    ("blender Releases", "https://github.com/blender/blender/releases.atom", "rss"),
    # -- AI/ML models --
    (
        "DeepSeek awesome-deepseek-integration",
        "https://github.com/deepseek-ai/awesome-deepseek-integration/releases.atom",
        "rss",
    ),
    ("Google Gemma Releases", "https://github.com/google/gemma_pytorch/releases.atom", "rss"),
    ("ollama Releases", "https://github.com/ollama/ollama/releases.atom", "rss"),
    ("llama.cpp Releases", "https://github.com/ggml-ai/llama.cpp/releases.atom", "rss"),
    # -- Agent skills ecosystem --
    ("addyosmani/agent-skills", "https://github.com/addyosmani/agent-skills/releases.atom", "rss"),
    (
        "sickn33/agentic-awesome-skills",
        "https://github.com/sickn33/agentic-awesome-skills/releases.atom",
        "rss",
    ),
    (
        "nextlevelbuilder/ui-ux-pro-max-skill",
        "https://github.com/nextlevelbuilder/ui-ux-pro-max-skill/releases.atom",
        "rss",
    ),
]

#: After this many consecutive failures a feed is auto-disabled.
FEED_AUTO_DISABLE_THRESHOLD = 5
# Auto-disabled feeds get one retry per window so a transient outage (DNS,
# CA bundle, 502) cannot silence a source forever. 2026-08-03: ~20 feeds died
# in one minute from a local Errno 2 and stayed off for four months.
FEED_AUTO_RETRY_HOURS = 24


@asynccontextmanager
async def get_db():
    yield await _get_pooled_connection()


async def init_db() -> None:
    global _db_initialized
    async with _init_lock:
        if _db_initialized:
            return
        async with get_db() as db:
            await db.executescript(SCHEMA)
            await db.commit()

            # Simple schema migrations for 'feeds' table
            try:
                await db.execute(
                    "ALTER TABLE feeds ADD COLUMN consecutive_failures INTEGER NOT NULL DEFAULT 0"
                )
                await db.execute("ALTER TABLE feeds ADD COLUMN last_error TEXT")
                await db.commit()
                log.info("Migrated feeds table: added consecutive_failures and last_error")
            except aiosqlite.OperationalError:
                pass

            try:
                await db.execute("ALTER TABLE feeds ADD COLUMN auto_disabled_at TEXT")
                # Feeds the failure counter switched off before this column existed
                # become eligible for the cooldown retry.
                await db.execute(
                    "UPDATE feeds SET auto_disabled_at=datetime('now') "
                    "WHERE enabled=0 AND consecutive_failures>=?",
                    (FEED_AUTO_DISABLE_THRESHOLD,),
                )
                await db.commit()
                log.info("Migrated feeds table: added auto_disabled_at")
            except aiosqlite.OperationalError:
                pass

            # Simple schema migrations for 'items' table
            columns_to_add = [
                ("llm_provider", "TEXT"),
                ("score_reason", "TEXT"),
                ("sent_email", "INTEGER NOT NULL DEFAULT 0"),
                ("sent_robofang", "INTEGER NOT NULL DEFAULT 0"),
                ("sent_calibre", "INTEGER NOT NULL DEFAULT 0"),
                ("truncated", "INTEGER NOT NULL DEFAULT 0"),
            ]

            for col_name, col_def in columns_to_add:
                try:
                    await db.execute(f"ALTER TABLE items ADD COLUMN {col_name} {col_def}")
                    await db.commit()
                    log.info("Migrated items table: added %s", col_name)
                except aiosqlite.OperationalError:
                    pass

            # Seed default feeds if table is empty
            async with db.execute("SELECT COUNT(*) FROM feeds") as cur:
                _row = await cur.fetchone()
                count = _row[0] if _row else 0
            if count == 0:
                await db.executemany(
                    "INSERT OR IGNORE INTO feeds(name, url, feed_type) VALUES (?,?,?)",
                    DEFAULT_FEEDS,
                )
                await db.commit()
                log.info("Seeded %d default feeds", len(DEFAULT_FEEDS))

            # Bundle Migration: Create 'Sandra's AI Research' as the default bundle
            async with db.execute(
                "SELECT id FROM bundles WHERE name='Sandra''s AI Research'"
            ) as cur:
                bundle_row = await cur.fetchone()

            if not bundle_row:
                from aiwatcher_mcp.distillation import SANDRA_SYSTEM

                cur = await db.execute(
                    "INSERT INTO bundles(name, topic, system_prompt) VALUES (?,?,?)",
                    ("Sandra's AI Research", "Artificial Intelligence", SANDRA_SYSTEM),
                )
                bundle_id = cur.lastrowid
                await db.commit()
                log.info("Created default bundle: Sandra's AI Research (id=%d)", bundle_id)

                await db.execute(
                    "INSERT OR IGNORE INTO bundle_feeds (bundle_id, feed_id) SELECT ?, id FROM feeds",
                    (bundle_id,),
                )

                await db.execute(
                    """INSERT OR IGNORE INTO bundle_item_distillations
                       (bundle_id, item_id, relevance_score, urgency_score, summary, tags, reason, llm_provider, distilled_at)
                       SELECT ?, id, relevance_score, urgency_score, distilled_summary, tags, score_reason, llm_provider, distilled_at
                       FROM items WHERE distilled_at IS NOT NULL""",
                    (bundle_id,),
                )
                await db.commit()
                log.info("Migrated existing item distillations to default bundle")

            await ensure_fleet_bundle_presets(db)

        _db_initialized = True


async def ensure_fleet_bundle_presets(db: aiosqlite.Connection | None = None) -> dict[str, int]:
    """Idempotently seed fleet-maintained bundles and link feeds (existing DBs + fresh)."""
    from aiwatcher_mcp.bundle_presets import FLEET_BUNDLE_PRESETS

    created_bundles = 0
    linked_feeds = 0

    async def _run(conn: aiosqlite.Connection) -> tuple[int, int]:
        nonlocal created_bundles, linked_feeds
        for preset in FLEET_BUNDLE_PRESETS:
            bundle_meta = preset["bundle"]
            name = str(bundle_meta["name"])
            topic = str(bundle_meta.get("topic") or "")
            system_prompt = str(bundle_meta["system_prompt"])
            alert_threshold = float(bundle_meta.get("alert_threshold", 8.5))

            feed_ids: list[int] = []
            for feed_name, url, feed_type in preset["feeds"]:
                await conn.execute(
                    "INSERT OR IGNORE INTO feeds(name, url, feed_type) VALUES (?,?,?)",
                    (feed_name, url, feed_type),
                )
                async with conn.execute("SELECT id FROM feeds WHERE url=?", (url,)) as cur:
                    row = await cur.fetchone()
                if row:
                    feed_ids.append(int(row[0]))

            async with conn.execute("SELECT id FROM bundles WHERE name=?", (name,)) as cur:
                bundle_row = await cur.fetchone()

            if bundle_row:
                bundle_id = int(bundle_row[0])
                await conn.execute(
                    """UPDATE bundles
                       SET topic=?, system_prompt=?, alert_threshold=?, enabled=1
                       WHERE id=?""",
                    (topic, system_prompt, alert_threshold, bundle_id),
                )
            else:
                cur = await conn.execute(
                    """INSERT INTO bundles(name, topic, system_prompt, alert_threshold)
                       VALUES (?,?,?,?)""",
                    (name, topic, system_prompt, alert_threshold),
                )
                bundle_id = int(cur.lastrowid or 0)
                created_bundles += 1
                log.info("Created fleet bundle preset: %s (id=%d)", name, bundle_id)

            for feed_id in feed_ids:
                await conn.execute(
                    "INSERT OR IGNORE INTO bundle_feeds (bundle_id, feed_id) VALUES (?,?)",
                    (bundle_id, feed_id),
                )
                linked_feeds += 1

        await conn.commit()
        return created_bundles, linked_feeds

    if db is not None:
        await _run(db)
    else:
        async with get_db() as conn:
            await _run(conn)

    return {"bundles_created": created_bundles, "feed_links_touched": linked_feeds}


# ── Feed health ────────────────────────────────────────────────────────────────


async def record_feed_success(feed_id: int) -> None:
    """Reset failure counter and update last_fetched timestamp."""
    async with get_db() as db:
        await db.execute(
            """UPDATE feeds
               SET last_fetched=?, consecutive_failures=0, last_error=NULL,
                   enabled=CASE WHEN auto_disabled_at IS NOT NULL THEN 1 ELSE enabled END,
                   auto_disabled_at=NULL
               WHERE id=?""",
            (datetime.now(UTC).isoformat(), feed_id),
        )
        await db.commit()


async def record_feed_failure(feed_id: int, error: str) -> bool:
    """
    Increment consecutive_failures counter, store last_error.
    Auto-disables the feed if threshold is exceeded.
    Returns True if the feed was auto-disabled.
    """
    async with get_db() as db:
        await db.execute(
            """UPDATE feeds
               SET consecutive_failures = consecutive_failures + 1,
                   last_error = ?
               WHERE id=?""",
            (error[:500], feed_id),
        )
        await db.commit()

        async with db.execute(
            "SELECT consecutive_failures FROM feeds WHERE id=?", (feed_id,)
        ) as cur:
            row = await cur.fetchone()
            failures = row[0] if row else 0

        if failures >= FEED_AUTO_DISABLE_THRESHOLD:
            await db.execute(
                "UPDATE feeds SET enabled=0, auto_disabled_at=? WHERE id=?",
                (datetime.now(UTC).isoformat(), feed_id),
            )
            await db.commit()
            log.warning("Feed id=%d auto-disabled after %d consecutive failures", feed_id, failures)
            return True
    return False


# ── Items ──────────────────────────────────────────────────────────────────────


async def is_item_stored(guid: str, url: str | None) -> bool:
    """True if upsert_item would reject this item as a guid or url duplicate."""
    async with (
        get_db() as db,
        db.execute("SELECT 1 FROM items WHERE guid=? OR url=? LIMIT 1", (guid, url)) as cur,
    ):
        return await cur.fetchone() is not None


async def upsert_item(feed_id: int, item: dict[str, Any]) -> bool:
    """
    Insert item if new (by guid or url). Returns True if inserted.
    Deduplicates on both guid (UNIQUE) and url (UNIQUE) to catch
    cross-feed duplicates where the same story appears on multiple sources.
    """
    async with get_db() as db:
        # Check url-based duplicate before attempting insert
        url = item.get("url")
        if url:
            async with db.execute("SELECT id FROM items WHERE url=?", (url,)) as cur:
                if await cur.fetchone():
                    return False

        try:
            if item.get("urgency_score") is not None:
                await db.execute(
                    """
                    INSERT INTO items (feed_id, guid, title, url, summary,
                        content_html, published_at, tags, truncated,
                        urgency_score, relevance_score, distilled_at, distilled_summary)
                    VALUES (:feed_id, :guid, :title, :url, :summary,
                        :content_html, :published_at, :tags, :truncated,
                        :urgency_score, :relevance_score, :distilled_at, :distilled_summary)
                    """,
                    {
                        "feed_id": feed_id,
                        "guid": item["guid"],
                        "title": item.get("title", ""),
                        "url": url,
                        "summary": item.get("summary"),
                        "content_html": item.get("content_html"),
                        "published_at": item.get("published_at"),
                        "tags": json.dumps(item.get("tags", [])),
                        "truncated": int(bool(item.get("truncated"))),
                        "urgency_score": item.get("urgency_score"),
                        "relevance_score": item.get("relevance_score"),
                        "distilled_at": item.get("distilled_at"),
                        "distilled_summary": item.get("distilled_summary"),
                    },
                )
            else:
                await db.execute(
                    """
                    INSERT INTO items (feed_id, guid, title, url, summary,
                        content_html, published_at, tags, truncated)
                    VALUES (:feed_id, :guid, :title, :url, :summary,
                        :content_html, :published_at, :tags, :truncated)
                    """,
                    {
                        "feed_id": feed_id,
                        "guid": item["guid"],
                        "title": item.get("title", ""),
                        "url": url,
                        "summary": item.get("summary"),
                        "content_html": item.get("content_html"),
                        "published_at": item.get("published_at"),
                        "tags": json.dumps(item.get("tags", [])),
                        "truncated": int(bool(item.get("truncated"))),
                    },
                )
            await db.commit()
            return True
        except aiosqlite.IntegrityError:
            return False


async def get_undistilled_items(limit: int = 100) -> list[dict]:
    async with (
        get_db() as db,
        db.execute(
            """SELECT i.*, f.name as feed_name FROM items i
               JOIN feeds f ON f.id = i.feed_id
               WHERE i.distilled_at IS NULL
               ORDER BY i.fetched_at DESC LIMIT ?""",
            (limit,),
        ) as cur,
    ):
        rows = await cur.fetchall()
        return [dict(r) for r in rows]


async def update_item_scores(
    item_id: int,
    relevance: float,
    urgency: float,
    summary: str,
    tags: list[str],
    llm_provider: str = "",
    score_reason: str = "",
) -> None:
    async with get_db() as db:
        await db.execute(
            """UPDATE items
               SET relevance_score=?, urgency_score=?,
                   distilled_summary=?, tags=?, distilled_at=?,
                   llm_provider=?, score_reason=?
               WHERE id=?""",
            (
                relevance,
                urgency,
                summary,
                json.dumps(tags),
                datetime.now(UTC).isoformat(),
                llm_provider,
                score_reason,
                item_id,
            ),
        )
        await db.commit()


async def get_alert_candidates(threshold: float, max_age_hours: int | None = None) -> list[dict]:
    """Unalerted items whose own score (fleet events, inbox) reaches the threshold.

    Bundle scores are left out on purpose: none of those items is marked sent_robofang, so
    including them would page the whole backlog at once. surge_fanout pushes them when scored.
    """
    query = """SELECT i.*, f.name as feed_name FROM items i
               JOIN feeds f ON f.id = i.feed_id
               WHERE i.urgency_score >= ? AND i.sent_robofang = 0"""
    params: list[Any] = [threshold]
    if max_age_hours:
        query += " AND i.fetched_at >= datetime('now', ?)"
        params.append(f"-{int(max_age_hours)} hours")
    query += " ORDER BY i.urgency_score DESC"
    async with get_db() as db, db.execute(query, params) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def mark_sent_robofang_by_guid(guid: str) -> None:
    async with get_db() as db:
        await db.execute("UPDATE items SET sent_robofang=1 WHERE guid=?", (guid,))
        await db.commit()


async def get_feed_activity(baseline_days: int) -> list[dict]:
    """Per-feed item counts and last item time, for the silence detector."""
    async with (
        get_db() as db,
        db.execute(
            """SELECT f.id, f.name, f.feed_type, f.enabled, f.auto_disabled_at,
                      f.created_at, f.last_fetched,
                      COUNT(i.id) AS total_items,
                      MAX(i.fetched_at) AS last_item_at,
                      SUM(CASE WHEN i.fetched_at >= datetime('now', ?) THEN 1 ELSE 0 END)
                          AS baseline_items
               FROM feeds f LEFT JOIN items i ON i.feed_id = f.id
               GROUP BY f.id""",
            (f"-{int(baseline_days)} days",),
        ) as cur,
    ):
        return [dict(r) for r in await cur.fetchall()]


async def mark_sent_robofang(item_id: int) -> None:
    async with get_db() as db:
        await db.execute("UPDATE items SET sent_robofang=1 WHERE id=?", (item_id,))
        await db.commit()


async def mark_items_sent_calibre(item_ids: list[int]) -> None:
    if not item_ids:
        return
    placeholders = ",".join("?" * len(item_ids))
    async with get_db() as db:
        await db.execute(
            f"UPDATE items SET sent_calibre=1 WHERE id IN ({placeholders})",
            item_ids,
        )
        await db.commit()


# ── Effective scores ──────────────────────────────────────────────────────────

# The one rule for "the score of an item". Scores live in two places: items (set by the
# sender, e.g. fleet events) and bundle_item_distillations (one row per bundle, set by
# distill_items). The candidate with the highest urgency wins and supplies every score
# field; ties go to the item's own score, then to relevance, then to the latest.
# Disabled bundles do not count.
# get_alert_candidates deliberately does not use this, see there.
BEST_SCORES_CTE = """best AS (
    SELECT * FROM (
        SELECT c.*, ROW_NUMBER() OVER (
            PARTITION BY item_id
            ORDER BY urgency_score DESC, own DESC, relevance_score DESC, distilled_at DESC
        ) AS pos
        FROM (
            SELECT id AS item_id, 1 AS own, relevance_score, urgency_score,
                   distilled_summary AS summary, score_reason AS reason, llm_provider, distilled_at
            FROM items WHERE urgency_score IS NOT NULL
            UNION ALL
            SELECT bid.item_id, 0, bid.relevance_score, bid.urgency_score,
                   bid.summary, bid.reason, bid.llm_provider, bid.distilled_at
            FROM bundle_item_distillations bid
            JOIN bundles b ON b.id = bid.bundle_id AND b.enabled = 1
            WHERE bid.urgency_score IS NOT NULL
        ) c
    ) WHERE pos = 1
)"""

# items column -> column of the score source (the best CTE or bundle_item_distillations)
_SCORE_FIELDS = {
    "relevance_score": "relevance_score",
    "urgency_score": "urgency_score",
    "distilled_summary": "summary",
    "score_reason": "reason",
    "llm_provider": "llm_provider",
    "distilled_at": "distilled_at",
}


def _score_columns(source: str) -> str:
    """SELECT list of a score source under names that cannot collide with i.*."""
    return ", ".join(f"{source}.{col} AS best_{field}" for field, col in _SCORE_FIELDS.items())


def _with_scores(row: aiosqlite.Row) -> dict:
    """Row selected with i.* and _score_columns -> item dict carrying those scores."""
    item = dict(row)
    for field in _SCORE_FIELDS:
        item[field] = item.pop(f"best_{field}")
    return item


async def get_recent_items(
    hours: int = 24,
    limit: int = 50,
    offset: int = 0,
    feed_id: int | None = None,
    feed_type: str | None = None,
    exclude_feed_ids: list[int] | None = None,
) -> list[dict]:
    feed_clause = "AND i.feed_id = ? " if feed_id is not None else ""
    feed_type_clause = "AND f.feed_type = ? " if feed_type else ""
    exclude_clause = ""
    params: list = [f"-{hours} hours"]
    if feed_id is not None:
        params.append(feed_id)
    if feed_type:
        params.append(feed_type)
    if exclude_feed_ids:
        placeholders = ",".join("?" * len(exclude_feed_ids))
        exclude_clause = f"AND i.feed_id NOT IN ({placeholders}) "
        params.extend(exclude_feed_ids)
    params.extend([limit, max(offset, 0)])
    async with (
        get_db() as db,
        db.execute(
            f"""WITH {BEST_SCORES_CTE}
               SELECT i.*, f.name as feed_name, f.feed_type as feed_type, {_score_columns("best")}
               FROM items i
               JOIN feeds f ON f.id = i.feed_id
               LEFT JOIN best ON best.item_id = i.id
               WHERE i.fetched_at >= datetime('now', ?)
               {feed_clause}
               {feed_type_clause}
               {exclude_clause}
               ORDER BY COALESCE(best.urgency_score, 0) DESC, i.fetched_at DESC
               LIMIT ? OFFSET ?""",
            params,
        ) as cur,
    ):
        return [_with_scores(r) for r in await cur.fetchall()]


async def get_bundle_recent_items(bundle_id: int, hours: int = 24, limit: int = 50) -> list[dict]:
    """Get items and their scores for a specific bundle."""
    async with (
        get_db() as db,
        db.execute(
            f"""SELECT i.*, f.name as feed_name, {_score_columns("bid")},
                  bid.tags as bundle_tags
           FROM items i
           JOIN feeds f ON f.id = i.feed_id
           JOIN bundle_item_distillations bid ON bid.item_id = i.id
           WHERE bid.bundle_id = ? AND i.fetched_at >= datetime('now', ?)
           ORDER BY bid.urgency_score DESC, i.fetched_at DESC
           LIMIT ?""",
            (bundle_id, f"-{hours} hours", limit),
        ) as cur,
    ):
        return [_with_scores(r) for r in await cur.fetchall()]


async def get_feeds() -> list[dict]:
    async with get_db() as db, db.execute("SELECT * FROM feeds ORDER BY name") as cur:
        return [dict(r) for r in await cur.fetchall()]


# ── Bundles ────────────────────────────────────────────────────────────────────


async def get_bundles(enabled_only: bool = False) -> list[dict]:
    query = "SELECT * FROM bundles"
    if enabled_only:
        query += " WHERE enabled=1"
    query += " ORDER BY name"
    async with get_db() as db, db.execute(query) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def get_bundle_feeds(bundle_id: int) -> list[dict]:
    async with (
        get_db() as db,
        db.execute(
            """SELECT f.* FROM feeds f
           JOIN bundle_feeds bf ON bf.feed_id = f.id
           WHERE bf.bundle_id = ?""",
            (bundle_id,),
        ) as cur,
    ):
        return [dict(r) for r in await cur.fetchall()]


async def add_bundle(name: str, topic: str, system_prompt: str) -> int:
    async with get_db() as db:
        cur = await db.execute(
            "INSERT INTO bundles(name, topic, system_prompt) VALUES (?,?,?)",
            (name, topic, system_prompt),
        )
        await db.commit()
        return int(cur.lastrowid or 0)


async def link_feed_to_bundle(feed_id: int, bundle_id: int) -> None:
    async with get_db() as db:
        await db.execute(
            "INSERT OR IGNORE INTO bundle_feeds(bundle_id, feed_id) VALUES (?,?)",
            (bundle_id, feed_id),
        )
        await db.commit()


async def get_undistilled_bundle_items(limit: int = 50) -> list[dict]:
    """
    Find items that need distillation for specific bundles.
    Returns list of (item_dict, bundle_dict).
    """
    async with (
        get_db() as db,
        db.execute(
            """SELECT i.*, f.name as feed_name, b.id as bundle_id, b.name as bundle_name, b.system_prompt as bundle_prompt
           FROM items i
           JOIN feeds f ON f.id = i.feed_id
           JOIN bundle_feeds bf ON bf.feed_id = f.id
           JOIN bundles b ON b.id = bf.bundle_id
           LEFT JOIN bundle_item_distillations bid ON bid.item_id = i.id AND bid.bundle_id = b.id
           WHERE b.enabled = 1 AND bid.id IS NULL
             AND (i.tags IS NULL OR i.tags = '[]' OR NOT EXISTS (
                 SELECT 1 FROM json_each(i.tags) WHERE value = 'spam'
             ))
           ORDER BY i.fetched_at DESC LIMIT ?""",
            (limit,),
        ) as cur,
    ):
        rows = await cur.fetchall()
        return [dict(r) for r in rows]


async def update_bundle_item_scores(
    bundle_id: int,
    item_id: int,
    relevance: float,
    urgency: float,
    summary: str,
    tags: list[str],
    reason: str = "",
    llm_provider: str = "",
) -> None:
    async with get_db() as db:
        await db.execute(
            """INSERT INTO bundle_item_distillations
               (bundle_id, item_id, relevance_score, urgency_score, summary, tags, reason, llm_provider)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(bundle_id, item_id) DO UPDATE SET
                   relevance_score=excluded.relevance_score,
                   urgency_score=excluded.urgency_score,
                   summary=excluded.summary,
                   tags=excluded.tags,
                   reason=excluded.reason,
                   llm_provider=excluded.llm_provider,
                   distilled_at=datetime('now')""",
            (
                bundle_id,
                item_id,
                relevance,
                urgency,
                summary,
                json.dumps(tags),
                reason,
                llm_provider,
            ),
        )
        await db.commit()


async def get_stats() -> dict:
    async with get_db() as db:
        async with db.execute("SELECT COUNT(*) FROM feeds WHERE enabled=1") as c:
            _row = await c.fetchone()
            feeds = _row[0] if _row else 0
        async with db.execute("SELECT COUNT(*) FROM items") as c:
            _row = await c.fetchone()
            total = _row[0] if _row else 0
        async with db.execute("SELECT COUNT(*) FROM items WHERE is_read=0") as c:
            _row = await c.fetchone()
            unread = _row[0] if _row else 0
        async with db.execute(
            f"WITH {BEST_SCORES_CTE} SELECT COUNT(*) FROM best WHERE urgency_score >= 8.5"
        ) as c:
            _row = await c.fetchone()
            critical = _row[0] if _row else 0
        async with db.execute(
            "SELECT COUNT(*) FROM items WHERE fetched_at >= datetime('now', '-24 hours')"
        ) as c:
            _row = await c.fetchone()
            today = _row[0] if _row else 0
        async with db.execute(
            "SELECT COUNT(*) FROM feeds WHERE consecutive_failures > 0 AND enabled=1"
        ) as c:
            _row = await c.fetchone()
            degraded = _row[0] if _row else 0
        return {
            "active_feeds": feeds,
            "total_items": total,
            "unread_items": unread,
            "critical_items": critical,
            "items_last_24h": today,
            "degraded_feeds": degraded,
        }


# ── Bundle health ──────────────────────────────────────────────────────────────


async def get_bundle_stats(bundle_id: int) -> dict | None:
    """Per-bundle metrics: scored items, avg urgency, top tags, feed contributions."""
    async with get_db() as db:
        async with db.execute(
            "SELECT id, name, topic, enabled, created_at FROM bundles WHERE id=?",
            (bundle_id,),
        ) as cur:
            bundle = await cur.fetchone()
            if bundle is None:
                return None
            if not bundle:
                return None

        async with db.execute(
            """SELECT COUNT(*) as scored,
                      COALESCE(AVG(urgency_score), 0) as avg_urgency,
                      COALESCE(AVG(relevance_score), 0) as avg_relevance,
                      MAX(distilled_at) as last_distilled
               FROM bundle_item_distillations WHERE bundle_id=?""",
            (bundle_id,),
        ) as cur:
            row = await cur.fetchone()
        stats = dict(row) if row is not None else {}

        async with db.execute(
            """SELECT tags FROM bundle_item_distillations
               WHERE bundle_id=? AND tags IS NOT NULL ORDER BY distilled_at DESC LIMIT 500""",
            (bundle_id,),
        ) as cur:
            tag_counts: dict[str, int] = {}
            async for r in cur:
                for tag in json.loads(r["tags"] or "[]"):
                    tag_counts[tag] = tag_counts.get(tag, 0) + 1
            top_tags = sorted(tag_counts, key=lambda t: tag_counts.get(t, 0), reverse=True)[:10]

        async with db.execute(
            """SELECT f.name, f.id as feed_id,
                      COUNT(bid.id) as items,
                      COALESCE(AVG(bid.urgency_score), 0) as avg_urgency
               FROM feeds f
               JOIN bundle_feeds bf ON bf.feed_id = f.id
               LEFT JOIN items i ON i.feed_id = f.id
               LEFT JOIN bundle_item_distillations bid ON bid.item_id = i.id
                   AND bid.bundle_id = ?
               WHERE bf.bundle_id = ?
               GROUP BY f.id
               ORDER BY items DESC LIMIT 10""",
            (bundle_id, bundle_id),
        ) as cur:
            source_feeds = [dict(r) for r in await cur.fetchall()]

        return {
            "bundle_id": bundle["id"],
            "name": bundle["name"],
            "topic": bundle["topic"],
            "enabled": bool(bundle["enabled"]),
            "items_scored": stats.get("scored", 0),
            "avg_urgency": round(stats.get("avg_urgency", 0), 1),
            "avg_relevance": round(stats.get("avg_relevance", 0), 1),
            "last_distilled": stats.get("last_distilled"),
            "top_tags": top_tags,
            "source_feeds": source_feeds,
        }


# ── Cross-feed dedup ─────────────────────────────────────────────────────────


_SIMILARITY_THRESHOLD = 0.85


def _ratio_at_least(a: str, a_chars: Counter[str], b: str, floor: float) -> float:
    """SequenceMatcher ratio of a and b, or 0.0 if it cannot reach floor.

    ratio() is roughly quadratic. Text length and shared character counts are both
    upper bounds on it and cost almost nothing, so they rule out most pairs first.
    """
    total = len(a) + len(b)
    if not total:
        return 1.0
    if 2.0 * min(len(a), len(b)) / total < floor:
        return 0.0
    if 2.0 * (a_chars & Counter(b)).total() / total < floor:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _best_similar_row(title: str, summary: str | None, rows: list[dict]) -> dict | None:
    """Most similar row by title or title+summary, if it reaches the threshold."""
    norm_title = title.lower().strip()
    norm_body = f"{title} {summary or ''}".lower().strip()
    title_chars = Counter(norm_title)
    body_chars = Counter(norm_body)
    best_score = 0.0
    best_match = None
    for row in rows:
        existing_title = (row["title"] or "").lower().strip()
        existing_body = f"{row['title']} {row['summary'] or ''}".lower().strip()
        floor = max(best_score, _SIMILARITY_THRESHOLD)
        ratio = max(
            _ratio_at_least(norm_title, title_chars, existing_title, floor),
            _ratio_at_least(norm_body, body_chars, existing_body, floor),
        )
        if ratio >= _SIMILARITY_THRESHOLD and ratio > best_score:
            best_score = ratio
            best_match = row
    return best_match


async def _find_similar_item(
    title: str,
    exclude_feed_id: int,
    summary: str | None = None,
) -> dict | None:
    """Find duplicate-ish items (title and/or title+summary) within 48h."""
    async with (
        get_db() as db,
        db.execute(
            """SELECT id, title, summary, url, feed_id, fetched_at
           FROM items
           WHERE feed_id != ? AND fetched_at >= datetime('now', '-48 hours')
           ORDER BY fetched_at DESC""",
            (exclude_feed_id,),
        ) as cur,
    ):
        rows = [dict(row) for row in await cur.fetchall()]
    if not rows:
        return None
    # BUG-132: CPU-bound (seconds on long summaries), so never on the event loop.
    return await asyncio.to_thread(_best_similar_row, title, summary, rows)


# ── Digest persistence ─────────────────────────────────────────────────────────


async def save_digest(
    html_body: str,
    text_body: str,
    item_count: int,
    period_hours: int = 24,
    recipients: list[str] | None = None,
) -> int:
    """Persist a generated digest to the digests table. Returns new digest id."""
    now = datetime.now(UTC)
    from datetime import timedelta

    period_from = (now - timedelta(hours=period_hours)).isoformat()
    period_to = now.isoformat()

    async with get_db() as db:
        cur = await db.execute(
            """INSERT INTO digests
               (period_from, period_to, html_body, text_body, item_count, recipients)
               VALUES (?,?,?,?,?,?)""",
            (
                period_from,
                period_to,
                html_body,
                text_body,
                item_count,
                json.dumps(recipients or []),
            ),
        )
        await db.commit()
        log.info("Digest saved: id=%d (%d items)", cur.lastrowid, item_count)
        return int(cur.lastrowid or 0)


async def mark_digest_sent(digest_id: int) -> None:
    async with get_db() as db:
        await db.execute(
            "UPDATE digests SET sent_at=? WHERE id=?",
            (datetime.now(UTC).isoformat(), digest_id),
        )
        await db.commit()


async def get_recent_digests(limit: int = 10) -> list[dict]:
    async with (
        get_db() as db,
        db.execute(
            """SELECT id, created_at, period_from, period_to, item_count, sent_at
           FROM digests ORDER BY created_at DESC LIMIT ?""",
            (limit,),
        ) as cur,
    ):
        return [dict(r) for r in await cur.fetchall()]


async def get_digest_by_id(digest_id: int) -> dict | None:
    """Full digest row (subject is derived from period; body included)."""
    async with (
        get_db() as db,
        db.execute("SELECT * FROM digests WHERE id=?", (digest_id,)) as cur,
    ):
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_cached_digest(hours: int, ttl_minutes: int) -> dict[str, Any] | None:
    """Return the newest digest body if generated within ttl_minutes (skip LLM regen)."""
    if ttl_minutes <= 0:
        return None
    async with (
        get_db() as db,
        db.execute(
            """SELECT html_body, text_body, item_count, period_from, period_to
           FROM digests
           WHERE datetime(created_at) >= datetime('now', ?)
           ORDER BY created_at DESC LIMIT 1""",
            (f"-{ttl_minutes} minutes",),
        ) as cur,
    ):
        row = await cur.fetchone()
    if not row or not (row["html_body"] or row["text_body"]):
        return None
    count = row["item_count"] or 0
    return {
        "subject": f"AIWatcher Daily Digest - {datetime.now(UTC).strftime('%Y-%m-%d')} (cached, {count} items)",
        "html_body": row["html_body"] or "",
        "text_body": row["text_body"] or "",
        "item_count": count,
        "_cached": True,
        "period_from": row["period_from"],
        "period_to": row["period_to"],
    }


# ── Retention / expiry ────────────────────────────────────────────────────────


async def expire_old_items(retention_days: int = 90) -> int:
    """
    Delete items older than retention_days, EXCEPT those with urgency_score >= 8.5
    (critical items are kept permanently).
    Returns count of deleted rows.
    """
    async with get_db() as db:
        cur = await db.execute(
            f"""DELETE FROM items
               WHERE fetched_at < datetime('now', ?)
               AND id NOT IN (
                   WITH {BEST_SCORES_CTE} SELECT item_id FROM best WHERE urgency_score >= 8.5
               )""",
            (f"-{retention_days} days",),
        )
        await db.commit()
        deleted = cur.rowcount
        if deleted:
            log.info("Retention: deleted %d items older than %d days", deleted, retention_days)
        return deleted


# ── Full-text search ──────────────────────────────────────────────────────────


def fts_phrase_query(query: str) -> str:
    """Plain user text -> FTS5 query: each whitespace word a quoted phrase, implicitly ANDed.

    Raw text in MATCH is FTS5 syntax: "GPT-5" parses as a column filter, "C++",
    "(x", "NOT", "*" are syntax errors. Quoting neutralizes every operator.
    """
    words = [w.replace('"', "") for w in query.split()]
    return " ".join(f'"{w}"' for w in words if w)


async def search_items(query: str, limit: int = 20, *, fts_syntax: bool = False) -> list[dict]:
    """
    Full-text search over item title, summary, and distilled_summary using FTS5.

    fts_syntax=False (webapp): query is plain text, every word quoted (fts_phrase_query).
    fts_syntax=True (MCP tool): query is tried as FTS5 syntax (AND/OR/NOT/prefix*);
    if it fails to parse, it is retried as plain text instead of raising.
    """
    if fts_syntax and query.strip():
        try:
            return await _fts_select(query, limit)
        except aiosqlite.OperationalError:
            pass
    phrase = fts_phrase_query(query)
    return await _fts_select(phrase, limit) if phrase else []


async def _fts_select(match: str, limit: int) -> list[dict]:
    async with (
        get_db() as db,
        db.execute(
            f"""WITH {BEST_SCORES_CTE}
           SELECT i.*, f.name as feed_name, {_score_columns("best")}
           FROM items i
           JOIN feeds f ON f.id = i.feed_id
           LEFT JOIN best ON best.item_id = i.id
           WHERE i.id IN (
               SELECT rowid FROM items_fts WHERE items_fts MATCH ?
               ORDER BY rank LIMIT ?
           )
           ORDER BY COALESCE(best.urgency_score, 0) DESC""",
            (match, limit),
        ) as cur,
    ):
        return [_with_scores(r) for r in await cur.fetchall()]
