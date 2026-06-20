"""Push live status to surveillance dashboard (localhost:2026)."""

from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

SURVEILLANCE_URL = "http://127.0.0.1:2026"


def push_status(side: str, message: str, stats: dict[str, Any] | None = None, tasks: list[dict] | None = None) -> bool:
    """POST overlay update to surveillance. side: 'digital' | 'analog'."""
    try:
        import httpx

        payload: dict[str, Any] = {"message": message, "stats": stats or {}}
        if tasks:
            payload["tasks"] = tasks
        endpoint = f"{SURVEILLANCE_URL}/api/upload/{side}"
        with httpx.Client(timeout=3.0) as client:
            resp = client.post(endpoint, json=payload)
            return resp.status_code == 200
    except Exception as exc:
        logger.debug("Surveillance push failed: %s", exc)
        return False
