"""PostgreSQL storage adapter with in-memory fallback."""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any
from uuid import UUID

from project.config import AppConfig
from project.models.product import Product, ProductCreate

logger = logging.getLogger(__name__)


class ProductStore(ABC):
    """Abstract product storage interface."""

    @abstractmethod
    async def connect(self) -> None: ...

    @abstractmethod
    async def close(self) -> None: ...

    @abstractmethod
    async def upsert_product(self, product: Product) -> Product: ...

    @abstractmethod
    async def get_product(self, product_id: UUID) -> Product | None: ...

    @abstractmethod
    async def find_by_part_number(
        self, manufacturer: str, part_number: str
    ) -> Product | None: ...

    @abstractmethod
    async def list_products(self, limit: int = 100, offset: int = 0) -> list[Product]: ...

    @abstractmethod
    async def export_json(self, path: str) -> int: ...


class InMemoryProductStore(ProductStore):
    """In-memory store for offline/demo usage."""

    def __init__(self) -> None:
        self._products: dict[UUID, Product] = {}
        self._index: dict[tuple[str, str], UUID] = {}

    async def connect(self) -> None:
        logger.info("Using in-memory product store")

    async def close(self) -> None:
        self._products.clear()
        self._index.clear()

    async def upsert_product(self, product: Product) -> Product:
        product.updated_at = datetime.utcnow()
        self._products[product.product_id] = product
        self._index[(product.manufacturer.lower(), product.part_number.upper())] = (
            product.product_id
        )
        return product

    async def get_product(self, product_id: UUID) -> Product | None:
        return self._products.get(product_id)

    async def find_by_part_number(
        self, manufacturer: str, part_number: str
    ) -> Product | None:
        pid = self._index.get((manufacturer.lower(), part_number.upper()))
        return self._products.get(pid) if pid else None

    async def list_products(self, limit: int = 100, offset: int = 0) -> list[Product]:
        items = list(self._products.values())
        return items[offset : offset + limit]

    async def export_json(self, path: str) -> int:
        data = [p.to_export_dict() for p in self._products.values()]
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, default=str)
        return len(data)


class PostgresStore(ProductStore):
    """Async PostgreSQL storage using SQLAlchemy."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._engine = None
        self._session_factory = None
        self._fallback = InMemoryProductStore()
        self._using_fallback = False

    async def connect(self) -> None:
        if not self.config.storage.enable_postgres:
            logger.info("PostgreSQL disabled; using in-memory fallback")
            self._using_fallback = True
            await self._fallback.connect()
            return

        try:
            from sqlalchemy import JSON, Column, DateTime, String, Text, select
            from sqlalchemy.dialects.postgresql import UUID as PGUUID
            from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
            from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

            class Base(DeclarativeBase):
                pass

            class ProductRow(Base):
                __tablename__ = "products"

                product_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
                manufacturer: Mapped[str] = mapped_column(String(128), index=True)
                part_number: Mapped[str] = mapped_column(String(128), index=True)
                payload: Mapped[dict] = mapped_column(JSON)
                content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
                created_at: Mapped[datetime] = mapped_column(DateTime)
                updated_at: Mapped[datetime] = mapped_column(DateTime)
                search_text: Mapped[str | None] = mapped_column(Text, nullable=True)

            self._ProductRow = ProductRow
            self._select = select
            self._AsyncSession = AsyncSession

            self._engine = create_async_engine(
                self.config.storage.postgres_url,
                echo=False,
            )
            self._session_factory = async_sessionmaker(self._engine, expire_on_commit=False)

            async with self._engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

            logger.info("Connected to PostgreSQL")
        except Exception as exc:
            logger.warning("PostgreSQL unavailable (%s); using in-memory fallback", exc)
            self._using_fallback = True
            await self._fallback.connect()

    async def close(self) -> None:
        if self._using_fallback:
            await self._fallback.close()
        elif self._engine:
            await self._engine.dispose()

    async def upsert_product(self, product: Product) -> Product:
        if self._using_fallback:
            return await self._fallback.upsert_product(product)

        product.updated_at = datetime.utcnow()
        row = self._ProductRow(
            product_id=product.product_id,
            manufacturer=product.manufacturer,
            part_number=product.part_number,
            payload=product.model_dump(mode="json"),
            content_hash=product.content_hash,
            created_at=product.created_at,
            updated_at=product.updated_at,
            search_text=self._build_search_text(product),
        )
        async with self._session_factory() as session:
            await session.merge(row)
            await session.commit()
        return product

    async def get_product(self, product_id: UUID) -> Product | None:
        if self._using_fallback:
            return await self._fallback.get_product(product_id)

        async with self._session_factory() as session:
            result = await session.get(self._ProductRow, product_id)
            return Product.model_validate(result.payload) if result else None

    async def find_by_part_number(
        self, manufacturer: str, part_number: str
    ) -> Product | None:
        if self._using_fallback:
            return await self._fallback.find_by_part_number(manufacturer, part_number)

        stmt = self._select(self._ProductRow).where(
            self._ProductRow.manufacturer == manufacturer,
            self._ProductRow.part_number == part_number.upper(),
        )
        async with self._session_factory() as session:
            result = await session.execute(stmt)
            row = result.scalar_one_or_none()
            return Product.model_validate(row.payload) if row else None

    async def list_products(self, limit: int = 100, offset: int = 0) -> list[Product]:
        if self._using_fallback:
            return await self._fallback.list_products(limit, offset)

        stmt = self._select(self._ProductRow).offset(offset).limit(limit)
        async with self._session_factory() as session:
            result = await session.execute(stmt)
            rows = result.scalars().all()
            return [Product.model_validate(r.payload) for r in rows]

    async def export_json(self, path: str) -> int:
        products = await self.list_products(limit=100_000)
        data = [p.to_export_dict() for p in products]
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, default=str)
        return len(data)

    @staticmethod
    def _build_search_text(product: Product) -> str:
        parts = [
            product.manufacturer,
            product.part_number,
            product.description or "",
            product.category.value,
            product.application or "",
        ]
        return " ".join(p for p in parts if p)


def create_product_from_payload(payload: ProductCreate) -> Product:
    """Convert ProductCreate to full Product record."""
    return Product.model_validate(payload.model_dump())
