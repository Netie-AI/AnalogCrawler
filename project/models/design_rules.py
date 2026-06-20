"""Design rule extraction heuristics for spacing, crosstalk, footprint."""

from __future__ import annotations

import re

from project.models.training import DesignRule

SPACING_PATTERNS = [
    (r"(?:within|less than|max(?:imum)?)\s*([\d.]+)\s*(mm|mil|cm)\s*(?:of|from)", "spacing"),
    (r"place\s+(?:capacitor|c\d+|decoupling).*?([\d.]+)\s*(mm|mil)", "decoupling"),
    (r"keep\s+(?:away|clearance).*?([\d.]+)\s*(mm|mil)", "spacing"),
    (r"minimum\s+(?:distance|spacing).*?([\d.]+)\s*(mm|mil)", "spacing"),
]

CROSSTALK_PATTERNS = [
    (r"crosstalk", "crosstalk"),
    (r"keep\s+(?:analog|signal).*?(?:away|separate).*?(?:switch|power|digital)", "crosstalk"),
    (r"guard\s+(?:ring|trace)", "crosstalk"),
    (r"split\s+(?:ground|plane)", "crosstalk"),
    (r"isolate\s+(?:analog|sensitive)", "crosstalk"),
]

FOOTPRINT_PATTERNS = [
    (r"(?:recommended|standard)\s+(?:land|footprint|pad)\s+pattern", "footprint"),
    (r"(?:exposed|thermal)\s+pad", "footprint"),
    (r"(?:solder|stencil)\s+(?:aperture|mask)", "footprint"),
    (r"(qfn|son|soic|sot|dfn|bga|wlcsp)[-\d]*\s+(?:footprint|package)", "footprint"),
]


def extract_design_rules(text: str, source: str = "datasheet") -> tuple[list[DesignRule], list[str], list[str], list[str]]:
    """Extract design rules, spacing, crosstalk, footprint notes from text."""
    lower = text.lower()
    rules: list[DesignRule] = []
    spacing: list[str] = []
    crosstalk: list[str] = []
    footprint: list[str] = []

    for pattern, rule_type in SPACING_PATTERNS:
        for match in re.finditer(pattern, lower):
            val, unit = match.group(1), match.group(2)
            sentence = _sentence_around(text, match.start())
            rules.append(
                DesignRule(
                    rule_type=rule_type,
                    rule=sentence,
                    value=val,
                    unit=unit,
                    source=source,
                    confidence=0.7,
                )
            )
            spacing.append(sentence)

    for pattern, rule_type in CROSSTALK_PATTERNS:
        for match in re.finditer(pattern, lower):
            sentence = _sentence_around(text, match.start())
            rules.append(DesignRule(rule_type=rule_type, rule=sentence, source=source, confidence=0.65))
            crosstalk.append(sentence)

    for pattern, rule_type in FOOTPRINT_PATTERNS:
        for match in re.finditer(pattern, lower):
            sentence = _sentence_around(text, match.start())
            rules.append(DesignRule(rule_type=rule_type, rule=sentence, source=source, confidence=0.6))
            footprint.append(sentence)

    return rules, spacing, crosstalk, footprint


def _sentence_around(text: str, pos: int, window: int = 120) -> str:
    start = max(0, pos - window // 2)
    end = min(len(text), pos + window // 2)
    snippet = text[start:end].strip()
    snippet = re.sub(r"\s+", " ", snippet)
    return snippet[:200]
