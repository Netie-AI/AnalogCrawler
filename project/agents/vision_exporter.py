"""Export vision training dataset to E:\\Analog KG\\training."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from project.models.training import VisionTrainingRecord

logger = logging.getLogger(__name__)


class VisionTrainingExporter:
    """Write labeled image training records for fine-tuning pipelines."""

    def __init__(self, export_dir: Path) -> None:
        self.export_dir = export_dir
        self.export_dir.mkdir(parents=True, exist_ok=True)
        self.jsonl_path = export_dir / "vision_training.jsonl"
        self.manifest_path = export_dir / "training_manifest.json"
        self._seen_ids: set[str] = set()
        self._load_existing_ids()

    def _load_existing_ids(self) -> None:
        if not self.jsonl_path.exists():
            return
        with self.jsonl_path.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                    rid = row.get("record_id") or row.get("image_path")
                    if rid:
                        self._seen_ids.add(rid)
                except json.JSONDecodeError:
                    continue

    def append_records(self, records: list[VisionTrainingRecord]) -> int:
        added = 0
        with self.jsonl_path.open("a", encoding="utf-8") as fh:
            for record in records:
                key = str(record.record_id)
                if key in self._seen_ids:
                    continue
                self._seen_ids.add(key)
                fh.write(json.dumps(record.to_training_jsonl(), ensure_ascii=False) + "\n")
                added += 1
        return added

    def write_manifest(self, stats: dict) -> None:
        self.manifest_path.write_text(json.dumps(stats, indent=2), encoding="utf-8")

    def export_coco_stub(self, records: list[VisionTrainingRecord]) -> Path:
        """Minimal COCO-format stub for vision model training tools."""
        coco_path = self.export_dir / "annotations_coco.json"
        images = []
        annotations = []
        for idx, rec in enumerate(records):
            images.append(
                {
                    "id": idx,
                    "file_name": rec.image_path,
                    "width": rec.metadata.get("width", 0),
                    "height": rec.metadata.get("height", 0),
                }
            )
            annotations.append(
                {
                    "id": idx,
                    "image_id": idx,
                    "category": rec.category,
                    "image_type": rec.image_type.value,
                    "ocr_text": rec.ocr_text[:500],
                }
            )
        coco = {"images": images, "annotations": annotations, "categories": list({r.category for r in records})}
        coco_path.write_text(json.dumps(coco, indent=2), encoding="utf-8")
        return coco_path
