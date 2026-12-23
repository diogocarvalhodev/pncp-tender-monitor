from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Numeric, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Procurement(Base):
    __tablename__ = "procurement"
    __table_args__ = (
        Index("ix_procurement_uf", "uf"),
        Index("ix_procurement_published_at", "published_at"),
        Index(
            "ix_procurement_object",
            "object",
            postgresql_using="gin",
            postgresql_ops={"object": "gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    control_number: Mapped[str] = mapped_column(Text, unique=True)
    agency_cnpj: Mapped[str] = mapped_column(Text)
    agency_name: Mapped[str | None] = mapped_column(Text)
    uf: Mapped[str | None] = mapped_column(Text)
    object: Mapped[str] = mapped_column(Text)
    modality: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    estimated_value: Mapped[Decimal | None] = mapped_column(Numeric)


class Item(Base):
    __tablename__ = "item"
    __table_args__ = (UniqueConstraint("procurement_id", "number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    procurement_id: Mapped[int] = mapped_column(ForeignKey("procurement.id"))
    number: Mapped[int]
    description: Mapped[str] = mapped_column(Text)


class Award(Base):
    __tablename__ = "award"
    __table_args__ = (
        UniqueConstraint("item_id", "sequence"),
        CheckConstraint("kind IN ('homologado', 'contratado')", name="ck_award_kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("item.id"))
    sequence: Mapped[int]
    supplier_cnpj: Mapped[str] = mapped_column(Text)
    supplier_name: Mapped[str | None] = mapped_column(Text)
    value: Mapped[Decimal] = mapped_column(Numeric)
    result_date: Mapped[date | None]
    kind: Mapped[str] = mapped_column(Text)


class CollectionRun(Base):
    __tablename__ = "collection_run"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')",
            name="ck_collection_run_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    window_start: Mapped[date]
    window_end: Mapped[date]
    status: Mapped[str] = mapped_column(Text)
    fetched: Mapped[int] = mapped_column(default=0)
    inserted: Mapped[int] = mapped_column(default=0)
    updated: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None] = mapped_column(Text)
