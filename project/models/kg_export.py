"""Knowledge-graph training export schema (Neo4j / ML-ready JSONL)."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class GraphEdgeType(str, Enum):
    """Labeled relationship types for the analog IC knowledge graph."""

    HAS_DATASHEET = "HAS_DATASHEET"
    HAS_REFERENCE_DESIGN = "HAS_REFERENCE_DESIGN"
    HAS_EVAL_BOARD = "HAS_EVAL_BOARD"
    HAS_APPLICATION_NOTE = "HAS_APPLICATION_NOTE"
    HAS_SCHEMATIC = "HAS_SCHEMATIC"
    HAS_BOM = "HAS_BOM"
    HAS_PCB = "HAS_PCB"
    TYPICAL_FOR = "TYPICAL_FOR"
    USED_WITH = "USED_WITH"
    CROSS_REF = "CROSS_REF"
    IMPLEMENTS_METHOD = "IMPLEMENTS_METHOD"


class MethodologyTag(str, Enum):
    """Public methodology / provenance tags (not proprietary content)."""

    INDUSTRY_STANDARD = "industry_standard"
    REFERENCE_DESIGN_METHOD = "reference_design_method"
    MANUFACTURER_DATASHEET = "manufacturer_datasheet"
    APPLICATION_NOTE = "application_note"
    EVAL_BOARD_DOCUMENTATION = "eval_board_documentation"
    PUBLIC_INDEX = "public_index"


class KGNodeRecord(BaseModel):
    """Single labeled graph node for JSONL export."""

    record_type: str = "node"
    label: str
    id: str
    properties: dict[str, Any] = Field(default_factory=dict)


class KGEdgeRecord(BaseModel):
    """Single labeled graph edge for JSONL export."""

    record_type: str = "edge"
    type: GraphEdgeType
    source: str
    target: str
    properties: dict[str, Any] = Field(default_factory=dict)


def kg_record_to_dict(record: KGNodeRecord | KGEdgeRecord) -> dict[str, Any]:
    """Serialize a KG record for JSONL output."""
    return record.model_dump(mode="json")
