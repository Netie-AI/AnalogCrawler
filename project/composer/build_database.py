#!/usr/bin/env python3
"""Build the Analog Circuit Intelligence Database from public sources."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from project.agents.crawler import CrawlerAgent, SCRAPER_REGISTRY
from project.agents.graph_builder import GraphBuilderAgent
from project.composer.pipeline import run_ingest_batch
from project.config import configure_data_root, ensure_directories, load_config
from project.orchestration.dag import DAGRunner, load_dag_spec


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


async def build(
    queries: list[str],
    manufacturers: list[str],
    limit: int,
    export_json: Path | None,
    export_kg_training: bool,
    kg_training_path: Path,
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
    dag_runner: DAGRunner | None = None

    if config.orchestration.use_dag:
        dag_runner = DAGRunner(config, load_dag_spec(config.orchestration.dag_spec_path), builder=builder)
        dag_runner.set_kg_export_path(kg_training_path if export_kg_training else None)

    await builder.connect()
    all_products = []

    try:
        for manufacturer in manufacturers:
            for query in queries:
                logging.info(
                    "Crawling %s for %r (DAG=%s)", manufacturer, query, config.orchestration.use_dag
                )
                batch = await run_ingest_batch(
                    config, query, manufacturer, limit,
                    dag_runner=dag_runner, crawler=crawler,
                )
                if batch.scrape_errors:
                    logging.warning("Scrape errors for %s/%r: %d", manufacturer, query, len(batch.scrape_errors))
                all_products.extend(batch.products)

        if not dag_runner:
            crawler.save_manifest()

        stored = await builder.ingest_products(all_products)
        logging.info("Stored %d products", len(stored))

        if export_json:
            export_json.parent.mkdir(parents=True, exist_ok=True)
            count = await builder.postgres.export_json(str(export_json))
            logging.info("Exported %d products to %s", count, export_json)

        if export_kg_training and not dag_runner:
            kg_count = await builder.export_kg_training_jsonl(stored, kg_training_path)
            logging.info("KG training export: %d records -> %s", kg_count, kg_training_path)

        graph = await builder.neo4j.export_graph_json()
        graph_path = config.export_dir / "graph_snapshot.json"
        graph_path.write_text(json.dumps(graph, indent=2, default=str), encoding="utf-8")
        logging.info("Graph snapshot written to %s", graph_path)

        return len(stored)
    finally:
        if dag_runner:
            await dag_runner.close()
        await builder.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build Analog Circuit Intelligence Database from public documentation."
    )
    parser.add_argument(
        "--query", "-q", action="append", default=["LM358", "LDO regulator"],
        help="Search queries / part numbers (repeatable)",
    )
    parser.add_argument(
        "--manufacturer", "-m", action="append", choices=list(SCRAPER_REGISTRY.keys()),
        help="Manufacturer scraper(s) to use (default: all)",
    )
    parser.add_argument("--limit", type=int, default=5, help="Max results per query")
    parser.add_argument(
        "--export-json", type=Path, default=Path("data/exports/products.json"),
        help="Export path for JSON dump",
    )
    parser.add_argument(
        "--export-kg-training", action="store_true",
        help="Export graph-ready JSONL for Neo4j import and ML training",
    )
    parser.add_argument(
        "--kg-training-path", type=Path, default=Path("data/exports/kg_training.jsonl"),
        help="Output path for --export-kg-training",
    )
    parser.add_argument("--part", help="Crawl a specific part number from one manufacturer")
    parser.add_argument("--mfr", choices=list(SCRAPER_REGISTRY.keys()), default="ti")
    parser.add_argument(
        "--data-root", type=Path, default=None,
        help="Root storage path (overrides ACID_DATA_DIR)",
    )
    args = parser.parse_args()
    manufacturers = args.manufacturer or list(SCRAPER_REGISTRY.keys())

    if args.part:
        async def crawl_one() -> int:
            from project.agents.validator import ValidatorAgent

            config = load_config()
            if args.data_root:
                config = configure_data_root(config, args.data_root)
            ensure_directories(config)
            setup_logging(config.log_level)
            crawler = CrawlerAgent(config)
            validator = ValidatorAgent()
            builder = GraphBuilderAgent(config)
            await builder.connect()
            try:
                product = await crawler.crawl_part(args.mfr, args.part)
                valid = validator.filter_valid([product])
                stored = await builder.ingest_products(valid)
                crawler.save_manifest()
                if args.export_json:
                    await builder.postgres.export_json(str(args.export_json))
                if args.export_kg_training:
                    await builder.export_kg_training_jsonl(stored, args.kg_training_path)
                return len(stored)
            finally:
                await builder.close()

        count = asyncio.run(crawl_one())
    else:
        count = asyncio.run(
            build(
                args.query, manufacturers, args.limit,
                args.export_json, args.export_kg_training, args.kg_training_path,
                data_root=args.data_root,
            )
        )

    print(f"Pipeline complete: {count} product(s) ingested.")
    sys.exit(0)


if __name__ == "__main__":
    main()
