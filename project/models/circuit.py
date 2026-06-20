"""Circuit-related models: pinouts, application circuits, BOM."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, HttpUrl


class PinDefinition(BaseModel):
    """Single pin definition."""

    number: str | int
    name: str
    function: str | None = None
    type: str | None = None


class Pinout(BaseModel):
    """Product pinout extracted from datasheet or package drawing."""

    package: str | None = None
    pins: list[PinDefinition] = Field(default_factory=list)
    source_url: HttpUrl | str | None = None


class BOMEntry(BaseModel):
    """Bill of materials line item from reference design."""

    reference: str | None = None
    quantity: int | None = None
    value: str | None = None
    manufacturer: str | None = None
    part_number: str | None = None
    description: str | None = None


class ApplicationCircuit(BaseModel):
    """Typical or evaluation application circuit."""

    name: str
    description: str | None = None
    schematic_url: HttpUrl | str | None = None
    bom: list[BOMEntry] = Field(default_factory=list)
    notes: str | None = None


class BlockDiagram(BaseModel):
    """Functional block diagram metadata."""

    title: str | None = None
    image_url: HttpUrl | str | None = None
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    connections: list[dict[str, str]] = Field(default_factory=list)
