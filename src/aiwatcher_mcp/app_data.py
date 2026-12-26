"""Where the server keeps its database, .env and snapshots."""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from pathlib import Path


def app_root() -> Path:
    """The repo root, or for the installed app its own folder in %LOCALAPPDATA%.

    The installed app unpacks itself into a temporary folder that is deleted on exit, so it
    must not write next to its own files.
    """
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parents[2]
    local = Path(os.environ["LOCALAPPDATA"])
    root = local / "com.sandraschi.aiwatcher-mcp"
    adopt_old_data(local / "AIWatcher MCP", root)
    return root


def adopt_old_data(old: Path, new: Path) -> None:
    """Copy what version 0.1.0 kept in its install folder. Nothing is changed or overwritten."""
    new_db = new / "data" / "aiwatcher.db"
    new_db.parent.mkdir(parents=True, exist_ok=True)
    old_db = old / "data" / "aiwatcher.db"
    if old_db.is_file() and not new_db.exists():
        partial = new_db.with_suffix(".partial")
        partial.unlink(missing_ok=True)
        source = sqlite3.connect(f"{old_db.as_uri()}?mode=ro", uri=True)
        target = sqlite3.connect(partial)
        try:
            source.backup(target)  # includes changes that are still in the -wal file
        finally:
            target.close()
            source.close()
        partial.replace(new_db)
    if (old / ".env").is_file() and not (new / ".env").exists():
        shutil.copyfile(old / ".env", new / ".env")
