"""Product validation agent."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from project.confidence import record_flags, score_product_record, should_ingest
from project.models.product import Product
from project.scrapers.part_number import looks_like_ic_part

logger = logging.getLogger(__name__)

PART_NUMBER_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9\-_/\.]{1,31}$", re.I)


@dataclass
class ValidationIssue:
    """Single validation issue."""

    field: str
    message: str
    severity: str = "warning"


@dataclass
class ValidationResult:
    """Validation outcome."""

    valid: bool
    issues: list[ValidationIssue] = field(default_factory=list)
    confidence: float = 0.0

    def add(self, field: str, message: str, severity: str = "warning") -> None:
        self.issues.append(ValidationIssue(field=field, message=message, severity=severity))
        if severity == "error":
            self.valid = False


class ValidatorAgent:
    """Validate extracted product records before persistence."""

    REQUIRED_FIELDS = ("manufacturer", "part_number")

    def validate(self, product: Product) -> ValidationResult:
        result = ValidationResult(valid=True)
        confidence = score_product_record(product)
        result.confidence = confidence

        if product.raw_metadata.get("stub"):
            result.add(
                "raw_metadata",
                "Stub record from failed network crawl — rejected",
                severity="error",
            )

        if product.part_number and not looks_like_ic_part(product.part_number):
            result.add(
                "part_number",
                f"Part number looks like a slugified query: {product.part_number}",
                severity="error",
            )

        if not should_ingest(confidence) and not product.raw_metadata.get("stub"):
            result.add(
                "confidence",
                f"Confidence {confidence:.2f} below ingest threshold",
                severity="error",
            )

        for req in self.REQUIRED_FIELDS:
            if not getattr(product, req, None):
                result.add(req, f"Missing required field: {req}", severity="error")

        if product.part_number and not PART_NUMBER_PATTERN.match(product.part_number):
            result.add("part_number", "Part number format looks invalid", severity="warning")

        if product.pins is not None and (product.pins < 1 or product.pins > 2000):
            result.add("pins", f"Unusual pin count: {product.pins}", severity="warning")

        if product.voltage_min is not None and product.voltage_max is not None:
            if product.voltage_min > product.voltage_max:
                result.add(
                    "voltage",
                    "voltage_min exceeds voltage_max",
                    severity="error",
                )

        if not product.datasheet_url and not product.description:
            result.add(
                "datasheet_url",
                "No datasheet URL or description — low confidence record",
                severity="warning",
            )

        url_fields = (
            "datasheet_url",
            "reference_design_urls",
            "spice_model_urls",
            "ibis_model_urls",
        )
        for field_name in url_fields:
            value = getattr(product, field_name)
            urls = value if isinstance(value, list) else ([value] if value else [])
            for url in urls:
                url_str = str(url)
                if url_str and not url_str.startswith(("http://", "https://")):
                    result.add(field_name, f"Invalid URL: {url_str}", severity="warning")

        flags = record_flags(product)
        product.raw_metadata.update(flags)

        return result

    def filter_valid(self, products: list[Product]) -> list[Product]:
        """Return only products passing validation without errors."""
        valid: list[Product] = []
        for product in products:
            result = self.validate(product)
            if result.valid:
                valid.append(product)
            else:
                logger.warning(
                    "Rejected %s %s (confidence=%.2f): %s",
                    product.manufacturer,
                    product.part_number,
                    result.confidence,
                    [i.message for i in result.issues if i.severity == "error"],
                )
        return valid
