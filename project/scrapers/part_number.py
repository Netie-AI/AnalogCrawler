"""Heuristics for validating IC part numbers vs slugified search queries."""

from __future__ import annotations

import re

PART_NUMBER_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9\-_/\.]{2,31}$", re.I)

PART_NUMBER_EXTRACT = re.compile(
    r"\b("
    r"(?:TPS|TLV|LM|SN|INA|ADS|OPA|TMP|MSP|CD|NE|MAX|MCP|DRV|TPA|LTC|AD|STM32|RT|RS|"
    r"TL|UA|MC|PIC|AT|XC|ISL|LT|MIC|NCP|AP|BD|HT|SG|IRF|FAN|CAT|ST|MP|BQ|REF|FDC|PCM|DRV)"
    r"[A-Z0-9\-_/\.]{1,20}"
    r")\b",
    re.I,
)

KNOWN_PREFIXES = (
    "LM", "TPS", "TLV", "SN", "INA", "ADS", "OPA", "TMP", "MSP", "CD", "NE",
    "MAX", "MCP", "DRV", "TPA", "LTC", "AD", "STM32", "ESP32", "RT", "RS",
    "TL", "UA", "MC", "PIC", "AT", "XC", "ISL", "LT", "MIC", "NCP", "AP",
    "BD", "HT", "SG", "IRF", "FAN", "CAT", "ST", "MP", "BQ", "REF", "FDC",
    "PCM",
)

CATEGORY_TOKENS = frozenset({
    "AFE", "ADC", "DAC", "LDO", "PHY", "PMIC", "GPIO", "PLL", "PWM", "CAN",
    "RS485", "RS232", "USB", "OLED", "LCD", "LED", "RF", "OPAMP",
    "COMPARATOR", "TIMER", "CLOCK", "MOTOR", "TOUCH", "AUDIO", "BATTERY",
    "VOLTAGE", "CURRENT", "SENSE", "REFERENCE", "FRONT", "END", "CONTROLLER",
    "DRIVER", "EXPANDER", "TRANSLATOR", "GENERATOR", "CONVERTER", "CHARGER",
    "CODEC", "AMPLIFIER", "INSTRUMENTATION", "BUCK", "BOOST", "PUMP",
})


def slug_from_query(query: str) -> str:
    return query.upper().replace(" ", "-")[:32]


def _core_part_check(token: str) -> bool:
    """Part token validation without query context."""
    if not token or not PART_NUMBER_PATTERN.match(token):
        return False
    if token in CATEGORY_TOKENS:
        return False
    if token.count("-") >= 2 and not any(ch.isdigit() for ch in token):
        return False
    if any(token.startswith(prefix) for prefix in KNOWN_PREFIXES):
        return True
    return any(ch.isdigit() for ch in token)


def is_category_query(query: str) -> bool:
    """True when query is a product category, not a specific part number."""
    q = query.strip()
    if not q:
        return True
    if " " in q:
        return True
    upper = q.upper()
    if upper in CATEGORY_TOKENS:
        return True
    return not _core_part_check(upper)


def extract_part_numbers(text: str, limit: int = 10) -> list[str]:
    """Pull plausible MPN tokens from free text (README, repo name, etc.)."""
    seen: set[str] = set()
    found: list[str] = []
    for match in PART_NUMBER_EXTRACT.finditer(text or ""):
        token = match.group(1).upper().strip("-_.")
        if token in seen or token in CATEGORY_TOKENS:
            continue
        if not _core_part_check(token):
            continue
        seen.add(token)
        found.append(token)
        if len(found) >= limit:
            break
    return found


def looks_like_ic_part(part: str, query: str | None = None) -> bool:
    """Return True when a string plausibly names a real catalog part."""
    token = (part or "").upper().strip()
    if not _core_part_check(token):
        return False
    if query and is_category_query(query) and token == slug_from_query(query):
        return False
    return True
