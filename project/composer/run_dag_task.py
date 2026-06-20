#!/usr/bin/env python3
"""Run a single DAG pipeline task (for testing / manual triggers)."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from project.config import ensure_directories, load_config
from project.orchestration.dag import DAGRunner, load_dag_spec

DEFAULT_DATA_ROOT = Path(r"E:\Analog KG")


def configure_data_root(config, data_root: Path):
    config.data_dir = data_root
    config.export_dir = data_root / "exports"
    config.scraper.download_dir = data_root / "downloads"
    config.scraper.cache_dir = data_root / "cache"
    config.orchestration.images_dir = data_root / "images"
    config.orchestration.training_dir = data_root / "training"
    return config


async def main_async(args: argparse.Namespace) -> None:
    config = load_config(args.config)
    config = configure_data_root(config, args.data_root.resolve())
    ensure_directories(config)
    logging.basicConfig(level=getattr(logging, config.log_level.upper(), logging.INFO))

    runner = DAGRunner(config, load_dag_spec(config.orchestration.dag_spec_path))
    runner.set_kg_export_path(config.export_dir / "kg_training.jsonl")
    await runner.connect()
    try:
        ctx = await runner.run_task(args.query, manufacturer=args.manufacturer, limit=args.limit)
        print(json.dumps(ctx.log_provider_trace(), indent=2))
        print(f"Products: {len(ctx.products)} | Errors: {len(ctx.errors)}")
    finally:
        await runner.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one DAG ingest task with API fallback.")
    parser.add_argument("-q", "--query", required=True)
    parser.add_argument("-m", "--manufacturer", choices=["ti", "adi", "st", "nxp", "run-ic"])
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--data-root", type=Path, default=DEFAULT_DATA_ROOT)
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    args = parser.parse_args()
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
