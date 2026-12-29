"""
Gmail / Alpha Signal email ingestion.
Pulls unread emails from the configured sender via Gmail MCP REST API,
extracts article links, and inserts them as feed items.

This module is called by the scheduler if GMAIL_ENABLED=true.
It is NOT a replacement for RSS - it supplements it with newsletter content
that may not have a public feed (e.g. Alpha Signal, Import AI emails).
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime

import httpx
from bs4 import BeautifulSoup

from aiwatcher_mcp.config import get_settings
from aiwatcher_mcp.database import get_db, record_feed_failure, record_feed_success, upsert_item
from aiwatcher_mcp.scrubber import Scrubber

log = logging.getLogger(__name__)


async def _get_or_create_email_feed(sender: str) -> int:
    """Return the id of the sender's feed. The sender address is the feed's (unique) url."""
    async with get_db() as db:
        async with db.execute("SELECT id FROM feeds WHERE url=?", (sender,)) as cur:
            row = await cur.fetchone()
        if row:
            return int(row["id"])

        cur = await db.execute(
            "INSERT INTO feeds(name, url, feed_type) VALUES (?,?,?)",
            (f"Email: {sender}", sender, "email"),
        )
        await db.commit()
        feed_id = int(cur.lastrowid or 0)
        log.info("Created email feed id=%d for %s", feed_id, sender)
        return feed_id


def _extract_links_from_html(html: str) -> list[dict[str, str]]:
    """Pull (title, url) pairs from newsletter HTML."""
    soup = BeautifulSoup(html, "lxml")
    links = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        url: str = str(a.get("href") or "")
        if not url.startswith("http"):
            continue
        # Skip unsubscribe/tracking/social junk
        skip_patterns = [
            "unsubscribe",
            "click.",
            "track.",
            "twitter.com",
            "linkedin.com",
            "facebook.com",
            "mailto:",
            "utm_",
        ]
        if any(p in url.lower() for p in skip_patterns):
            continue
        title = a.get_text(strip=True) or url[:80]
        if len(title) < 8:  # too short to be a real headline
            continue
        key = url.split("?")[0]  # dedup on base URL
        if key not in seen:
            seen.add(key)
            links.append({"title": title, "url": url})
    return links[:30]  # cap per email


async def poll_gmail_alphasignal() -> int:
    """
    Fetch recent Alpha Signal emails via Gmail MCP REST API and
    insert extracted links as items. Returns new item count.
    """
    cfg = get_settings()
    if not cfg.gmail_enabled or not cfg.gmail_mcp_url:
        return 0

    senders = [s.strip() for s in cfg.alphasignal_sender.split(",") if s.strip()]
    if not senders:
        return 0

    new_count = 0

    for sender in senders:
        feed_id = await _get_or_create_email_feed(sender)
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                # Gmail MCP REST: search unread from each configured sender
                resp = await client.get(
                    f"{cfg.gmail_mcp_url}/api/v1/messages",
                    params={
                        "q": f"from:{sender} is:unread",
                        "max_results": 10,
                    },
                )
                resp.raise_for_status()
                messages: list[dict] = resp.json().get("messages", [])

            for msg in messages:
                msg_id = msg.get("id", "")
                subject = msg.get("subject", "(no subject)")
                date_str = msg.get("date")
                html_body = msg.get("body_html", "") or msg.get("snippet", "")

                if not html_body:
                    continue

                links = _extract_links_from_html(html_body)
                pub_at = None
                if date_str:
                    try:
                        pub_at = datetime.fromisoformat(date_str).isoformat()
                    except Exception:
                        pub_at = None

                for link in links:
                    guid = hashlib.sha256(f"gmail:{msg_id}:{link['url']}".encode()).hexdigest()[:32]
                    item = {
                        "guid": guid,
                        "title": link["title"],
                        "url": link["url"],
                        "summary": f"Via newsletter email [{sender}]: {subject}",
                        "content_html": None,
                        "published_at": pub_at,
                        "tags": ["newsletter"],
                    }
                    result, reason = Scrubber().check_item(item)
                    if result in ("spam", "scam"):
                        log.info(
                            "Gmail scrubber blocked '%s' [%s]: %s",
                            link["title"][:60],
                            result,
                            reason,
                        )
                        item["tags"] = [result]
                        await upsert_item(feed_id, item)
                        continue
                    if await upsert_item(feed_id, item):
                        new_count += 1

                # Mark email as read in Gmail (best-effort)
                try:
                    async with httpx.AsyncClient(timeout=10) as client:
                        await client.post(
                            f"{cfg.gmail_mcp_url}/api/v1/messages/{msg_id}/read",
                        )
                except Exception:
                    pass

            await record_feed_success(feed_id)
        except Exception as exc:
            log.error("Email poll failed for %s: %s", sender, exc)
            await record_feed_failure(feed_id, str(exc))

    log.info("Gmail Alpha Signal: %d new items extracted", new_count)
    return new_count
