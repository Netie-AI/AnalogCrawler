"""Training dataset models for vision/OCR fine-tuning and circuit recognition."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class ImageAssetType(str, Enum):
    BLOCK_DIAGRAM = "block_diagram"
    PINOUT = "pinout"
    TYPICAL_APPLICATION = "typical_application_circuit"
    EVAL_SCHEMATIC = "eval_schematic"
    PCB_LAYOUT = "pcb_layout"
    FOOTPRINT = "footprint"
    PACKAGE_DRAWING = "package_drawing"
    TIMING_DIAGRAM = "timing_diagram"
    UNKNOWN = "unknown"


class CircuitConnection(BaseModel):
    """Net connection extracted from schematic OCR or parser."""

    net: str
    from_ref: str | None = None
    to_ref: str | None = None
    component_refs: list[str] = Field(default_factory=list)
    confidence: float = 0.0


class DesignRule(BaseModel):
    """Layout/design guidance: spacing, crosstalk, decoupling, footprint."""

    rule_type: str  # spacing, crosstalk, decoupling, footprint, thermal, emi
    rule: str
    value: str | None = None
    unit: str | None = None
    source: str | None = None
    confidence: float = 0.0


class ResearchPaperRecord(BaseModel):
    """Classified research paper linked to product/category."""

    title: str
    url: str
    doi: str | None = None
    year: int | None = None
    category: str | None = None
    use_cases: list[str] = Field(default_factory=list)
    methodology_tags: list[str] = Field(default_factory=list)
    source: str = "openalex"


class VisionTrainingRecord(BaseModel):
    """Single training sample: image + labels + OCR + connections + prompts."""

    record_id: UUID = Field(default_factory=uuid4)
    image_path: str
    image_url: str | None = None
    image_type: ImageAssetType = ImageAssetType.UNKNOWN
    part_number: str
    manufacturer: str
    category: str = "Unknown"
    subcategory: str | None = None
    package: str | None = None
    footprint: str | None = None

    ocr_text: str = ""
    ocr_confidence: float | None = None
    ocr_engine: str | None = None

    connections: list[CircuitConnection] = Field(default_factory=list)
    components_detected: list[str] = Field(default_factory=list)
    nets_detected: list[str] = Field(default_factory=list)

    design_rules: list[DesignRule] = Field(default_factory=list)
    spacing_notes: list[str] = Field(default_factory=list)
    crosstalk_notes: list[str] = Field(default_factory=list)
    footprint_notes: list[str] = Field(default_factory=list)

    classification_confidence: float = 0.0
    is_unknown_openset: bool = False
    suggested_category: str | None = None

    research_papers: list[ResearchPaperRecord] = Field(default_factory=list)
    prompts: dict[str, str] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.utcnow)

    def to_training_jsonl(self) -> dict[str, Any]:
        return {
            "record_type": "vision_training",
            "record_id": str(self.record_id),
            "image_path": self.image_path,
            "image_url": self.image_url,
            "image_type": self.image_type.value,
            "part_number": self.part_number,
            "manufacturer": self.manufacturer,
            "category": self.category,
            "subcategory": self.subcategory,
            "package": self.package,
            "footprint": self.footprint,
            "ocr_text": self.ocr_text,
            "ocr_confidence": self.ocr_confidence,
            "connections": [c.model_dump() for c in self.connections],
            "components_detected": self.components_detected,
            "nets_detected": self.nets_detected,
            "design_rules": [r.model_dump() for r in self.design_rules],
            "spacing_notes": self.spacing_notes,
            "crosstalk_notes": self.crosstalk_notes,
            "footprint_notes": self.footprint_notes,
            "classification_confidence": self.classification_confidence,
            "is_unknown_openset": self.is_unknown_openset,
            "suggested_category": self.suggested_category,
            "research_papers": [p.model_dump() for p in self.research_papers],
            "prompts": self.prompts,
            "metadata": self.metadata,
        }
