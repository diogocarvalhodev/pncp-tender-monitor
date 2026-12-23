from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum


class AwardKind(StrEnum):
    HOMOLOGATED = "homologado"
    CONTRACTED = "contratado"


@dataclass(frozen=True)
class PurchaseRef:
    """Path segments needed to ask for the items of a procurement."""

    cnpj: str
    year: int
    sequence: int


@dataclass(frozen=True)
class Procurement:
    control_number: str
    agency_cnpj: str
    agency_name: str | None
    uf: str | None
    object: str
    modality: str | None
    published_at: datetime
    estimated_value: Decimal | None


@dataclass(frozen=True)
class Item:
    procurement_control_number: str
    number: int
    description: str


@dataclass(frozen=True)
class Award:
    procurement_control_number: str
    item_number: int
    sequence: int
    supplier_cnpj: str
    supplier_name: str | None
    value: Decimal
    result_date: date | None
    kind: AwardKind
