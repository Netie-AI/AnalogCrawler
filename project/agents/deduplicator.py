"""Deduplication agent for merged product records."""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Iterable

from project.models.product import Product

logger = logging.getLogger(__name__)


class DeduplicatorAgent:
    """Deduplicate and merge product records from multiple sources."""

    def content_hash(self, product: Product) -> str:
        """Compute stable hash over core product fields."""
        key_fields = {
            "manufacturer": product.manufacturer.lower(),
            "part_number": product.part_number.upper(),
            "description": product.description,
            "category": product.category.value,
            "package": product.package,
            "pins": product.pins,
            "datasheet_url": str(product.datasheet_url) if product.datasheet_url else None,
        }
        payload = json.dumps(key_fields, sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()

    def dedupe_key(self, product: Product) -> tuple[str, str]:
        """Primary deduplication key."""
        return (product.manufacturer.lower(), product.part_number.upper())

    def deduplicate(self, products: Iterable[Product]) -> list[Product]:
        """Remove duplicates, keeping the richest record."""
        merged: dict[tuple[str, str], Product] = {}
        for product in products:
            key = self.dedupe_key(product)
            product.content_hash = self.content_hash(product)
            if key not in merged:
                merged[key] = product
            else:
                merged[key] = self.merge(merged[key], product)
        return list(merged.values())

    def merge(self, primary: Product, secondary: Product) -> Product:
        """Merge secondary into primary, preferring non-empty fields."""
        list_fields = (
            "reference_design_urls",
            "eval_board_urls",
            "application_note_urls",
            "spice_model_urls",
            "ibis_model_urls",
            "pcb_urls",
            "bom_urls",
            "typical_circuit_urls",
            "schematic_urls",
            "image_urls",
            "related_products",
            "application_use_cases",
            "forum_discussions",
            "patents",
            "github_repos",
        )
        scalar_fields = (
            "description",
            "subcategory",
            "family",
            "package",
            "pins",
            "voltage_min",
            "voltage_max",
            "current_max",
            "frequency_max",
            "application",
            "datasheet_url",
        )

        for field in scalar_fields:
            if getattr(primary, field) is None and getattr(secondary, field) is not None:
                setattr(primary, field, getattr(secondary, field))

        for field in list_fields:
            existing = getattr(primary, field)
            incoming = getattr(secondary, field)
            combined = list(existing)
            seen = {json.dumps(x, default=str) if hasattr(x, "model_dump") else str(x) for x in existing}
            for item in incoming:
                key = json.dumps(item, default=str) if hasattr(item, "model_dump") else str(item)
                if key not in seen:
                    combined.append(item)
                    seen.add(key)
            setattr(primary, field, combined)

        primary.raw_metadata = {**secondary.raw_metadata, **primary.raw_metadata}
        if secondary.electrical_params:
            primary.electrical_params = {**secondary.electrical_params, **primary.electrical_params}
        primary.content_hash = self.content_hash(primary)
        return primary
