"""Tests for Hugging Face author watchlist ingestion."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest


@pytest.fixture(autouse=True)
def _hf_env(monkeypatch):
    monkeypatch.setenv("HUGGINGFACE_ENABLED", "true")
    monkeypatch.setenv("HF_WATCHLIST", "Jackrong")
    monkeypatch.setenv("HF_INCLUDE_PAPERS", "false")
    monkeypatch.setenv("HF_INCLUDE_MODELS", "false")
    monkeypatch.setenv("HF_INCLUDE_MODIFIED", "false")
    monkeypatch.setenv("HF_INCLUDE_TRENDING", "false")
    monkeypatch.setenv("HF_DISCOVERY_ENABLED", "false")
    import aiwatcher_mcp.config as cfg_mod

    cfg_mod._settings = None
    import aiwatcher_mcp.huggingface_ingestion as hi

    hi._FEED_CACHE.clear()
    hi.set_runtime_hf_watchlist(None)
    yield
    cfg_mod._settings = None
    hi._FEED_CACHE.clear()
    hi.set_runtime_hf_watchlist(None)


def test_hf_watchlist_parsed_from_env():
    from aiwatcher_mcp.config import get_settings

    cfg = get_settings()
    assert cfg.parsed_hf_watchlist() == ["Jackrong"]


def test_runtime_hf_watchlist_override():
    from aiwatcher_mcp.huggingface_ingestion import (
        get_effective_hf_watchlist,
        set_runtime_hf_watchlist,
    )

    set_runtime_hf_watchlist(["Qwen", "bartowski"])
    assert get_effective_hf_watchlist() == ["Qwen", "bartowski"]


def test_list_valued_base_model_clusters():
    """cardData.base_model can be a list; it crashed the watchlist with 'unhashable type'."""
    from aiwatcher_mcp.huggingface_ingestion import _cluster_key, _pick_primary

    base = {"id": "Qwen/Qwen4-35B-A3B", "cardData": {}}
    quant = {"id": "unsloth/Qwen4-35B-A3B-GGUF", "cardData": {"base_model": ["Qwen/Qwen4-35B-A3B"]}}
    assert _cluster_key(quant) == "base:Qwen/Qwen4-35B-A3B"
    primary, derivatives = _pick_primary([quant, base], 1_000_000)
    assert primary["id"] == "Qwen/Qwen4-35B-A3B"
    assert [d["id"] for d in derivatives] == ["unsloth/Qwen4-35B-A3B-GGUF"]


@pytest.mark.asyncio
async def test_daily_papers_nested_shape_gets_distinct_items():
    """daily_papers nests id/authors under 'paper'; a flat read collapsed all papers to one."""
    from aiwatcher_mcp.huggingface_ingestion import _poll_daily_papers

    def _entry(pid: str, title: str) -> dict:
        return {
            "title": title,
            "summary": "s",
            "publishedAt": "2026-12-05T00:00:00Z",
            "paper": {
                "id": pid,
                "title": title,
                "summary": "s",
                "authors": [{"name": "A. Author", "hidden": False}],
            },
        }

    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = [_entry("2612.00001", "Paper one"), _entry("2612.00002", "Paper two")]
    client = AsyncMock()
    client.get = AsyncMock(return_value=resp)

    assert await _poll_daily_papers(client) == 2

    from aiwatcher_mcp.database import get_db

    async with get_db() as db, db.execute("SELECT url FROM items ORDER BY url") as cur:
        urls = [r[0] for r in await cur.fetchall()]
    assert urls == [
        "https://huggingface.co/papers/2612.00001",
        "https://huggingface.co/papers/2612.00002",
    ]


def test_has_real_weights_list_api_shape():
    """Real /api/models list responses: siblings without sizes, no description."""
    from aiwatcher_mcp.huggingface_ingestion import _has_real_weights

    unsized = {"siblings": [{"rfilename": ".gitattributes"}, {"rfilename": "model.safetensors"}]}
    assert _has_real_weights(unsized, 1_000_000)

    meta_only = {"siblings": [{"rfilename": "README.md"}], "safetensors": {"total": 35_000_000_000}}
    assert _has_real_weights(meta_only, 1_000_000)

    placeholder = {"siblings": [{"rfilename": ".gitattributes"}, {"rfilename": "README.md"}]}
    assert not _has_real_weights(placeholder, 1_000_000)


@pytest.mark.asyncio
async def test_persist_hf_watchlist_writes_env(tmp_path, monkeypatch):
    """Watchlist edits must survive a restart (they were in-memory only until 2026-12-06)."""
    import aiwatcher_mcp.config as cfg_mod
    from aiwatcher_mcp.huggingface_ingestion import persist_hf_watchlist

    env_file = tmp_path / ".env"
    env_file.write_text("OTHER=keep\n", encoding="utf-8")
    monkeypatch.setattr(cfg_mod, "ENV_FILE", env_file)

    result = await persist_hf_watchlist([" Qwen ", "unsloth", "Qwen", ""])

    assert result == ["Qwen", "unsloth"]
    body = env_file.read_text(encoding="utf-8")
    assert "OTHER=keep" in body
    assert "HF_WATCHLIST=" in body
    assert "Qwen,unsloth" in body


@pytest.mark.asyncio
async def test_empty_watchlist_logs_warning(monkeypatch, caplog):
    import aiwatcher_mcp.config as cfg_mod
    import aiwatcher_mcp.huggingface_ingestion as hi

    monkeypatch.setenv("HF_WATCHLIST", "")
    cfg_mod._settings = None
    with caplog.at_level("WARNING"):
        results = await hi.poll_huggingface()
    assert "watchlist" not in results
    assert "HF_WATCHLIST is empty" in caplog.text


def test_has_real_weights_requires_size_floor():
    from aiwatcher_mcp.huggingface_ingestion import _has_real_weights

    empty = {
        "siblings": [{"rfilename": "model.safetensors", "size": 100}],
        "cardData": {},
    }
    assert _has_real_weights(empty, 1_000_000) is False

    weighted = {
        "siblings": [{"rfilename": "model-Q4_K_M.gguf", "size": 5_000_000_000}],
        "cardData": {},
    }
    assert _has_real_weights(weighted, 1_000_000) is True

    card_only = {"siblings": [], "cardData": {"base_model": "Qwen/Qwopus-27B"}}
    assert _has_real_weights(card_only, 1_000_000) is True


def test_cluster_key_uses_base_model():
    from aiwatcher_mcp.huggingface_ingestion import _cluster_key

    quant = {
        "modelId": "bartowski/Qwopus-27B-GGUF",
        "cardData": {"base_model": "Jackrong/Qwopus-27B-v4"},
    }
    base = {"modelId": "Jackrong/Qwopus-27B-v4", "cardData": {}}
    assert _cluster_key(quant) == _cluster_key(base)


@pytest.mark.asyncio
async def test_poll_watchlist_clusters_quants(fresh_db):
    from aiwatcher_mcp.huggingface_ingestion import poll_huggingface

    base_model = {
        "modelId": "Jackrong/Qwopus-27B-v4",
        "createdAt": "2026-07-27T10:00:00Z",
        "description": "New drop",
        "tags": ["llm"],
        "siblings": [{"rfilename": "model.safetensors", "size": 50_000_000_000}],
        "cardData": {"language": ["en"]},
    }
    quant = {
        "modelId": "bartowski/Qwopus-27B-v4-GGUF",
        "createdAt": "2026-07-27T11:00:00Z",
        "tags": ["gguf"],
        "siblings": [{"rfilename": "Qwopus-Q4_K_M.gguf", "size": 15_000_000_000}],
        "cardData": {"base_model": "Jackrong/Qwopus-27B-v4"},
    }
    placeholder = {
        "modelId": "Jackrong/empty-placeholder",
        "createdAt": "2026-07-27T09:00:00Z",
        "siblings": [],
        "cardData": {},
    }

    mock_client = AsyncMock()

    def _mock_get(url, params=None):
        resp = MagicMock()
        resp.status_code = 200
        if params and params.get("author") == "Jackrong":
            resp.json.return_value = [placeholder, base_model, quant]
        else:
            resp.json.return_value = []
        return resp

    mock_client.get = AsyncMock(side_effect=_mock_get)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    with patch("aiwatcher_mcp.huggingface_ingestion.httpx.AsyncClient", return_value=mock_client):
        results = await poll_huggingface()

    assert results.get("watchlist") == 1

    from aiwatcher_mcp.database import get_db

    async with (
        get_db() as db,
        db.execute("SELECT title, summary FROM items WHERE feed_id IS NOT NULL") as cur,
    ):
        rows = await cur.fetchall()

    assert len(rows) == 1
    assert "Qwopus-27B-v4" in rows[0]["title"]
    assert "+1 quants" in rows[0]["title"]
    assert "bartowski/Qwopus-27B-v4-GGUF" in rows[0]["summary"]
    assert "empty-placeholder" not in rows[0]["summary"]


@pytest.mark.asyncio
async def test_poll_disabled_returns_empty(monkeypatch):
    import aiwatcher_mcp.config as cfg_mod

    monkeypatch.setenv("HUGGINGFACE_ENABLED", "false")
    cfg_mod._settings = None

    from aiwatcher_mcp.huggingface_ingestion import poll_huggingface

    assert await poll_huggingface() == {}
