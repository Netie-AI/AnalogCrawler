"""Package and mechanical information models."""

from __future__ import annotations

from pydantic import BaseModel, Field


class PackageDimensions(BaseModel):
    """Mechanical package dimensions in millimeters."""

    length: float | None = None
    width: float | None = None
    height: float | None = None
    pitch: float | None = None


class PackageInfo(BaseModel):
    """IC package metadata."""

    name: str
    pin_count: int | None = None
    package_type: str | None = None
    dimensions: PackageDimensions = Field(default_factory=PackageDimensions)
    thermal_pad: bool = False
    lead_free: bool | None = None
    moisture_sensitivity: str | None = None
