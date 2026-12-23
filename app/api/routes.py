from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from sqlalchemy.orm import Session

from app.api.schemas import (
    AwardListEntry,
    AwardOut,
    ItemOut,
    Page,
    ProcurementDetail,
    ProcurementOut,
    RunOut,
)
from app.repository import queries

router = APIRouter()


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session


@dataclass(frozen=True)
class Pagination:
    page: int
    size: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.size


def pagination(
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Pagination:
    return Pagination(page, size)


SessionDep = Annotated[Session, Depends(get_session)]
PaginationDep = Annotated[Pagination, Depends(pagination)]
# The upper limit leaves room to compute the day after the end date.
Day = Annotated[date | None, Query(le=date(9998, 12, 31))]


@router.get("/procurements")
def list_procurements(
    session: SessionDep,
    paging: PaginationDep,
    uf: Annotated[str | None, Query(pattern="^[A-Za-z]{2}$")] = None,
    q: Annotated[str | None, Query(min_length=1, max_length=200, pattern=r"^[^\x00]*$")] = None,
    start: Annotated[Day, Query(alias="from")] = None,
    end: Annotated[Day, Query(alias="to")] = None,
) -> Page[ProcurementOut]:
    if start is not None and end is not None and start > end:
        raise HTTPException(422, "`from` não pode ser posterior a `to`.")
    filters = queries.ProcurementFilters(uf.upper() if uf else None, q, start, end)
    rows, total = queries.list_procurements(session, filters, paging.offset, paging.size)
    return Page(
        items=[ProcurementOut.model_validate(row) for row in rows],
        page=paging.page,
        size=paging.size,
        total=total,
    )


@router.get("/procurements/{procurement_id}")
def get_procurement(
    session: SessionDep,
    procurement_id: Annotated[int, Path(ge=1, le=2_147_483_647)],
) -> ProcurementDetail:
    procurement = queries.get_procurement(session, procurement_id)
    if procurement is None:
        raise HTTPException(404, "Contratação não encontrada.")
    awards: dict[int, list[AwardOut]] = {}
    for award in queries.procurement_awards(session, procurement_id):
        awards.setdefault(award.item_id, []).append(AwardOut.model_validate(award))
    items = [
        ItemOut(number=item.number, description=item.description, awards=awards.get(item.id, []))
        for item in queries.procurement_items(session, procurement_id)
    ]
    summary = ProcurementOut.model_validate(procurement)
    return ProcurementDetail(**summary.model_dump(), items=items)


@router.get("/awards")
def list_awards(session: SessionDep, paging: PaginationDep) -> Page[AwardListEntry]:
    rows, total = queries.list_awards(session, paging.offset, paging.size)
    items = [
        AwardListEntry(
            **AwardOut.model_validate(award).model_dump(),
            procurement_id=procurement_id,
            item_number=item_number,
        )
        for award, procurement_id, item_number in rows
    ]
    return Page(items=items, page=paging.page, size=paging.size, total=total)


@router.get("/runs")
def list_runs(session: SessionDep, paging: PaginationDep) -> Page[RunOut]:
    rows, total = queries.list_runs(session, paging.offset, paging.size)
    return Page(
        items=[RunOut.model_validate(row) for row in rows],
        page=paging.page,
        size=paging.size,
        total=total,
    )
