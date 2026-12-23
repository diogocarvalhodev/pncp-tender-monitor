from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from app.parsers import (
    AwardKind,
    ParseError,
    PurchaseRef,
    matches_keyword,
    normalize_cnpj,
    parse_award,
    parse_item,
    parse_procurement,
    parse_purchase_ref,
)
from app.parsers.privacy import redact_cpf
from tests.fixtures import payloads

CPF = "111.444.777-35"
BARE_CPF = "11144477735"


def test_procurement_fields() -> None:
    parsed = parse_procurement(payloads.procurement())
    assert parsed.control_number == payloads.CONTROL_NUMBER
    assert parsed.agency_cnpj == payloads.AGENCY_CNPJ
    assert (parsed.agency_name, parsed.uf, parsed.modality) == ("Example Agency", "RJ", "Pregão")
    assert parsed.object == "Licença de software"
    assert parsed.estimated_value == Decimal("1500")
    assert parsed.published_at == datetime(2026, 1, 11, 1, 30, tzinfo=UTC)
    assert parsed.published_at.tzinfo == UTC
    with pytest.raises(FrozenInstanceError):
        parsed.uf = "SP"  # type: ignore[misc]


def test_explicit_offset_is_respected() -> None:
    parsed = parse_procurement(payloads.procurement(dataPublicacaoPncp="2026-01-10T10:00:00Z"))
    assert parsed.published_at == datetime(2026, 1, 10, 10, 0, tzinfo=UTC)


def test_optional_procurement_fields_become_none() -> None:
    parsed = parse_procurement(
        payloads.procurement(
            orgaoEntidade={"cnpj": payloads.AGENCY_CNPJ},
            unidadeOrgao=None,
            modalidadeNome="  ",
            valorTotalEstimado=None,
        )
    )
    assert (parsed.agency_name, parsed.uf, parsed.modality, parsed.estimated_value) == (None,) * 4


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"numeroControlePNCP": None}, "numeroControlePNCP"),
        ({"orgaoEntidade": {}}, "orgaoEntidade.cnpj"),
        ({"objetoCompra": ""}, "objetoCompra"),
        ({"dataPublicacaoPncp": None}, "dataPublicacaoPncp"),
        ({"dataPublicacaoPncp": "yesterday"}, "dataPublicacaoPncp"),
        ({"dataPublicacaoPncp": "9999-12-31T23:00:00"}, "dataPublicacaoPncp"),
        ({"dataPublicacaoPncp": "0001-01-01T00:00:00+03:00"}, "dataPublicacaoPncp"),
        ({"valorTotalEstimado": "NaN"}, "valorTotalEstimado"),
        ({"valorTotalEstimado": "a lot"}, "valorTotalEstimado"),
    ],
)
def test_bad_procurement_names_the_field(changes: dict[str, Any], field: str) -> None:
    with pytest.raises(ParseError) as caught:
        parse_procurement(payloads.procurement(**changes))
    assert caught.value.field == field


def test_purchase_ref() -> None:
    ref = parse_purchase_ref(payloads.procurement())
    assert ref == PurchaseRef(payloads.AGENCY_CNPJ, 2026, 1)


def test_item_fields_and_required_values() -> None:
    parsed = parse_item(payloads.item(), payloads.CONTROL_NUMBER)
    assert (parsed.number, parsed.description) == (1, "Example item")
    for changes in ({"numeroItem": None}, {"descricao": None}):
        with pytest.raises(ParseError):
            parse_item(payloads.item(**changes), payloads.CONTROL_NUMBER)


def test_homologated_award_fields() -> None:
    award = parse_award(payloads.result(), payloads.CONTROL_NUMBER)
    assert award is not None
    assert award.kind is AwardKind.HOMOLOGATED
    assert (award.item_number, award.sequence) == (1, 1)
    assert award.supplier_cnpj == payloads.SUPPLIER_CNPJ
    assert award.supplier_name == "Example Supplier LTDA"
    assert award.value == Decimal("1234.56")
    assert award.result_date == date(2026, 2, 1)


def test_optional_award_fields_become_none() -> None:
    award = parse_award(
        payloads.result(nomeRazaoSocialFornecedor=None, dataResultado=None),
        payloads.CONTROL_NUMBER,
    )
    assert award is not None
    assert (award.supplier_name, award.result_date) == (None, None)


@pytest.mark.parametrize("field", ["sequencialResultado", "numeroItem", "valorTotalHomologado"])
def test_company_award_requires_fields(field: str) -> None:
    with pytest.raises(ParseError):
        parse_award(payloads.result(**{field: None}), payloads.CONTROL_NUMBER)


def test_result_without_person_type_is_an_error() -> None:
    payload = payloads.result()
    del payload["tipoPessoa"]
    with pytest.raises(ParseError) as caught:
        parse_award(payload, payloads.CONTROL_NUMBER)
    assert caught.value.field == "tipoPessoa"


