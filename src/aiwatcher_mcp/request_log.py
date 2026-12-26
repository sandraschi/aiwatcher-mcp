"""Recent HTTP requests, so the installer test can prove that the window reaches this backend."""

from __future__ import annotations

from collections import deque
from typing import Any

from fastapi import FastAPI, Request

LOG_PATH = "/api/v1/request-log"
_NOT_COUNTED = {LOG_PATH, "/health", "/api/health"}


def setup_request_log(app: FastAPI) -> None:
    """Add the middleware and GET /api/v1/request-log. Keeps method, path and status only."""
    requests: deque[dict[str, Any]] = deque(maxlen=200)
    count = 0

    @app.middleware("http")
    async def record_request(request: Request, call_next):
        nonlocal count
        response = await call_next(request)
        if request.url.path not in _NOT_COUNTED:
            count += 1
            requests.append(
                {
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                }
            )
        return response

    @app.get(LOG_PATH)
    async def request_log() -> dict[str, Any]:
        return {"count": count, "requests": list(requests)}
