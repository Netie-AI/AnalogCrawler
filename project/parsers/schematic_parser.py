"""Schematic parser for reference design and evaluation board files."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class SchematicComponent:
    """Component extracted from schematic metadata."""

    reference: str
    value: str | None = None
    part_number: str | None = None
    footprint: str | None = None


@dataclass
class SchematicParseResult:
    """Structured schematic parse output."""

    file_path: Path
    format: str
    components: list[SchematicComponent] = field(default_factory=list)
    nets: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


class SchematicParser:
    """
    Parse schematic files from public reference designs.

    Supports KiCad (.sch legacy), Altium ASCII hints, and netlist-like text.
    """

    def parse(self, file_path: Path | str) -> SchematicParseResult:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Schematic not found: {path}")

        suffix = path.suffix.lower()
        if suffix in (".sch", ".kicad_sch"):
            return self._parse_kicad(path)
        if suffix in (".net", ".txt"):
            return self._parse_netlist(path)
        return SchematicParseResult(
            file_path=path,
            format="unknown",
            metadata={"note": f"Unsupported schematic format: {suffix}"},
        )

    def _parse_kicad(self, path: Path) -> SchematicParseResult:
        content = path.read_text(encoding="utf-8", errors="ignore")
        result = SchematicParseResult(file_path=path, format="kicad")
        for match in re.finditer(
            r'\(property\s+"Reference"\s+"([^"]+)".*?\(property\s+"Value"\s+"([^"]+)"',
            content,
            re.DOTALL,
        ):
            result.components.append(
                SchematicComponent(reference=match.group(1), value=match.group(2))
            )
        result.nets = re.findall(r'\(label\s+"([^"]+)"', content)
        result.metadata["component_count"] = len(result.components)
        return result

    def _parse_netlist(self, path: Path) -> SchematicParseResult:
        content = path.read_text(encoding="utf-8", errors="ignore")
        result = SchematicParseResult(file_path=path, format="netlist")
        for line in content.splitlines():
            if line.startswith("C") or line.startswith("R") or line.startswith("U"):
                parts = line.split()
                if len(parts) >= 3:
                    result.components.append(
                        SchematicComponent(
                            reference=parts[0],
                            value=parts[1] if len(parts) > 1 else None,
                            footprint=parts[2] if len(parts) > 2 else None,
                        )
                    )
        return result
