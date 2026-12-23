"""Synthetic PNCP payloads. Every identifier and name is made up."""

from typing import Any

AGENCY_CNPJ = "11222333000181"
SUPPLIER_CNPJ = "11444777000161"
CONTROL_NUMBER = f"{AGENCY_CNPJ}-1-000001/2026"


def procurement(**changes: Any) -> dict[str, Any]:
    return {
        "numeroControlePNCP": CONTROL_NUMBER,
        "anoCompra": 2026,
        "sequencialCompra": 1,
        "orgaoEntidade": {"cnpj": AGENCY_CNPJ, "razaoSocial": "Example Agency"},
        "unidadeOrgao": {"ufSigla": "RJ"},
        "objetoCompra": "Licença de software",
        "modalidadeNome": "Pregão",
        "dataPublicacaoPncp": "2026-01-10T22:30:00",
        "valorTotalEstimado": 1500,
        **changes,
    }


def item(**changes: Any) -> dict[str, Any]:
    return {"numeroItem": 1, "descricao": "Example item", **changes}


def result(**changes: Any) -> dict[str, Any]:
    return {
        "numeroItem": 1,
        "sequencialResultado": 1,
        "tipoPessoa": "PJ",
        "niFornecedor": SUPPLIER_CNPJ,
        "nomeRazaoSocialFornecedor": "Example Supplier LTDA",
        "valorTotalHomologado": "1234.56",
        "dataResultado": "2026-02-01",
        "situacaoCompraItemResultadoId": 1,
        **changes,
    }


def contract() -> dict[str, Any]:
    return {
        "numeroControlePncpCompra": CONTROL_NUMBER,
        "tipoPessoa": "PJ",
        "niFornecedor": SUPPLIER_CNPJ,
        "nomeRazaoSocialFornecedor": "Example Supplier LTDA",
        "valorGlobal": 999,
        "dataAssinatura": "2026-03-01",
    }
