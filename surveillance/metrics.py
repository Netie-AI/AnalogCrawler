"""Metric snapshots for sparkline charts."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

METRICS_FILE = Path(__file__).parent / "state" / "metrics_history.json"
MAX_POINTS = 120


def _load() -> dict[str, Any]:
    METRICS_FILE.parent.mkdir(parents=True, exist_ok=True)
    if METRICS_FILE.exists():
        try:
            return json.loads(METRICS_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"digital": [], "analog": [], "combined": []}


def _save(data: dict[str, Any]) -> None:
    for key in ("digital", "analog", "combined"):
        data[key] = data.get(key, [])[-MAX_POINTS:]
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    METRICS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def record_snapshot(digital: dict[str, Any], analog: dict[str, Any], bp: dict[str, Any]) -> dict[str, Any]:
    """Append current metrics; return sparkline series."""
    data = _load()
    ts = datetime.now(timezone.utc).isoformat()

    d_point = {
        "t": ts,
        "images": digital.get("images", 0),
        "repos": digital.get("repo_count", 0),
        "papers": digital.get("papers_count", 0),
        "vision_samples": digital.get("vision_sample_lines", 0),
        "unknown": digital.get("unknown_queue", 0),
        "pct": bp.get("digital_pct", 0),
    }
    a_point = {
        "t": ts,
        "products": analog.get("products", 0),
        "kg": analog.get("kg_records", 0),
        "vision": analog.get("vision_training_records", 0),
        "images": analog.get("image_count", 0),
        "pct": bp.get("analog_pct", 0),
    }
    c_point = {"t": ts, "total": bp.get("total_done", 0), "pct": bp.get("combined_pct", 0)}

    data["digital"].append(d_point)
    data["analog"].append(a_point)
    data["combined"].append(c_point)
    _save(data)

    return {
        "digital": {
            "images": [p["images"] for p in data["digital"]],
            "papers": [p["papers"] for p in data["digital"]],
            "pct": [p["pct"] for p in data["digital"]],
        },
        "analog": {
            "products": [p["products"] for p in data["analog"]],
            "kg": [p["kg"] for p in data["analog"]],
            "pct": [p["pct"] for p in data["analog"]],
        },
        "combined_pct": [p["pct"] for p in data["combined"]],
    }
