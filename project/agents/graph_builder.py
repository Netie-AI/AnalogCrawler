"""Knowledge graph builder agent."""



from __future__ import annotations



import json

import logging

from pathlib import Path

from typing import Any

from urllib.parse import quote



from project.agents.deduplicator import DeduplicatorAgent

from project.config import AppConfig

from project.models.kg_export import (

    GraphEdgeType,

    KGEdgeRecord,

    KGNodeRecord,

    MethodologyTag,

    kg_record_to_dict,

)

from project.models.product import Product

from project.storage.neo4j import Neo4jStore

from project.storage.postgres import PostgresStore

from project.storage.qdrant import QdrantStore



logger = logging.getLogger(__name__)





class GraphBuilderAgent:

    """

    Build knowledge graph and vector index from validated products.



    Pipeline terminal stage: Extract -> Vector DB + Neo4j Graph -> RAG-ready store

    """



    def __init__(self, config: AppConfig) -> None:

        self.config = config

        self.postgres = PostgresStore(config)

        self.neo4j = Neo4jStore(config)

        self.qdrant = QdrantStore(config)

        self.deduplicator = DeduplicatorAgent()



    async def connect(self) -> None:

        await self.postgres.connect()

        await self.neo4j.connect()

        await self.qdrant.connect()



    async def close(self) -> None:

        await self.postgres.close()

        await self.neo4j.close()

        await self.qdrant.close()



    async def ingest_products(self, products: list[Product]) -> list[Product]:

        """Persist products to all storage backends."""

        deduped = self.deduplicator.deduplicate(products)

        stored: list[Product] = []



        for product in deduped:

            existing = await self.postgres.find_by_part_number(

                product.manufacturer, product.part_number

            )

            if existing:

                product = self.deduplicator.merge(existing, product)



            saved = await self.postgres.upsert_product(product)

            await self.neo4j.upsert_product_node(saved)



            if saved.related_products:

                await self.neo4j.link_related_products(saved, saved.related_products)



            for patent in saved.patents:

                await self.neo4j.link_external_resource(

                    saved, "Patent", str(patent.url), patent.title

                )

            for repo in saved.github_repos:

                await self.neo4j.link_external_resource(

                    saved, "GitHub", str(repo.url), repo.title

                )

            for forum in saved.forum_discussions:

                await self.neo4j.link_external_resource(

                    saved, "Forum", str(forum.url), forum.title

                )



            embedding_id = await self.qdrant.upsert_product_vector(saved)

            saved.embedding_id = embedding_id

            saved = await self.postgres.upsert_product(saved)

            stored.append(saved)

            logger.info("Ingested %s", saved.display_name)



        return stored



    async def semantic_search(self, query: str, limit: int = 10) -> list[dict]:

        """RAG-ready semantic search over vector store."""

        return await self.qdrant.search(query, limit=limit)



    def build_kg_training_records(self, products: list[Product]) -> list[dict[str, Any]]:

        """Emit labeled node/edge records optimized for Neo4j import and ML training."""

        records: list[dict[str, Any]] = []

        seen_nodes: set[str] = set()



        for product in products:

            records.extend(

                self._product_graph_records(product, seen_nodes=seen_nodes)

            )



        return records



    async def export_kg_training_jsonl(

        self,

        products: list[Product] | None = None,

        path: Path | str | None = None,

    ) -> int:

        """Write graph-ready JSONL export for knowledge-graph training."""

        if products is None:

            products = await self.postgres.list_products(limit=10_000)



        export_path = Path(path) if path else self.config.export_dir / "kg_training.jsonl"

        export_path.parent.mkdir(parents=True, exist_ok=True)



        records = self.build_kg_training_records(products)

        with export_path.open("w", encoding="utf-8") as fh:

            for record in records:

                fh.write(json.dumps(record, default=str, ensure_ascii=False) + "\n")



        logger.info("Exported %d KG training records to %s", len(records), export_path)

        return len(records)



    def _product_graph_records(

        self,

        product: Product,

        *,

        seen_nodes: set[str],

    ) -> list[dict[str, Any]]:

        records: list[dict[str, Any]] = []

        product_id = self._node_id("Product", product.manufacturer, product.part_number)



        product_node = KGNodeRecord(

            label="Product",

            id=product_id,

            properties={

                "manufacturer": product.manufacturer,

                "part_number": product.part_number,

                "category": product.category.value,

                "subcategory": product.subcategory,

                "family": product.family,

                "description": product.description,

                "package": product.package,

                "pins": product.pins,

                "voltage_min": product.voltage_min,

                "voltage_max": product.voltage_max,

                "current_max": product.current_max,

                "frequency_max": product.frequency_max,

                "electrical_params": product.electrical_params,

                "product_uuid": str(product.product_id),

            },

        )

        records.append(kg_record_to_dict(product_node))

        seen_nodes.add(product_id)



        if product.datasheet_url:

            doc_id = self._asset_node_id("Datasheet", str(product.datasheet_url))

            records.extend(

                self._asset_edge_bundle(

                    product_id,

                    doc_id,

                    "Datasheet",

                    str(product.datasheet_url),

                    GraphEdgeType.HAS_DATASHEET,

                    {"title": f"{product.part_number} datasheet"},

                    seen_nodes,

                )

            )



        for idx, url in enumerate(product.reference_design_urls):

            rd_id = self._asset_node_id("ReferenceDesign", str(url))

            records.extend(

                self._asset_edge_bundle(

                    product_id,

                    rd_id,

                    "ReferenceDesign",

                    str(url),

                    GraphEdgeType.HAS_REFERENCE_DESIGN,

                    {"title": f"{product.part_number} reference design {idx + 1}"},

                    seen_nodes,

                )

            )



        for url in product.eval_board_urls:

            evm_id = self._asset_node_id("EvalBoard", str(url))

            records.extend(

                self._asset_edge_bundle(

                    product_id,

                    evm_id,

                    "EvalBoard",

                    str(url),

                    GraphEdgeType.HAS_EVAL_BOARD,

                    {"title": f"{product.part_number} evaluation module"},

                    seen_nodes,

                    methodology_tags=[MethodologyTag.EVAL_BOARD_DOCUMENTATION.value],

                )

            )



        for url in product.application_note_urls:

            note_id = self._asset_node_id("ApplicationNote", str(url))

            records.extend(

                self._asset_edge_bundle(

                    product_id,

                    note_id,

                    "ApplicationNote",

                    str(url),

                    GraphEdgeType.HAS_APPLICATION_NOTE,

                    {"title": f"{product.part_number} application note"},

                    seen_nodes,

                    methodology_tags=[MethodologyTag.APPLICATION_NOTE.value],

                )

            )



        for url in product.schematic_urls + product.typical_circuit_urls:

            sch_id = self._asset_node_id("Schematic", str(url))

            records.extend(

                self._asset_edge_bundle(

                    product_id,

                    sch_id,

                    "Schematic",

                    str(url),

                    GraphEdgeType.HAS_SCHEMATIC,

                    {"title": f"{product.part_number} schematic"},

                    seen_nodes,

                )

            )



        for url in product.bom_urls:

            bom_id = self._asset_node_id("BOM", str(url))

            records.extend(

                self._asset_edge_bundle(

                    product_id,

                    bom_id,

                    "BOM",

                    str(url),

                    GraphEdgeType.HAS_BOM,

                    {"title": f"{product.part_number} bill of materials"},

                    seen_nodes,

                )

            )



        for url in product.pcb_urls:

            pcb_id = self._asset_node_id("PCB", str(url))

            records.extend(

                self._asset_edge_bundle(

                    product_id,

                    pcb_id,

                    "PCB",

                    str(url),

                    GraphEdgeType.HAS_PCB,

                    {"title": f"{product.part_number} PCB layout"},

                    seen_nodes,

                )

            )



        for use_case in product.application_use_cases:

            app_id = self._node_id("Application", use_case.name)

            if app_id not in seen_nodes:

                records.append(

                    kg_record_to_dict(

                        KGNodeRecord(

                            label="Application",

                            id=app_id,

                            properties={

                                "name": use_case.name,

                                "description": use_case.description,

                                "methodology_tags": use_case.methodology_tags,

                                "source": use_case.source,

                            },

                        )

                    )

                )

                seen_nodes.add(app_id)



            records.append(

                kg_record_to_dict(

                    KGEdgeRecord(

                        type=GraphEdgeType.TYPICAL_FOR,

                        source=product_id,

                        target=app_id,

                        properties={

                            "methodology_tags": use_case.methodology_tags

                            or [MethodologyTag.INDUSTRY_STANDARD.value],

                        },

                    )

                )

            )

            records.append(

                kg_record_to_dict(

                    KGEdgeRecord(

                        type=GraphEdgeType.IMPLEMENTS_METHOD,

                        source=product_id,

                        target=app_id,

                        properties={

                            "methodology_tags": use_case.methodology_tags,

                            "method_type": "public_documentation",

                        },

                    )

                )

            )



        for related in product.related_products:

            related_id = self._node_id("Product", product.manufacturer, related)

            if related_id not in seen_nodes:

                records.append(

                    kg_record_to_dict(

                        KGNodeRecord(

                            label="Product",

                            id=related_id,

                            properties={

                                "manufacturer": product.manufacturer,

                                "part_number": related,

                                "referenced_only": True,

                            },

                        )

                    )

                )

                seen_nodes.add(related_id)



            records.append(

                kg_record_to_dict(

                    KGEdgeRecord(

                        type=GraphEdgeType.CROSS_REF,

                        source=product_id,

                        target=related_id,

                        properties={"source": "manufacturer_cross_reference"},

                    )

                )

            )

            records.append(

                kg_record_to_dict(

                    KGEdgeRecord(

                        type=GraphEdgeType.USED_WITH,

                        source=product_id,

                        target=related_id,

                        properties={"relationship": "companion_or_similar_part"},

                    )

                )

            )



        return records



    def _asset_edge_bundle(

        self,

        product_id: str,

        asset_id: str,

        label: str,

        url: str,

        edge_type: GraphEdgeType,

        properties: dict[str, Any],

        seen_nodes: set[str],

        *,

        methodology_tags: list[str] | None = None,

    ) -> list[dict[str, Any]]:

        bundle: list[dict[str, Any]] = []

        if asset_id not in seen_nodes:

            bundle.append(

                kg_record_to_dict(

                    KGNodeRecord(

                        label=label,

                        id=asset_id,

                        properties={"url": url, **properties},

                    )

                )

            )

            seen_nodes.add(asset_id)



        edge_props = dict(properties)

        if methodology_tags:

            edge_props["methodology_tags"] = methodology_tags



        bundle.append(

            kg_record_to_dict(

                KGEdgeRecord(

                    type=edge_type,

                    source=product_id,

                    target=asset_id,

                    properties=edge_props,

                )

            )

        )

        return bundle



    @staticmethod

    def _node_id(label: str, *parts: str) -> str:

        slug = ":".join(quote(p.strip().lower().replace(" ", "_"), safe="") for p in parts if p)

        return f"{label.lower()}:{slug}"



    @staticmethod

    def _asset_node_id(label: str, url: str) -> str:

        return f"{label.lower()}:{quote(url, safe='')}"

