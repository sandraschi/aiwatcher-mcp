"""PyInstaller entrypoint for aiwatcher-mcp HTTP sidecar."""

from __future__ import annotations

import os
import sys
from pathlib import Path

base = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
if str(base / "src") not in sys.path:
    sys.path.insert(0, str(base / "src"))

if __name__ == "__main__":
    # The desktop shell passes AIWATCHER_MCP_HOST/_PORT. Without them the installed app uses its
    # own port, never 10946 of a development server or service.
    port = (
        os.environ.get("AIWATCHER_MCP_PORT")
        or os.environ.get("AIWATCHER_PORT")
        or os.environ.get("MCP_PORT")
        or "11340"
    )
    os.environ["BACKEND_PORT"] = os.environ["MCP_PORT"] = port
    os.environ["AIWATCHER_HOST"] = (
        os.environ.get("AIWATCHER_MCP_HOST") or os.environ.get("AIWATCHER_HOST") or "127.0.0.1"
    )

    if "--stdio" in sys.argv or os.environ.get("MCP_TRANSPORT", "").lower() == "stdio":
        from aiwatcher_mcp.server import main
    else:
        from aiwatcher_mcp.api import run as main
    main()


# PyInstaller lazy-import traps (fleet Tauri protocol)
import _datetime  # noqa: E402, F401
import _strptime  # noqa: E402, F401
