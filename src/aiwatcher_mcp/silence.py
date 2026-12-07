"""Silence detector: alert when a source that normally produces items goes quiet.

Motivation (2026-12-06): ~20 RSS feeds sat auto-disabled for four months, the HF
author watchlist had never ingested a single item, and HF Daily Papers stored one
paper total since September. Every health check stayed green because nothing
looked at *output*. This module does.

Rules per active feed (enabled, auto-disabled, or polled within the last week):
- NEVER_PRODUCED: feed exists for >= silence_never_produced_days with zero items.
- SOURCE_SILENT (dried up): had items before, none in the baseline window.
- SOURCE_SILENT (overdue): enough baseline volume and the time since the last item
  exceeds max(silence_min_hours, silence_gap_factor * mean gap).
Low-volume feeds (a few items per baseline window) only trip the "dried up" rule.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from aiwatcher_mcp.config import get_settings
from aiwatcher_mcp.database import get_feed_activity

log = logging.getLogger(__name__)

_ACTIVE_POLL_WINDOW = timedelta(days=7)

# Feeds already pushed as silent in this process; cleared when they recover.
_pushed_silent: set[int] = set()


def _parse_ts(raw: Any) -> datetime | None:
    if not raw:
        return None
    try:
        ts = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def _is_active(feed: dict[str, Any], now: datetime) -> bool:
    """Something still expects output from this feed (not a user-disabled one)."""
    if feed.get("enabled") or feed.get("auto_disabled_at"):
        return True
    last_fetched = _parse_ts(feed.get("last_fetched"))
    # Some pollers (arXiv, HF papers) ignore the enabled flag; recent polls count.
    return last_fetched is not None and now - last_fetched <= _ACTIVE_POLL_WINDOW


def evaluate_silence(
    feeds: list[dict[str, Any]],
    now: datetime | None = None,
    *,
    baseline_days: int = 28,
    min_hours: float = 72,
    gap_factor: float = 4.0,
    min_baseline_items: int = 5,
    never_produced_days: int = 3,
    ignore: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Return liveness-style alerts for silent feeds. Pure function, no I/O."""
    now = now or datetime.now(UTC)
    ignore = ignore or set()
    alerts: list[dict[str, Any]] = []

    for feed in feeds:
        name = str(feed.get("name") or f"feed {feed.get('id')}")
        if name in ignore or not _is_active(feed, now):
            continue

        total = int(feed.get("total_items") or 0)
        baseline = int(feed.get("baseline_items") or 0)
        last_item = _parse_ts(feed.get("last_item_at"))
        created = _parse_ts(feed.get("created_at"))
        detail: dict[str, Any] = {
            "feed_id": feed.get("id"),
            "feed_type": feed.get("feed_type"),
            "total_items": total,
            "baseline_items": baseline,
            "last_item_at": feed.get("last_item_at"),
        }

        if total == 0:
            if created and now - created >= timedelta(days=never_produced_days):
                age_d = round((now - created).total_seconds() / 86400, 1)
                alerts.append(
                    {
                        "severity": "warning",
                        "code": "SOURCE_NEVER_PRODUCED",
                        "message": f"{name} has never produced an item ({age_d}d old)",
                        "detail": detail,
                    }
                )
            continue

        if last_item is None:
            continue
        silent_h = (now - last_item).total_seconds() / 3600
        detail["silent_hours"] = round(silent_h, 1)

        if baseline == 0:
            alerts.append(
                {
                    "severity": "warning",
                    "code": "SOURCE_SILENT",
                    "message": (
                        f"{name} has produced nothing for {round(silent_h / 24, 1)}d "
                        f"(none in the last {baseline_days}d)"
                    ),
                    "detail": detail,
                }
            )
            continue

        if baseline < min_baseline_items:
            continue

        mean_gap_h = baseline_days * 24 / baseline
        threshold_h = max(min_hours, gap_factor * mean_gap_h)
        detail["threshold_hours"] = round(threshold_h, 1)
        if silent_h > threshold_h:
            alerts.append(
                {
                    "severity": "warning",
                    "code": "SOURCE_SILENT",
                    "message": (
                        f"{name} silent for {round(silent_h, 1)}h; usually about "
                        f"{round(baseline / baseline_days, 1)} items/day"
                    ),
                    "detail": detail,
                }
            )

    return alerts


async def check_silence() -> list[dict[str, Any]]:
    """Evaluate silence against the live DB using Settings thresholds."""
    cfg = get_settings()
    if not cfg.silence_alerts_enabled:
        return []
    feeds = await get_feed_activity(cfg.silence_baseline_days)
    return evaluate_silence(
        feeds,
        baseline_days=cfg.silence_baseline_days,
        min_hours=cfg.silence_min_hours,
        gap_factor=cfg.silence_gap_factor,
        min_baseline_items=cfg.silence_min_baseline_items,
        never_produced_days=cfg.silence_never_produced_days,
        ignore=cfg.parsed_silence_ignore_feeds(),
    )


async def push_new_silence_alerts() -> list[str]:
    """Push feeds that newly went silent to robofang. Returns pushed feed names."""
    from aiwatcher_mcp.alerting import fire_robofang_alert

    cfg = get_settings()
    alerts = await check_silence()
    silent_ids = {a["detail"]["feed_id"] for a in alerts}
    _pushed_silent.intersection_update(silent_ids)  # recovered feeds can alert again

    fresh = [a for a in alerts if a["detail"]["feed_id"] not in _pushed_silent]
    if not fresh:
        return []

    # One bundled message per run: a first run can find many dead sources at once
    # (17 on 2026-12-07) and one notification per feed would flood robofang.
    messages = [a["message"] for a in fresh]
    shown = messages[:15]
    more = len(messages) - len(shown)
    summary = "\n".join(f"- {m}" for m in shown)
    if more:
        summary += f"\n- ... and {more} more"
    summary += "\nSee /status. Exempt a feed with SILENCE_IGNORE_FEEDS."
    noun = "source" if len(fresh) == 1 else "sources"
    item = {
        "title": f"{len(fresh)} {noun} went silent",
        "url": "",
        "summary": summary,
        "urgency_score": cfg.silence_alert_urgency,
        "tags": ["aiwatcher", "silence"],
    }
    if not await fire_robofang_alert(item, event="SOURCE_SILENT"):
        return []
    _pushed_silent.update(a["detail"]["feed_id"] for a in fresh)
    log.warning("Silence alert pushed for %d sources: %s", len(fresh), messages)
    return messages
