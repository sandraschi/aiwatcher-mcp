"""Scrubber regex regressions."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    "title",
    [
        "RAPID: How to distill models in-domain (fast) with specialist teachers",
        "Specialised agents for first-order logic",
        "Thirsty robots: firsthand IRSA dataset",
    ],
)
def test_alternation_patterns_do_not_match_inside_words(title):
    """An ungrouped A|B|c alternation leaves the word anchors on single branches.

    2026-12-04: 'cialis' inside 'specialist' blocked the RAPID arXiv paper.
    """
    from aiwatcher_mcp.scrubber import Scrubber

    result, reason = Scrubber().check(title=title, summary="", url=None, content_html=None)
    assert result not in ("spam", "scam"), reason


@pytest.mark.parametrize(
    "title", ["Buy cheap Cialis online", "VIAGRA deals", "Claim your tax refund"]
)
def test_spam_words_still_blocked(title):
    from aiwatcher_mcp.scrubber import Scrubber

    result, _reason = Scrubber().check(title=title, summary="", url=None, content_html=None)
    assert result in ("spam", "scam")