@pytest.mark.parametrize("person_type", [None, "UNKNOWN", 1, [], {}])
def test_result_with_invalid_person_type_is_an_error(person_type: object) -> None:
    with pytest.raises(ParseError) as caught:
        parse_award(payloads.result(tipoPessoa=person_type), payloads.CONTROL_NUMBER)
    assert caught.value.field == "tipoPessoa"


@pytest.mark.parametrize(
    "changes",
    [
        {"tipoPessoa": "PF", "niFornecedor": BARE_CPF},
        {"tipoPessoa": "PF"},
        {"tipoPessoa": "PE"},
        {"niFornecedor": CPF},
        {"niFornecedor": None},
        {"niFornecedor": "11444777000162"},
        {"nomeRazaoSocialFornecedor": f"Example Person {BARE_CPF}"},
        {"nomeRazaoSocialFornecedor": f"Example Person CPF {CPF}"},
        {"situacaoCompraItemResultadoId": 2},
        {"dataCancelamento": "2026-02-02T00:00:00"},
    ],
)
def test_results_that_are_not_a_company_winner_are_discarded(changes: dict[str, Any]) -> None:
    assert parse_award(payloads.result(**changes), payloads.CONTROL_NUMBER) is None


def test_contract_never_becomes_an_award() -> None:
    assert parse_award(payloads.contract(), payloads.CONTROL_NUMBER) is None


def test_cpf_is_removed_from_every_free_text_field() -> None:
    text = f"Service by CPF {CPF} and {BARE_CPF}"
    procurement = parse_procurement(
        payloads.procurement(
            objetoCompra=text,
            modalidadeNome=text,
            orgaoEntidade={"cnpj": payloads.AGENCY_CNPJ, "razaoSocial": text},
        )
    )
    item = parse_item(payloads.item(descricao=text), payloads.CONTROL_NUMBER)
    for value in (procurement.object, procurement.modality, procurement.agency_name):
        assert value == "Service by CPF [removido] and [removido]"
    assert item.description == "Service by CPF [removido] and [removido]"


@pytest.mark.parametrize(
    "text",
    [
        CPF,
        "111.444.777 - 35",
        "111 444 777 35",
        "111444777-35",
        "***.444.777-**",
        "123.456.789-00",
        f"CPF:{BARE_CPF}.",
    ],
)
def test_cpf_shapes_are_redacted(text: str) -> None:
    assert "444" not in redact_cpf(text) and "456" not in redact_cpf(text)


@pytest.mark.parametrize(
    "text",
    ["12345678900", payloads.AGENCY_CNPJ, "11.222.333/0001-81", "process 2026/000123", "R$ 1.500"],
)
def test_other_numbers_are_kept(text: str) -> None:
    assert redact_cpf(text) == text


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("11.222.333/0001-81", "11222333000181"),
        ("12.abc.345/01DE-35", "12ABC34501DE35"),
        ("11222333000182", None),
        ("11111111111111", None),
        ("CNPJ 11222333000181", None),
        ("123", None),
        (11222333000181, None),
        (None, None),
    ],
)
def test_cnpj_validation(value: object, expected: str | None) -> None:
    assert normalize_cnpj(value) == expected


@pytest.mark.parametrize(
    ("text", "keyword", "expected"),
    [
        ("LICENÇA de Software", "licenca", True),
        ("licenca de software", "  SOFTWARE   Licença ", True),
        ("hardware", "software", False),
        ("software", "", False),
        (None, "software", False),
    ],
)
def test_keyword_filter(text: str | None, keyword: str, expected: bool) -> None:
    assert matches_keyword(text, keyword) is expected


@pytest.mark.parametrize(
    "cpf",
    [
        "111.444.777-  35",
        "111 . 444 . 777 - 35",
        "111  444  777  35",
        "111.444.777  -35",
        "123 .  456 . 789  -  00",
        "111.444.777 — 35",
    ],
)
def test_spaced_cpf_is_removed_and_discards_the_award(cpf: str) -> None:
    assert redact_cpf(f"before {cpf} after") == "before [removido] after"
    name = f"Example Person {cpf}"
    result = payloads.result(nomeRazaoSocialFornecedor=name)
    assert parse_award(result, payloads.CONTROL_NUMBER) is None


def test_result_without_both_identifiers_is_an_error() -> None:
    result = payloads.result()
    del result["numeroItem"], result["sequencialResultado"]
    with pytest.raises(ParseError):
        parse_award(result, payloads.CONTROL_NUMBER)


def test_company_participant_without_result_is_not_an_award() -> None:
    participant = {
        "tipoPessoa": "PJ",
        "niFornecedor": payloads.SUPPLIER_CNPJ,
        "nomeRazaoSocialFornecedor": "Example Bidder LTDA",
    }
    assert parse_award(participant, payloads.CONTROL_NUMBER) is None


def test_award_kind_has_both_values() -> None:
    assert {kind.value for kind in AwardKind} == {"homologado", "contratado"}
