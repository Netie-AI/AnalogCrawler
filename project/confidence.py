"""Tiered confidence scoring for scraped product records (OpenAnalog-inspired)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from project.models.product import CircuitCategory, Product, ProductCreate


class ConfidenceAction(str, Enum):
    AUTO_ACCEPT = "auto_accept"
    NEEDS_REVIEW = "needs_review"
    HOLD = "hold"
    REJECT = "reject"


@dataclass
class ConfidenceDecision:
    score: float
    action: ConfidenceAction
    reason: str


def score_product_record(
    product: Product | ProductCreate,
) -> float:
    """Score 0.0–1.0 based on metadata richness and provenance."""
    meta = product.raw_metadata or {}
    if meta.get("stub"):
        return 0.0

    score = 0.15  # base for having manufacturer + part number

    if product.datasheet_url:
        score += 0.20
    if product.description and len(product.description) > 20:
        score += 0.10
    if meta.get("pdf_specs"):
        score += 0.20
    if meta.get("pdf_fetch_ok") is False:
        score -= 0.15
    if meta.get("pdf_path"):
        score += 0.10
    elif product.datasheet_url and meta.get("pdf_fetch_ok") is False:
        score -= 0.10  # guessed datasheet URL that 404'd
    if product.pins:
        score += 0.05
    if product.package:
        score += 0.05
    if product.category and product.category != CircuitCategory.UNKNOWN:
        score += 0.10
    if product.voltage_min is not None or product.voltage_max is not None:
        score += 0.05
    if product.reference_design_urls:
        score += 0.05
    if product.spice_model_urls:
        score += 0.05

    return max(0.0, min(score, 1.0))


def decide(score: float) -> ConfidenceDecision:
    if score >= 0.85:
        return ConfidenceDecision(score, ConfidenceAction.AUTO_ACCEPT, "high confidence")
    if score >= 0.65:
        return ConfidenceDecision(
            score, ConfidenceAction.NEEDS_REVIEW, "accepted with review flag"
        )
    if score >= 0.45:
        return ConfidenceDecision(score, ConfidenceAction.HOLD, "ambiguous — needs enrichment")
    return ConfidenceDecision(score, ConfidenceAction.REJECT, "below threshold")


def should_ingest(score: float) -> bool:
    return decide(score).action in (
        ConfidenceAction.AUTO_ACCEPT,
        ConfidenceAction.NEEDS_REVIEW,
    )


def kg_tier(score: float) -> str | None:
    if score >= 0.90:
        return "gold"
    if score >= 0.75:
        return "silver"
    if score >= 0.65:
        return "bronze"
    return None


def record_flags(product: Product | ProductCreate) -> dict[str, Any]:
    score = score_product_record(product)
    decision = decide(score)
    return {
        "confidence": round(score, 3),
        "confidence_action": decision.action.value,
        "needs_review": decision.action == ConfidenceAction.NEEDS_REVIEW,
        "kg_tier": kg_tier(score),
    }
