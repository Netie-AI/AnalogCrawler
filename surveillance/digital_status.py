"""Read live status from Digital Crawler (E:/Digital_KG)."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DIGITAL_ROOT = Path("E:/Digital_KG")
STATE_FILE = DIGITAL_ROOT / "state" / "daemon_state.json"
STORAGE_MANIFEST = DIGITAL_ROOT / "manifests" / "storage_manifest.json"
VISION_MANIFEST = DIGITAL_ROOT / "manifests" / "vision_manifest.json"
PAPERS_MANIFEST = DIGITAL_ROOT / "manifests" / "papers_manifest.json"
UNKNOWN_QUEUE = DIGITAL_ROOT / "manifests" / "unknown_queue.jsonl"
IMAGES_RAW = DIGITAL_ROOT / "images" / "raw"
ANNOTATED_DIR = DIGITAL_ROOT / "images" / "annotated"
PAPERS_JSONL = DIGITAL_ROOT / "papers" / "papers.jsonl"
PID_FILE = DIGITAL_ROOT / "state" / "daemon.pid"
LOG_FILE = DIGITAL_ROOT / "logs" / "daemon.log"
OVERLAY_FILE = Path(__file__).parent / "uploads" / "digital_overlay.json"

TASK_INTERVALS = {
    "repo_sync": 21600,
    "extract": 21600,
    "index": 43200,
    "graph": 43200,
    "docs": 3600,
    "vision": 7200,
    "papers": 86400,
    "github_discover": 7200,
    "orchestrator": 1800,
    "supabase_sync": 1800,
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


def _count_jsonl(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(1 for line in path.open(encoding="utf-8") if line.strip())


def _tail_log(path: Path, lines: int = 25) -> list[str]:
    if not path.exists():
        return ["(log not found — start Digital Crawler daemon)"]
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return content[-lines:]
    except OSError:
        return ["(unable to read log)"]


def _file_age_seconds(path: Path) -> float | None:
    if not path.exists():
        return None
    return datetime.now(timezone.utc).timestamp() - path.stat().st_mtime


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
    if PID_FILE.exists():
        try:
            pid = int(PID_FILE.read_text(encoding="utf-8").strip())
            if _pid_exists(pid):
                return True, pid
        except ValueError:
            pass
    log_age = _file_age_seconds(LOG_FILE)
    if log_age is not None and log_age < 600:
        return True, None
    return False, None


def _task_progress(name: str, info: dict) -> float:
    """0-1 progress until next scheduled run."""
    if info.get("last_error") and not info.get("last_success"):
        return 0.0
    overlay_tasks = {}
    last = info.get("last_success")
    if not last:
        return 0.05
    try:
        last_dt = datetime.fromisoformat(last.replace("Z", "+00:00"))
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(timezone.utc) - last_dt).total_seconds()
        interval = TASK_INTERVALS.get(name, 3600)
        return min(1.0, elapsed / interval)
    except ValueError:
        return 0.5


def _recent_thumbnails(limit: int = 8) -> list[dict[str, str]]:
    if not IMAGES_RAW.exists():
        return []
    images: list[Path] = []
    for p in IMAGES_RAW.rglob("*"):
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            images.append(p)
    images.sort(key=lambda x: x.stat().st_mtime, reverse=True)
    out: list[dict[str, str]] = []
    for p in images[:limit]:
        rel = p.relative_to(DIGITAL_ROOT).as_posix()
        ann_path = ANNOTATED_DIR / f"{p.stem}.json"
        category = "unknown"
        if ann_path.exists():
            try:
                ann = json.loads(ann_path.read_text(encoding="utf-8"))
                category = ann.get("circuit_category", category)
            except json.JSONDecodeError:
                pass
        out.append({
            "path": rel,
            "url": f"/api/media/digital/{rel}",
            "category": category,
            "repo": p.parts[-3] if len(p.parts) > 3 else "",
        })
    return out


def _count_images_raw() -> int:
    if not IMAGES_RAW.exists():
        return 0
    return sum(1 for p in IMAGES_RAW.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_EXTS)


def collect_status() -> dict[str, Any]:
    state: dict[str, Any] = {}
    if STATE_FILE.exists():
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            state = {"error": "invalid daemon_state.json"}

    manifest: dict[str, Any] = {}
    if STORAGE_MANIFEST.exists():
        try:
            manifest = json.loads(STORAGE_MANIFEST.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            manifest = {}

    vision_m: dict[str, Any] = {}
    if VISION_MANIFEST.exists():
        try:
            vision_m = json.loads(VISION_MANIFEST.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass

    papers_m: dict[str, Any] = {}
    if PAPERS_MANIFEST.exists():
        try:
            papers_m = json.loads(PAPERS_MANIFEST.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass

    log_age = _file_age_seconds(LOG_FILE)
    running, pid = _daemon_running()

    overlay: dict[str, Any] = {}
    if OVERLAY_FILE.exists():
        try:
            overlay = json.loads(OVERLAY_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass

    tasks_raw = state.get("tasks", {})
    task_rows = []
    for name, info in tasks_raw.items():
        progress = _task_progress(name, info)
        overlay_task = next((t for t in overlay.get("tasks", []) if t.get("name") == name), None)
        if overlay_task and "progress" in overlay_task:
            progress = float(overlay_task["progress"])
        task_rows.append({
            "name": name,
            "progress": round(progress, 3),
            "last_success": info.get("last_success"),
            "last_error": (info.get("last_error") or {}).get("message"),
            "interval_s": TASK_INTERVALS.get(name, 3600),
        })

    vision_sample_lines = sum(v.get("lines", 0) for v in (manifest.get("vision_samples") or {}).values())

    status = {
        "crawler": "digital",
        "title": "Digital Crawler",
        "subtitle": "RTL → tapeout · EDA · vision/OCR · papers",
        "running": running,
        "pid": pid,
        "root": str(DIGITAL_ROOT),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "cycles": state.get("cycles", 0),
        "started_at": state.get("started_at"),
        "state_updated_at": state.get("updated_at"),
        "repos": manifest.get("repos", []),
        "repo_count": len(manifest.get("repos", [])),
        "images": manifest.get("images", 0) or _count_images_raw(),
        "unknown_queue": manifest.get("unknown_queue", 0) or _count_jsonl(UNKNOWN_QUEUE),
        "papers_count": papers_m.get("count", 0) or _count_jsonl(PAPERS_JSONL),
        "vision_processed": vision_m.get("images_processed", 0),
        "vision_training_samples": vision_m.get("training_samples", 0),
        "vision_sample_lines": vision_sample_lines,
        "category_breakdown": vision_m.get("categories", {}),
        "pd_coverage": vision_m.get("pd_concept_coverage", {}),
        "samples": manifest.get("samples", {}),
        "vision_samples": manifest.get("vision_samples", {}),
        "thumbnails": _recent_thumbnails(),
        "flags": {
            "knowledge_graph": manifest.get("knowledge_graph", False),
            "rag_index": manifest.get("rag_index", False),
            "docs_manifest": manifest.get("docs_manifest", False),
            "vision_manifest": manifest.get("vision_manifest", False) or bool(vision_m),
            "papers_manifest": manifest.get("papers_manifest", False) or bool(papers_m),
        },
        "tasks": task_rows,
        "log_tail": _tail_log(LOG_FILE),
        "log_path": str(LOG_FILE),
        "overlay_message": overlay.get("message"),
        "start_script": r"C:\Users\oojia\Digital Crawler\scripts\start_daemon.ps1",
        "overlay": overlay,
    }
    status.update(overlay.get("stats", {}))
    return status
