"""Build timestamped event timeline from crawler logs."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TIMELINE_FILE = Path(__file__).parent / "state" / "timeline.json"
MAX_EVENTS = 500

LOG_TS = re.compile(
    r"^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2},\d{3})\s+\[(\w+)\]\s+(.*)$"
)


def _load_timeline() -> dict[str, Any]:
    TIMELINE_FILE.parent.mkdir(parents=True, exist_ok=True)
    if TIMELINE_FILE.exists():
        try:
            return json.loads(TIMELINE_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"events": [], "seen": []}


def _save_timeline(data: dict[str, Any]) -> None:
    data["events"] = data["events"][-MAX_EVENTS:]
    data["seen"] = data["seen"][-MAX_EVENTS * 2 :]
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    TIMELINE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _classify_event(level: str, msg: str) -> str:
    if level == "ERROR":
        return "error"
    if "Batch" in msg and "products" in msg:
        return "ingest"
    if "Task done:" in msg or "Task start:" in msg:
        return "task"
    if "vision" in msg.lower() or "OCR" in msg or "images_processed" in msg:
        return "vision"
    if "paper" in msg.lower() or "arxiv" in msg.lower():
        return "research"
    if "Vision training export" in msg or "KG training" in msg or "training_samples" in msg:
        return "export"
    if "Cycle" in msg and "complete" in msg:
        return "cycle"
    if "Collected" in msg and "training images" in msg:
        return "vision"
    if "Bootstrap" in msg or "repo_sync" in msg:
        return "sync"
    return "info"


def _parse_log_lines(
    lines: list[str],
    source: str,
    seen: set[str],
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for line in lines:
        line = line.strip()
        if not line or line in seen:
            continue
        m = LOG_TS.match(line)
        if not m:
            continue
        ts_raw, level, msg = m.groups()
        if level not in ("INFO", "WARNING", "ERROR"):
            continue
        if "HTTP Request:" in msg and level == "INFO":
            continue

        kind = _classify_event(level, msg)
        try:
            ts = datetime.strptime(ts_raw, "%Y-%m-%d %H:%M:%S,%f").replace(tzinfo=timezone.utc)
            ts_iso = ts.isoformat()
        except ValueError:
            ts_iso = ts_raw

        events.append({
            "id": f"{source}:{hash(line) & 0xFFFFFF}",
            "source": source,
            "timestamp": ts_iso,
            "level": level,
            "kind": kind,
            "message": msg[:240],
        })
        seen.add(line)
    return events


def ingest_logs(digital_log: list[str], analog_log: list[str]) -> list[dict[str, Any]]:
    data = _load_timeline()
    seen = set(data.get("seen", []))
    new_events = _parse_log_lines(digital_log, "digital", seen) + _parse_log_lines(
        analog_log, "analog", seen
    )
    if new_events:
        data["events"] = data["events"] + new_events
        data["seen"] = list(seen)
        _save_timeline(data)
    return data["events"]


def get_timeline(limit: int = 80) -> list[dict[str, Any]]:
    data = _load_timeline()
    events = sorted(data.get("events", []), key=lambda e: e.get("timestamp", ""), reverse=True)
    return events[:limit]


def big_picture(digital: dict[str, Any], analog: dict[str, Any]) -> dict[str, Any]:
    """Aggregate progress metrics for hero view."""
    import math

    d_samples = sum(v.get("lines", 0) for v in (digital.get("samples") or {}).values())
    d_vision = digital.get("vision_sample_lines", 0) or sum(
        v.get("lines", 0) for v in (digital.get("vision_samples") or {}).values()
    )
    digital_done = (
        digital.get("cycles", 0) * 10
        + digital.get("repo_count", 0) * 50
        + digital.get("images", 0)
        + digital.get("papers_count", 0) * 5
        + d_samples
        + d_vision
        + digital.get("vision_processed", 0)
    )
    analog_done = (
        analog.get("products", 0) * 5
        + analog.get("kg_records", 0)
        + analog.get("vision_training_records", 0) * 2
        + analog.get("total_ingested_session", 0) * 3
        + analog.get("image_count", 0)
        + analog.get("cycle", 0) * 8
    )
    total_done = digital_done + analog_done
    digital_pct = min(99, round(100 * (1 - math.exp(-digital_done / 200)), 1)) if digital_done else 0
    analog_pct = min(99, round(100 * (1 - math.exp(-analog_done / 200)), 1)) if analog_done else 0
    combined_pct = min(99, round(100 * (1 - math.exp(-total_done / 350)), 1)) if total_done else 0

    return {
        "digital_done": digital_done,
        "analog_done": analog_done,
        "total_done": total_done,
        "digital_pct": digital_pct,
        "analog_pct": analog_pct,
        "combined_pct": combined_pct,
        "digital_blocks": min(400, digital_done),
        "analog_blocks": min(400, analog_done),
        "infinity_scale": max(0.12, min(1.0, 1.0 / (1 + math.log10(max(total_done, 1) + 9)))),
    }
