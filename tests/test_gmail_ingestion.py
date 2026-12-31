"""
Tests for gmail_ingestion.py — Alpha Signal email link extraction and polling.
External HTTP mocked with respx; DB uses temp file (shared connections).
"""

from __future__ import annotations

import httpx
import pytest
import respx
from httpx import Response

SAMPLE_NEWSLETTER_HTML = """<html>
<body>
  <p><a href="https://alphasignal.ai/posts/claude-5-benchmarks">Claude 5 Shatters Benchmarks</a></p>
  <p><a href="https://alphasignal.ai/posts/gpt-5-turbo-review">GPT-5 Turbo: A Deep Dive</a></p>
  <p><a href="https://twitter.com/foo/status/123">Follow us on Twitter</a></p>
  <p><a href="https://example.com/unsubscribe">Unsubscribe</a></p>
  <p><a href="https://alphasignal.ai/posts/ai-safety-update">AI Safety Update</a></p>
  <p><a href="https://alphasignal.ai/posts/deepseek-r2">DeepSeek R2 Released</a></p>
</body>
</html>"""


# ── _extract_links_from_html ──────────────────────────────────────────────


def test_extract_links_returns_relevant_urls():
    from aiwatcher_mcp.gmail_ingestion import _extract_links_from_html

    links = _extract_links_from_html(SAMPLE_NEWSLETTER_HTML)

    assert len(links) == 4
    assert links[0]["title"] == "Claude 5 Shatters Benchmarks"
    assert links[0]["url"] == "https://alphasignal.ai/posts/claude-5-benchmarks"
    assert links[3]["title"] == "DeepSeek R2 Released"


def test_extract_links_skips_junk():
    from aiwatcher_mcp.gmail_ingestion import _extract_links_from_html

    links = _extract_links_from_html(SAMPLE_NEWSLETTER_HTML)
    urls = [ln["url"] for ln in links]

    assert "https://twitter.com/foo/status/123" not in urls
    assert "https://example.com/unsubscribe" not in urls


def test_extract_links_caps_at_thirty():
    html = (
        "<html>"
        + "".join(f'<a href="https://example.com/{i}">Article {i}</a>' for i in range(50))
        + "</html>"
    )

    from aiwatcher_mcp.gmail_ingestion import _extract_links_from_html

    links = _extract_links_from_html(html)

    assert len(links) <= 30


def test_extract_links_skips_short_titles():
    html = '<html><a href="https://example.com/1">Hi</a><a href="https://example.com/2">Long enough title</a></html>'

    from aiwatcher_mcp.gmail_ingestion import _extract_links_from_html

    links = _extract_links_from_html(html)

    assert len(links) == 1
    assert links[0]["title"] == "Long enough title"


def test_extract_links_skips_non_http():
    html = '<html><a href="ftp://example.com/file">FTP Link</a><a href="/relative/path">Relative</a></html>'

    from aiwatcher_mcp.gmail_ingestion import _extract_links_from_html

    links = _extract_links_from_html(html)

    assert len(links) == 0


def test_extract_links_dedups_on_base_url():
    """Two links to the same base URL should yield one entry."""
    html = """<html>
      <a href="https://example.com/article?ref=twitter">Article One</a>
      <a href="https://example.com/article?ref=email">Article Again</a>
    </html>"""

    from aiwatcher_mcp.gmail_ingestion import _extract_links_from_html

    links = _extract_links_from_html(html)

    assert len(links) == 1


# ── _get_or_create_email_feed ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_get_or_create_email_feed_creates_new():
    from aiwatcher_mcp.database import get_db
    from aiwatcher_mcp.gmail_ingestion import _get_or_create_email_feed

    feed_id = await _get_or_create_email_feed("custom-sender@example.com")

    async with (
        get_db() as db,
        db.execute("SELECT name, feed_type FROM feeds WHERE id=?", (feed_id,)) as cur,
    ):
        row = await cur.fetchone()
        assert row["name"] == "Email: custom-sender@example.com"
        assert row["feed_type"] == "email"


@pytest.mark.asyncio
async def test_get_or_create_email_feed_caches():
    from aiwatcher_mcp.gmail_ingestion import _get_or_create_email_feed

    first = await _get_or_create_email_feed("custom-sender@example.com")
    second = await _get_or_create_email_feed("custom-sender@example.com")

    assert first == second


async def _email_feeds() -> dict[str, dict]:
    from aiwatcher_mcp.database import get_feeds

    return {f["url"]: f for f in await get_feeds() if f["feed_type"] == "email"}


async def test_email_feed_reuses_the_seeded_feed():
    """The seeded feed has the sender as url, which is unique, but another name."""
    from aiwatcher_mcp.gmail_ingestion import _get_or_create_email_feed

    seeded = (await _email_feeds())["newsletter@alphasignal.ai"]
    assert await _get_or_create_email_feed("newsletter@alphasignal.ai") == seeded["id"]


async def test_each_sender_gets_its_own_feed():
    from aiwatcher_mcp.gmail_ingestion import _get_or_create_email_feed

    first = await _get_or_create_email_feed("one@example.com")
    assert await _get_or_create_email_feed("two@example.com") != first


