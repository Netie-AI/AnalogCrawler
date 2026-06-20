"""SPICE and IBIS model file parser."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class SpiceParseResult:
    """Structured SPICE model parse output."""

    file_path: Path
    model_type: str | None = None
    subcircuit_name: str | None = None
    parameters: dict[str, str] = field(default_factory=dict)
    pins: list[str] = field(default_factory=list)
    raw_header: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


class SpiceParser:
    """Parse publicly provided SPICE (.lib, .subckt) and IBIS (.ibs) models."""

    def parse(self, file_path: Path | str) -> SpiceParseResult:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Model file not found: {path}")

        suffix = path.suffix.lower()
        if suffix == ".ibs":
            return self._parse_ibis(path)
        return self._parse_spice(path)

    def _parse_spice(self, path: Path) -> SpiceParseResult:
        content = path.read_text(encoding="utf-8", errors="ignore")
        result = SpiceParseResult(file_path=path)
        result.raw_header = "\n".join(content.splitlines()[:20])

        subckt = re.search(r"\.subckt\s+(\S+)\s+(.*)", content, re.I)
        if subckt:
            result.model_type = "subckt"
            result.subcircuit_name = subckt.group(1)
            result.pins = subckt.group(2).split()

        model = re.search(r"\.model\s+(\S+)\s+(\S+)", content, re.I)
        if model and not result.subcircuit_name:
            result.model_type = "model"
            result.subcircuit_name = model.group(1)

        for match in re.finditer(r"\.param\s+(\S+)\s*=\s*(\S+)", content, re.I):
            result.parameters[match.group(1)] = match.group(2)

        result.metadata["line_count"] = len(content.splitlines())
        return result

    def _parse_ibis(self, path: Path) -> SpiceParseResult:
        content = path.read_text(encoding="utf-8", errors="ignore")
        result = SpiceParseResult(file_path=path, model_type="ibis")
        mfr = re.search(r"\[Manufacturer\]\s*(.+)", content)
        model = re.search(r"\[Model\]\s+(\S+)", content)
        if mfr:
            result.metadata["manufacturer"] = mfr.group(1).strip()
        if model:
            result.subcircuit_name = model.group(1).strip()
        result.raw_header = "\n".join(content.splitlines()[:30])
        return result
