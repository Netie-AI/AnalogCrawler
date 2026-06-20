#!/usr/bin/env python3
"""Incremental update of the Analog Circuit Intelligence Database."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from project.agents.crawler import CrawlerAgent, SCRAPER_REGISTRY
from project.agents.deduplicator import DeduplicatorAgent
from project.agents.graph_builder import GraphBuilderAgent
from project.composer.pipeline import run_ingest_batch
from project.config import configure_data_root, ensure_directories, load_config
from project.models.product import Product
from project.orchestration.dag import DAGRunner, load_dag_spec


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


class IncrementalUpdater:
    """Update only changed or new products since last run."""

    def __init__(self, state_file: Path) -> None:
        self.state_file = state_file
        self.state: dict[str, str] = {}
        if state_file.exists():
            self.state = json.loads(state_file.read_text(encoding="utf-8"))

    def has_changed(self, product: Product) -> bool:
        key = f"{product.manufacturer}:{product.part_number}".lower()
        h = product.content_hash or DeduplicatorAgent().content_hash(product)
        previous = self.state.get(key)
        return previous != h

    def mark_updated(self, product: Product) -> None:
        key = f"{product.manufacturer}:{product.part_number}".lower()
        h = product.content_hash or DeduplicatorAgent().content_hash(product)
        self.state[key] = h

    def save(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(self.state, indent=2), encoding="utf-8")


async def run_incremental(
    queries: list[str],
    manufacturers: list[str],
    limit: int,
    state_file: Path,
    force: bool,
    *,
    data_root: Path | None = None,
) -> int:
    config = load_config()
    if data_root:
        config = configure_data_root(config, data_root)
    ensure_directories(config)
    setup_logging(config.log_level)

    crawler = CrawlerAgent(config)
    builder = GraphBuilderAgent(config)
    updater = IncrementalUpdater(state_file)
    dag_runner: DAGRunner | None = None

    if config.orchestration.use_dag:
        kg_path = config.export_dir / "kg_training.jsonl"
        dag_runner = DAGRunner(config, load_dag_spec(config.orchestration.dag_spec_path), builder=builder)
        dag_runner.set_kg_export_path(kg_path)

    await builder.connect()
    updated_count = 0
    scrape_errors_total = 0

    try:
        for manufacturer in manufacturers:
            for query in queries:
                batch = await run_ingest_batch(
                    config, query, manufacturer, limit,
                    dag_runner=dag_runner, crawler=crawler,
                )
                scrape_errors_total += len(batch.scrape_errors)
                to_ingest = batch.products if force else [
                    p for p in batch.products if updater.has_changed(p)
                ]
                if not to_ingest:
                    logging.info("No changes for %s/%s", manufacturer, query)
                    continue

                if dag_runner:
                    stored = to_ingest
                else:
                    stored = await builder.ingest_products(to_ingest)

                for product in stored:
                    updater.mark_updated(product)
                updated_count += len(stored)

        if not dag_runner:
            crawler.save_manifest()

        updater.save()
        manifest = {
            "updated_at": datetime.now(UTC).isoformat(),
            "updated_count": updated_count,
            "scrape_errors": scrape_errors_total,
            "dag_mode": config.orchestration.use_dag,
            "state_file": str(state_file),
            "scrape_manifest": crawler.manifest.stats,
        }
        manifest_path = config.export_dir / "incremental_manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        logging.info("Incremental update complete: %d products", updated_count)
        return updated_count
    finally:
        if dag_runner:
            await dag_runner.close()
        await builder.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Incremental database update.")
    parser.add_argument("-q", "--query", action="append", default=["LM358"])
    parser.add_argument(
        "-m", "--manufacturer", action="append", choices=list(SCRAPER_REGISTRY.keys()),
    )
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument(
        "--state-file", type=Path, default=Path("data/cache/incremental_state.json"),
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Re-ingest all products regardless of content hash",
    )
    parser.add_argument(
        "--data-root", type=Path, default=None,
        help="Root storage path (overrides ACID_DATA_DIR)",
    )
    args = parser.parse_args()
    manufacturers = args.manufacturer or list(SCRAPER_REGISTRY.keys())
    count = asyncio.run(
        run_incremental(
            args.query, manufacturers, args.limit, args.state_file, args.force,
            data_root=args.data_root,
        )
    )
    print(f"Incremental update: {count} product(s) updated.")
    sys.exit(0)


if __name__ == "__main__":
    main()
