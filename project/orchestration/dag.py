"""DAG runner — local orchestration, no Cursor credits."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from project.agents.graph_builder import GraphBuilderAgent
from project.config import AppConfig
from project.orchestration.context import DAGContext
from project.orchestration.nodes import (
    DAGNode,
    ClassifyUnknownNode,
    CollectImagesNode,
    ExportNode,
    ExportTrainingNode,
    ExtractNode,
    OrganizeResearchNode,
    ScrapeNode,
    SearchNode,
    StoreNode,
    VisionScanNode,
)
from project.orchestration.providers.llm import FallbackLLMChain
from project.orchestration.providers.registry import FallbackSearchChain

logger = logging.getLogger(__name__)


@dataclass
class DAGSpec:
    name: str
    nodes: list[str] = field(
        default_factory=lambda: [
            "search",
            "scrape",
            "collect_images",
            "vision_scan",
            "classify_unknown",
            "organize_research",
            "extract",
            "store",
            "export_training",
            "export",
        ]
    )
    on_failure: str = "continue"  # continue | abort


def load_dag_spec(path: Path | str | None = None) -> DAGSpec:
    default_path = Path("project/orchestration/dag.yaml")
    spec_path = Path(path) if path else default_path
    if not spec_path.exists():
        return DAGSpec(name="default")
    data = yaml.safe_load(spec_path.read_text(encoding="utf-8")) or {}
    pipeline = data.get("pipeline", data)
    return DAGSpec(
        name=pipeline.get("name", "default"),
        nodes=pipeline.get("nodes", ["search", "scrape", "extract", "store", "export"]),
        on_failure=pipeline.get("on_failure", "continue"),
    )


class DAGRunner:
    """
    Execute a linear DAG pipeline with provider fallback chains.

    Fully local Python — no Cursor SDK, no cloud orchestration credits.
    """

    def __init__(
        self,
        config: AppConfig,
        spec: DAGSpec | None = None,
        builder: GraphBuilderAgent | None = None,
    ) -> None:
        self.config = config
        self.spec = spec or load_dag_spec()
        self.search_chain = FallbackSearchChain(config)
        self.llm_chain = FallbackLLMChain(config)
        self.builder = builder or GraphBuilderAgent(config)
        self._kg_path: Path | None = None
        self._owns_builder = builder is None

    def set_kg_export_path(self, path: Path) -> None:
        self._kg_path = path

    def _record_node_progress(
        self,
        node_name: str,
        query: str,
        *,
        success: bool,
        error: str | None = None,
    ) -> None:
        manifest_path = self.config.export_dir / "daemon_manifest.json"
        manifest: dict[str, Any] = {}
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                manifest = {}
        nodes = manifest.setdefault("dag_nodes", {})
        entry = nodes.setdefault(node_name, {"count": 0, "progress": 0.0})
        entry["count"] = int(entry.get("count", 0)) + 1
        entry["last_run"] = datetime.now(timezone.utc).isoformat()
        entry["last_query"] = query
        entry["progress"] = 1.0 if success else 0.25
        if error:
            entry["last_error"] = error[:200]
        manifest["running"] = True
        manifest["current_node"] = node_name
        manifest["updated_at"] = datetime.now(timezone.utc).isoformat()
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    async def connect(self) -> None:
        if self._owns_builder:
            await self.builder.connect()

    async def close(self) -> None:
        await self.search_chain.close()
        if self._owns_builder:
            await self.builder.close()

    def _build_nodes(self) -> list[DAGNode]:
        nodes: list[DAGNode] = []
        for name in self.spec.nodes:
            if name == "search":
                nodes.append(SearchNode())
            elif name == "scrape":
                nodes.append(ScrapeNode())
            elif name == "collect_images":
                nodes.append(CollectImagesNode())
            elif name == "vision_scan":
                nodes.append(VisionScanNode())
            elif name == "classify_unknown":
                nodes.append(ClassifyUnknownNode())
            elif name == "organize_research":
                nodes.append(OrganizeResearchNode())
            elif name == "extract":
                nodes.append(ExtractNode())
            elif name == "store":
                nodes.append(StoreNode(self.builder))
            elif name == "export_training":
                nodes.append(ExportTrainingNode())
            elif name == "export":
                nodes.append(ExportNode(self.builder, self._kg_path))
        return nodes

    async def run_task(
        self,
        query: str,
        *,
        manufacturer: str | None = None,
        limit: int = 10,
    ) -> DAGContext:
        ctx = DAGContext(
            config=self.config,
            query=query,
            manufacturer=manufacturer,
            limit=limit,
            search_chain=self.search_chain,
            llm_chain=self.llm_chain,
        )

        for node in self._build_nodes():
            logger.info("DAG [%s] node: %s for %r", self.spec.name, node.name, query)
            try:
                ctx = await node.run(ctx)
                self._record_node_progress(node.name, query, success=True)
            except Exception as exc:
                msg = f"node {node.name} failed: {exc}"
                logger.exception(msg)
                ctx.errors.append(msg)
                self._record_node_progress(node.name, query, success=False, error=str(exc))
                if self.spec.on_failure == "abort":
                    break

        trace_path = self.config.export_dir / "dag_traces" / f"{query.replace(' ', '_')}.json"
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        trace_path.write_text(json.dumps(ctx.log_provider_trace(), indent=2), encoding="utf-8")
        return ctx
