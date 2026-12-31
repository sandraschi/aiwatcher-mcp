"""
Gmail / Alpha Signal email ingestion.
Pulls the latest emails from the configured senders via email-mcp's inbox REST API,
extracts article links, and inserts them as feed items. The mailbox is only read:
nothing is marked as read, and already imported links are skipped by url.

This module is called by the scheduler if GMAIL_ENABLED=true.
It is NOT a replacement for RSS - it supplements it with newsletter content
that may not have a public feed (e.g. Alpha Signal, Import AI emails).
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote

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


async def _get_json(client: httpx.AsyncClient, path: str, params: dict[str, Any]) -> dict[str, Any]:
    """GET from email-mcp, which reports mail service errors as success=false with HTTP 200."""
    resp = await client.get(path, params=params)
    resp.raise_for_status()
    data = resp.json()
    if not data.get("success"):
        raise RuntimeError(f"email-mcp: {data.get('error') or 'unknown error'}")
    return data


def _to_utc_iso(date: str) -> str | None:
    """Convert a mail date (RFC 2822 from IMAP, ISO 8601 from Microsoft Graph) to UTC ISO."""
    for parse in (datetime.fromisoformat, parsedate_to_datetime):
        try:
            return parse(date).astimezone(UTC).isoformat()
        except (ValueError, OverflowError, OSError):
            continue
    return None


async def poll_gmail_alphasignal() -> int:
    """
    Fetch recent newsletter emails via email-mcp and
    insert extracted links as items. Returns new item count.
    """
    cfg = get_settings()
    if not cfg.gmail_enabled or not cfg.email_mcp_url:
        return 0

    senders = [s.strip() for s in cfg.alphasignal_sender.split(",") if s.strip()]
    if not senders:
        return 0

    new_count = 0

    for sender in senders:
        feed_id = await _get_or_create_email_feed(sender)
        try:
            mailbox = {"service": cfg.newsletter_mail_service, "folder": "INBOX"}
            messages: list[tuple[dict[str, Any], str]] = []
            async with httpx.AsyncClient(
                base_url=cfg.email_mcp_url,
                auth=(cfg.email_mcp_user, cfg.email_mcp_password),
                timeout=60,  # email-mcp logs in to the mail server for every request
            ) as client:
                inbox = await _get_json(
                    client, "/api/inbox", {**mailbox, "limit": 10, "from_contains": sender}
                )
                for msg in inbox["emails"]:
                    detail = await _get_json(
                        client, f"/api/inbox/{quote(msg['id'], safe='')}", mailbox
                    )
                    # A mail with only an HTML part arrives as text_body
                    messages.append((msg, detail.get("html_body") or detail.get("text_body") or ""))

            for msg, html_body in messages:
                subject = msg.get("subject", "(no subject)")
                pub_at = _to_utc_iso(msg.get("date", ""))

                for link in _extract_links_from_html(html_body):
                    guid = hashlib.sha256(f"newsletter:{link['url']}".encode()).hexdigest()[:32]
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

            await record_feed_success(feed_id)
        except Exception as exc:
            log.error("Email poll failed for %s: %s", sender, exc)
            await record_feed_failure(feed_id, str(exc))

    log.info("Gmail Alpha Signal: %d new items extracted", new_count)
    return new_count