async def test_poll_records_success_and_failure_per_sender():
    """A failing sender is visible on its own feed and does not stop the next one."""
    from aiwatcher_mcp.config import get_settings
    from aiwatcher_mcp.gmail_ingestion import poll_gmail_alphasignal

    _enable_gmail()
    get_settings().alphasignal_sender = "bad@example.com, good@example.com"
    with respx.mock() as mock:
        mock.get(INBOX).mock(
            side_effect=[Response(500), Response(200, json={"success": True, "emails": []})]
        )
        await poll_gmail_alphasignal()

    feeds = await _email_feeds()
    assert feeds["bad@example.com"]["consecutive_failures"] == 1
    assert "500" in feeds["bad@example.com"]["last_error"]
    assert feeds["good@example.com"]["consecutive_failures"] == 0
    assert feeds["good@example.com"]["last_fetched"]


# ── poll_gmail_alphasignal ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_poll_gmail_returns_zero_when_disabled():
    import os

    os.environ["GMAIL_ENABLED"] = "false"

    from aiwatcher_mcp.config import get_settings

    get_settings().gmail_enabled = False

    from aiwatcher_mcp.gmail_ingestion import poll_gmail_alphasignal

    count = await poll_gmail_alphasignal()

    assert count == 0


INBOX = "http://localhost:10813/api/inbox"
SENDER = "alpha-signal-digest@example.com"


def _enable_gmail() -> None:
    """Helper: enable the import with a custom sender to avoid default feed collision."""
    from aiwatcher_mcp.config import get_settings

    cfg = get_settings()
    cfg.gmail_enabled = True
    cfg.email_mcp_url = "http://localhost:10813"
    cfg.email_mcp_user = "test-user"
    cfg.email_mcp_password = "test-only"
    cfg.newsletter_mail_service = "gmail"
    cfg.alphasignal_sender = SENDER


def _mock_newsletter(mock: respx.MockRouter, date: str) -> tuple[respx.Route, respx.Route]:
    """email-mcp's list and detail replies for one newsletter with an id that needs quoting."""
    listed = {"id": "a/1=", "subject": "Alpha Signal Weekly", "from": SENDER, "date": date}
    detail = {"success": True, "html_body": SAMPLE_NEWSLETTER_HTML, "text_body": ""}
    return (
        mock.get(INBOX).mock(
            return_value=Response(200, json={"success": True, "emails": [listed]})
        ),
        mock.get(f"{INBOX}/a%2F1%3D").mock(return_value=Response(200, json=detail)),
    )


@pytest.mark.parametrize(
    "date", ["Mon, 14 Dec 2026 19:33:02 +0000", "2026-12-14T19:33:02Z"], ids=["imap", "graph"]
)
async def test_poll_imports_links_through_email_mcp(date):
    from aiwatcher_mcp.database import get_recent_items
    from aiwatcher_mcp.gmail_ingestion import poll_gmail_alphasignal

    _enable_gmail()
    # respx fails the poll on any other request, so this also proves nothing is marked as read.
    with respx.mock() as mock:
        listing, detail = _mock_newsletter(mock, date)
        assert await poll_gmail_alphasignal() == 4  # 4 valid links from the HTML

    query = listing.calls.last.request.url.params
    assert query["service"] == "gmail"
    assert query["from_contains"] == SENDER
    for route in (listing, detail):
        assert route.calls.last.request.headers["authorization"].startswith("Basic ")
    items = await get_recent_items()
    assert {i["published_at"] for i in items} == {"2026-12-14T19:33:02+00:00"}
    assert (await _email_feeds())[SENDER]["consecutive_failures"] == 0


@pytest.mark.parametrize("date", ["", "Unknown", "Fri, 31 Dec 9999 23:59:59 -1200"])
def test_unusable_mail_date_gives_no_date(date):
    from aiwatcher_mcp.gmail_ingestion import _to_utc_iso

    assert _to_utc_iso(date) is None


async def test_same_newsletter_is_imported_once():
    from aiwatcher_mcp.gmail_ingestion import poll_gmail_alphasignal

    _enable_gmail()
    with respx.mock() as mock:
        _mock_newsletter(mock, "2026-12-14T19:33:02Z")
        assert await poll_gmail_alphasignal() == 4
        assert await poll_gmail_alphasignal() == 0


async def test_error_reported_with_http_200_is_a_failure():
    from aiwatcher_mcp.gmail_ingestion import poll_gmail_alphasignal

    _enable_gmail()
    reply = {"success": False, "error": "Service 'gmail' not available"}
    with respx.mock() as mock:
        mock.get(INBOX).mock(return_value=Response(200, json=reply))
        assert await poll_gmail_alphasignal() == 0
    assert "not available" in (await _email_feeds())[SENDER]["last_error"]


@pytest.mark.asyncio
async def test_poll_gmail_http_error_returns_zero():
    _enable_gmail()

    from aiwatcher_mcp.gmail_ingestion import poll_gmail_alphasignal

    with respx.mock() as mock:
        mock.get(INBOX).mock(return_value=Response(500, text="Server Error"))

        count = await poll_gmail_alphasignal()

    assert count == 0


@pytest.mark.asyncio
async def test_poll_gmail_network_error_returns_zero():
    _enable_gmail()

    from aiwatcher_mcp.gmail_ingestion import poll_gmail_alphasignal

    with respx.mock() as mock:
        mock.get(INBOX).mock(side_effect=httpx.ConnectError("Connection refused"))

        count = await poll_gmail_alphasignal()

    assert count == 0
