from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, PlainSerializer

UtcDatetime = Annotated[datetime, AfterValidator(lambda value: value.astimezone(UTC))]
# Plain decimal text: no float rounding and no exponent notation.
Money = Annotated[Decimal, PlainSerializer(lambda value: format(value, "f"), return_type=str)]


class Model(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Health(Model):
    status: str


class ProcurementOut(Model):
    id: int
    control_number: str
    agency_cnpj: str
    agency_name: str | None
    uf: str | None
    object: str
    modality: str | None
    published_at: UtcDatetime
    estimated_value: Money | None


class AwardOut(Model):
    id: int
    sequence: int
    supplier_cnpj: str
    supplier_name: str | None
    value: Money
    result_date: date | None
    kind: str


class AwardListEntry(AwardOut):
    procurement_id: int
    item_number: int


class ItemOut(Model):
    number: int
    description: str
    awards: list[AwardOut]


class ProcurementDetail(ProcurementOut):
    items: list[ItemOut]


class RunOut(Model):
    id: int
    started_at: UtcDatetime
    finished_at: UtcDatetime | None
    window_start: date
    window_end: date
    status: str
    fetched: int
    inserted: int
    updated: int
    error: str | None


class Page[T](BaseModel):
    items: list[T]
    page: int
    size: int
    total: int
