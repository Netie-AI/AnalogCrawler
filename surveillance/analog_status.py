"""Read live status from Analog Crawler (E:/Analog KG)."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ANALOG_ROOT = Path("E:/Analog KG")
PID_FILE = ANALOG_ROOT / "state" / "daemon.pid"
MANIFEST_FILE = ANALOG_ROOT / "exports" / "daemon_manifest.json"
TRAINING_MANIFEST = ANALOG_ROOT / "training" / "training_manifest.json"
PRODUCTS_FILE = ANALOG_ROOT / "exports" / "products.json"
KG_FILE = ANALOG_ROOT / "exports" / "kg_training.jsonl"
VISION_FILE = ANALOG_ROOT / "training" / "vision_training.jsonl"
IMAGES_ROOT = ANALOG_ROOT / "images"
UNKNOWN_QUEUE = ANALOG_ROOT / "training" / "unknown_queue.jsonl"
LOG_FILE = ANALOG_ROOT / "logs" / "daemon.log"
DAG_SPEC = Path(__file__).resolve().parent.parent / "project" / "orchestration" / "dag.yaml"
OVERLAY_FILE = Path(__file__).parent / "uploads" / "analog_overlay.json"

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}
DAG_NODES = [
    "search", "scrape", "collect_images", "vision_scan", "classify_unknown",
    "organize_research", "extract", "store", "export_training", "export",
]


def _count_jsonl(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(1 for line in path.open(encoding="utf-8") if line.strip())


def _count_images() -> int:
    if not IMAGES_ROOT.exists():
        return 0
    return sum(1 for p in IMAGES_ROOT.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_EXTS)


def _tail_log(path: Path, lines: int = 25) -> list[str]:
    if not path.exists():
        return ["(log not found — start Analog Crawler daemon)"]
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return content[-lines:]
    except OSError:
        return ["(unable to read log)"]


def _pid_exists(pid: int) -> bool:
    if sys.platform == "win32":
        try:
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            return False
        except Exception:
            return False
    try:
        import os
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _daemon_running() -> tuple[bool, int | None]:
    if not PID_FILE.exists():
        if LOG_FILE.exists():
            age = datetime.now(timezone.utc).timestamp() - LOG_FILE.stat().st_mtime
            return age < 600, None
        return False, None
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
    except ValueError:
        return False, None
    if _pid_exists(pid):
        return True, pid
    if LOG_FILE.exists():
        age = datetime.now(timezone.utc).timestamp() - LOG_FILE.stat().st_mtime
        return age < 600, pid
    return False, pid


def _recent_thumbnails(limit: int = 8) -> list[dict[str, str]]:
    if not IMAGES_ROOT.exists():
        return []
    images: list[Path] = []
    for p in IMAGES_ROOT.rglob("*"):
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            images.append(p)
    images.sort(key=lambda x: x.stat().st_mtime, reverse=True)
    out: list[dict[str, str]] = []
    for p in images[:limit]:
        rel = p.relative_to(ANALOG_ROOT).as_posix()
        parts = p.parts
        part_name = parts[-2] if len(parts) >= 2 else p.stem
        out.append({
            "path": rel,
            "url": f"/api/media/analog/{rel}",
            "category": "schematic",
            "part": part_name,
        })
    return out


def _dag_task_rows(manifest: dict, overlay: dict, tm: dict) -> list[dict]:
    overlay_map = {t.get("name"): t for t in overlay.get("tasks", [])}
    node_stats = manifest.get("dag_nodes", {}) or tm.get("dag_nodes", {})
    rows = []
    for node in DAG_NODES:
        ov = overlay_map.get(node, {})
        stats = node_stats.get(node, {})
        progress = ov.get("progress", stats.get("progress", 0.0))
        if stats.get("last_run") and float(progress) <= 0.0:
            progress = 1.0 if not stats.get("last_error") else 0.5
        if manifest.get("running") and node == manifest.get("current_node"):
            progress = max(float(progress), 0.6)
        rows.append({
            "name": node,
            "progress": round(min(1.0, float(progress)), 3),
            "last_run": stats.get("last_run") or ov.get("last_success"),
            "count": stats.get("count", 0),
        })
    return rows


def collect_status() -> dict[str, Any]:
    running, pid = _daemon_running()

    manifest: dict[str, Any] = {}
    if MANIFEST_FILE.exists():
        try:
            manifest = json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass

    training_manifest: dict[str, Any] = {}
    if TRAINING_MANIFEST.exists():
        try:
            training_manifest = json.loads(TRAINING_MANIFEST.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass

    product_count = 0
    if PRODUCTS_FILE.exists():
        try:
            data = json.loads(PRODUCTS_FILE.read_text(encoding="utf-8"))
            product_count = len(data) if isinstance(data, list) else 1
        except json.JSONDecodeError:
            pass

    overlay: dict[str, Any] = {}
    if OVERLAY_FILE.exists():
        try:
            overlay = json.loads(OVERLAY_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass

    status = {
        "crawler": "analog",
        "title": "Analog Crawler",
        "subtitle": "TI · Run-IC · schematics · vision KG · open-set",
        "running": running,
        "pid": pid,
        "root": str(ANALOG_ROOT),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "cycle": manifest.get("cycle", 0),
        "cycle_ingested": manifest.get("cycle_ingested", 0),
        "total_ingested_session": manifest.get("total_ingested_session", 0),
        "manifest_updated_at": manifest.get("updated_at"),
        "products": product_count,
        "kg_records": _count_jsonl(KG_FILE),
        "vision_training_records": _count_jsonl(VISION_FILE),
        "image_count": _count_images(),
        "unknown_queue": _count_jsonl(UNKNOWN_QUEUE),
        "training_manifest": training_manifest,
        "paper_topics": training_manifest.get("paper_topics", manifest.get("paper_topics", {})),
        "thumbnails": _recent_thumbnails(),
        "dag_mode": manifest.get("dag_mode", True),
        "scrape_manifest": manifest.get("scrape_manifest", {}),
        "cycle_scrape_errors": manifest.get("cycle_scrape_errors", 0),
        "total_scrape_errors": manifest.get("total_scrape_errors", 0),
        "dag_nodes": DAG_NODES,
        "tasks": _dag_task_rows(manifest, overlay, training_manifest),
        "log_tail": _tail_log(LOG_FILE),
        "log_path": str(LOG_FILE),
        "overlay_message": overlay.get("message"),
        "start_script": r"C:\Users\oojia\Analog Crawler\scripts\start_daemon.ps1",
        "overlay": overlay,
    }
    status.update(overlay.get("stats", {}))
    return status
