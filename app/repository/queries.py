"""Read-only queries used by the API."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Row, Select, func, select
from sqlalchemy.orm import Session

from app.db.models import Award, CollectionRun, Item, Procurement
from app.parsers.pncp import BRASILIA


@dataclass(frozen=True)
class ProcurementFilters:
    uf: str | None = None
    q: str | None = None
    start: date | None = None
    end: date | None = None


def _day_start(day: date) -> datetime:
    return datetime.combine(day, time(), tzinfo=BRASILIA)


def _conditions(filters: ProcurementFilters) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if filters.uf is not None:
        conditions.append(Procurement.uf == filters.uf)
    if filters.q is not None:
        escaped = filters.q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conditions.append(Procurement.object.ilike(f"%{escaped}%", escape="\\"))
    # Bounds are applied to the bare column so its index stays usable.
    if filters.start is not None:
        conditions.append(Procurement.published_at >= _day_start(filters.start))
    if filters.end is not None:
        conditions.append(Procurement.published_at < _day_start(filters.end + timedelta(days=1)))
    return conditions


def _count(session: Session, query: Select[Any]) -> int:
    return session.execute(select(func.count()).select_from(query.subquery())).scalar_one()


def list_procurements(
    session: Session, filters: ProcurementFilters, offset: int, limit: int
) -> tuple[Sequence[Procurement], int]:
    query = select(Procurement).where(*_conditions(filters))
    ordered = query.order_by(Procurement.published_at.desc(), Procurement.id.desc())
    rows = session.scalars(ordered.offset(offset).limit(limit)).all()
    return rows, _count(session, query)


def get_procurement(session: Session, procurement_id: int) -> Procurement | None:
    return session.get(Procurement, procurement_id)


def procurement_items(session: Session, procurement_id: int) -> Sequence[Item]:
    query = select(Item).where(Item.procurement_id == procurement_id).order_by(Item.number)
    return session.scalars(query).all()


def procurement_awards(session: Session, procurement_id: int) -> Sequence[Award]:
    query = (
        select(Award)
        .join(Item, Item.id == Award.item_id)
        .where(Item.procurement_id == procurement_id)
        .order_by(Award.sequence)
    )
    return session.scalars(query).all()


def list_awards(
    session: Session, offset: int, limit: int
) -> tuple[Sequence[Row[tuple[Award, int, int]]], int]:
    query = select(Award, Item.procurement_id, Item.number).join(Item, Item.id == Award.item_id)
    ordered = query.order_by(Award.result_date.desc().nulls_last(), Award.id.desc())
    rows = session.execute(ordered.offset(offset).limit(limit)).all()
    return rows, _count(session, query)


def list_runs(session: Session, offset: int, limit: int) -> tuple[Sequence[CollectionRun], int]:
    query = select(CollectionRun)
    ordered = query.order_by(CollectionRun.started_at.desc(), CollectionRun.id.desc())
    rows = session.scalars(ordered.offset(offset).limit(limit)).all()
    return rows, _count(session, query)
