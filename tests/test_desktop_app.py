"""What the installed desktop app relies on."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest


def test_request_log_keeps_path_and_status_only(tmp_db_path: str) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from aiwatcher_mcp.request_log import setup_request_log

    app = FastAPI()
    setup_request_log(app)
    app.add_api_route("/api/health", lambda: {"status": "ok"})
    client = TestClient(app)
    client.get("/api/missing?token=secret")
    client.get("/api/health")
    assert client.get("/api/v1/request-log").json() == {
        "count": 1,
        "requests": [{"method": "GET", "path": "/api/missing", "status": 404}],
    }


def test_request_log_is_served_and_public() -> None:
    from aiwatcher_mcp.api import _app
    from aiwatcher_mcp.api_auth import _is_public_path

    assert any(getattr(r, "path", "") == "/api/v1/request-log" for r in _app.routes)
    assert _is_public_path("/api/v1/request-log", "GET")


def test_installed_app_keeps_the_old_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aiwatcher_mcp.app_data import app_root

    old_db = tmp_path / "AIWatcher MCP" / "data" / "aiwatcher.db"
    old_db.parent.mkdir(parents=True)
    old = sqlite3.connect(old_db)
    old.execute("PRAGMA journal_mode=WAL")
    old.execute("CREATE TABLE items (title TEXT)")
    old.execute("INSERT INTO items VALUES ('kept')")
    old.commit()  # still open: the row is in the -wal file
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(sys, "frozen", True, raising=False)

    root = app_root()
    assert root == tmp_path / "com.sandraschi.aiwatcher-mcp"
    new = sqlite3.connect(root / "data" / "aiwatcher.db")
    assert new.execute("SELECT title FROM items").fetchall() == [("kept",)]

    # A second start must not bring the old copy back over newer data.
    new.execute("INSERT INTO items VALUES ('new')")
    new.commit()
    app_root()
    assert new.execute("SELECT COUNT(*) FROM items").fetchone() == (2,)
    assert old.execute("SELECT COUNT(*) FROM items").fetchone() == (1,)
    new.close()
    old.close()


async def test_startup_does_not_wait_for_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    from contextlib import nullcontext
    from types import SimpleNamespace

    from aiwatcher_mcp import api, scheduler

    async def download_forever() -> None:
        await asyncio.Event().wait()

    router = SimpleNamespace(lifespan_context=lambda _app: nullcontext())
    monkeypatch.setattr(api, "_mcp_http_app", SimpleNamespace(router=router))
    monkeypatch.setattr(scheduler, "validate_distillation_model", download_forever)
    monkeypatch.setattr(scheduler, "start_scheduler", lambda: None)
    monkeypatch.setattr(scheduler, "stop_scheduler", lambda: None)
    async with asyncio.timeout(30), api.lifespan(None):
        pass


def test_source_checkout_uses_the_repo_root() -> None:
    from aiwatcher_mcp.app_data import app_root

    assert (app_root() / "pyproject.toml").is_file()
