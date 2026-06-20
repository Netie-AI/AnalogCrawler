"""Open-set classification for unknown parts and uncertain categories."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from project.models.product import CATEGORY_KEYWORDS, CircuitCategory, classify_category
from project.models.training import VisionTrainingRecord

logger = logging.getLogger(__name__)

OPENS_THRESHOLD = 0.35


@dataclass
class OpenSetResult:
    category: CircuitCategory
    confidence: float
    is_unknown: bool
    suggested_category: str | None
    top_scores: dict[str, float]
    reasoning: str


class OpenSetClassifier:
    """
    Classify parts/images when category is uncertain.
    Uses keyword scoring across all categories; below threshold → Unknown + suggestion.
    """

    def classify_text(self, text: str, part_number: str = "") -> OpenSetResult:
        normalized = (text + " " + part_number).lower()
        scores: dict[str, float] = {}

        for category, keywords in CATEGORY_KEYWORDS.items():
            hits = sum(1 for kw in keywords if kw in normalized)
            if hits:
                scores[category.value] = hits / len(keywords)

        if not scores:
            return OpenSetResult(
                category=CircuitCategory.UNKNOWN,
                confidence=0.0,
                is_unknown=True,
                suggested_category=None,
                top_scores={},
                reasoning="no keyword matches",
            )

        best_cat = max(scores, key=scores.get)
        best_score = scores[best_cat]
        is_unknown = best_score < OPENS_THRESHOLD

        return OpenSetResult(
            category=CircuitCategory.UNKNOWN if is_unknown else CircuitCategory(best_cat),
            confidence=best_score,
            is_unknown=is_unknown,
            suggested_category=best_cat if is_unknown else None,
            top_scores=dict(sorted(scores.items(), key=lambda x: -x[1])[:5]),
            reasoning=f"top={best_cat} score={best_score:.2f}",
        )

    def apply_to_record(self, record: VisionTrainingRecord) -> VisionTrainingRecord:
        result = self.classify_text(record.ocr_text, record.part_number)
        if result.is_unknown:
            record.is_unknown_openset = True
            record.category = "Unknown"
            record.suggested_category = result.suggested_category
            record.classification_confidence = result.confidence
        elif record.category == "Unknown":
            record.category = result.category.value
            record.classification_confidence = max(record.classification_confidence, result.confidence)
            record.is_unknown_openset = False
        record.metadata["openset_scores"] = result.top_scores
        record.metadata["openset_reasoning"] = result.reasoning
        return record
