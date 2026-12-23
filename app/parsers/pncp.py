"""Turn PNCP payloads into typed records. Fields not listed here are dropped."""

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from app.parsers.cnpj import normalize_cnpj
from app.parsers.errors import ParseError
from app.parsers.models import Award, AwardKind, Item, Procurement, PurchaseRef
from app.parsers.privacy import contains_cpf, redact_cpf

Payload = Mapping[str, Any]

# PNCP sends local Brasilia time without offset; Brazil has had no DST since 2019.
BRASILIA = timezone(timedelta(hours=-3))
CANCELLED_RESULT = 2
RESULT_KEYS = {"numeroItem", "sequencialResultado", "valorTotalHomologado"}


def parse_purchase_ref(payload: Payload) -> PurchaseRef:
    return PurchaseRef(
        cnpj=_agency_cnpj(payload),
        year=_required_int(payload, "anoCompra"),
        sequence=_required_int(payload, "sequencialCompra"),
    )


def parse_procurement(payload: Payload) -> Procurement:
    agency = _mapping(payload, "orgaoEntidade")
    location = _mapping(payload, "unidadeOrgao")
    return Procurement(
        control_number=_required_text(payload, "numeroControlePNCP"),
        agency_cnpj=_agency_cnpj(payload),
        agency_name=_optional_text(agency, "razaoSocial"),
        uf=_optional_text(location, "ufSigla"),
        object=_required_text(payload, "objetoCompra"),
        modality=_optional_text(payload, "modalidadeNome"),
        published_at=_required_datetime(payload, "dataPublicacaoPncp"),
        estimated_value=_optional_decimal(payload, "valorTotalEstimado"),
    )


def parse_item(payload: Payload, procurement_control_number: str) -> Item:
    return Item(
        procurement_control_number=procurement_control_number,
        number=_required_int(payload, "numeroItem"),
        description=_required_text(payload, "descricao"),
    )


def parse_award(payload: Payload, procurement_control_number: str) -> Award | None:
    """Parse one item result into a homologated award.

    Returns None for what must not be stored: suppliers that are not a company with a
    valid CNPJ, names carrying a CPF, and cancelled results. Contracts are never parsed
    here, because the contracts endpoint does not say which item they refer to.
    """
    if not RESULT_KEYS & payload.keys():
        return None  # not an item result: a contract or a mere participant
    person_type = payload.get("tipoPessoa")
    if person_type not in ("PJ", "PF", "PE"):
        raise ParseError("tipoPessoa")
    if person_type != "PJ":
        return None
    if payload.get("situacaoCompraItemResultadoId") == CANCELLED_RESULT:
        return None
    if payload.get("dataCancelamento"):
        return None
    supplier_cnpj = normalize_cnpj(payload.get("niFornecedor"))
    name = payload.get("nomeRazaoSocialFornecedor")
    if supplier_cnpj is None or (isinstance(name, str) and contains_cpf(name)):
        return None
    value = _optional_decimal(payload, "valorTotalHomologado")
    if value is None:
        raise ParseError("valorTotalHomologado")
    return Award(
        procurement_control_number=procurement_control_number,
        item_number=_required_int(payload, "numeroItem"),
        sequence=_required_int(payload, "sequencialResultado"),
        supplier_cnpj=supplier_cnpj,
        supplier_name=_optional_text(payload, "nomeRazaoSocialFornecedor"),
        value=value,
        result_date=_optional_date(payload, "dataResultado"),
        kind=AwardKind.HOMOLOGATED,
    )


def _agency_cnpj(payload: Payload) -> str:
    cnpj = normalize_cnpj(_mapping(payload, "orgaoEntidade").get("cnpj"))
    if cnpj is None:
        raise ParseError("orgaoEntidade.cnpj")
    return cnpj


def _mapping(payload: Payload, key: str) -> Payload:
    value = payload.get(key)
    return value if isinstance(value, Mapping) else {}


def _optional_text(payload: Payload, key: str) -> str | None:
    """Every free-text field goes through here, so CPF numbers never leave the parser."""
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ParseError(key)
    return redact_cpf(value.strip()) or None


def _required_text(payload: Payload, key: str) -> str:
    value = _optional_text(payload, key)
    if value is None:
        raise ParseError(key)
    return value


def _required_int(payload: Payload, key: str) -> int:
    value = payload.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ParseError(key)
    return value


def _optional_decimal(payload: Payload, key: str) -> Decimal | None:
    value = payload.get(key)
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, int | float | str | Decimal):
        raise ParseError(key)
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise ParseError(key) from None
    if not number.is_finite():
        raise ParseError(key)
    return number


def _required_datetime(payload: Payload, key: str) -> datetime:
    value = payload.get(key)
    if not isinstance(value, str):
        raise ParseError(key)
    try:
        moment = datetime.fromisoformat(value)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=BRASILIA)
        return moment.astimezone(UTC)
    except (ValueError, OverflowError):
        raise ParseError(key) from None


def _optional_date(payload: Payload, key: str) -> date | None:
    """A calendar day, not an instant: converting it to UTC could shift the day."""
    value = payload.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ParseError(key)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ParseError(key) from None
