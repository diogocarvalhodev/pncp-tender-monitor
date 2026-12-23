from datetime import date
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import Engine, inspect, select, text
from sqlalchemy.orm import Session

from alembic import command
from alembic.config import Config
from app.client.pncp import PncpClient
from app.collector.collect import CollectionConfig, collect
from app.db.models import Award, CollectionRun, Item, Procurement
from tests.fixtures.payloads import contract, item, procurement, result

CONFIG = CollectionConfig(date(2026, 1, 1), date(2026, 1, 31), 6, "software")


def client(
    *,
    purchases: list[dict[str, Any]] | None = None,
    items: list[dict[str, Any]] | None = None,
    results: list[dict[str, Any]] | None = None,
    fail: bool = False,
) -> PncpClient:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/publicacao"):
            rows = purchases if purchases is not None else [procurement()]
            return httpx.Response(
                200,
                json={
                    "data": rows,
                    "totalPaginas": 1,
                    "totalRegistros": len(rows),
                    "numeroPagina": 1,
                },
            )
        if request.url.path.endswith("/itens"):
            rows = items if items is not None else [item()]
            return httpx.Response(200, json=rows if request.url.params["pagina"] == "1" else [])
        assert request.url.path.endswith("/resultados")
        if fail:
            return httpx.Response(500, text="sensitive payload")
        return httpx.Response(200, json=results if results is not None else [result()])

    return PncpClient(transport=httpx.MockTransport(respond), sleep=lambda _: None)


def run(database: Engine, **options: Any) -> CollectionRun:
    with client(**options) as api:
        return collect(database, api, CONFIG)


def test_migrations(database: Engine) -> None:
    config = Config("alembic.ini")
    command.check(config)
    command.downgrade(config, "base")
    assert set(inspect(database).get_table_names()) == {"alembic_version"}
    command.upgrade(config, "head")
    command.check(config)


def test_recollection(database: Engine) -> None:
    first = run(database)
    same = run(database)
    modified = run(database, results=[result(valorTotalHomologado="1234.57")])
    with Session(database) as session:
        assert session.scalars(select(Award)).one().value == Decimal("1234.57")
    deleted = run(database, results=[result(situacaoCompraItemResultadoId=2)])
    with Session(database) as session:
        assert session.scalars(select(Award)).all() == []
    restored = run(database)
    vanished = run(database, results=[])
    assert [
        (r.fetched, r.inserted, r.updated)
        for r in (first, same, modified, deleted, restored, vanished)
    ] == [
        (1, 1, 0),
        (1, 0, 0),
        (1, 0, 1),
        (1, 0, 1),
        (1, 0, 1),
        (1, 0, 1),
    ]
    with Session(database) as session:
        assert len(session.scalars(select(Procurement)).all()) == 1
        assert len(session.scalars(select(Item)).all()) == 1
        assert session.scalars(select(Award)).all() == []
        assert len(session.scalars(select(CollectionRun)).all()) == 6


def test_privacy_and_kind(database: Engine) -> None:
    run(
        database,
        results=[
            result(),
            result(tipoPessoa="PF", sequencialResultado=2),
            {"tipoPessoa": "PJ", "niFornecedor": "ignored"},
            contract(),
        ],
    )
    with Session(database) as session:
        awards = session.scalars(select(Award)).all()
        assert len(awards) == 1
        assert awards[0].kind == "homologado"
        assert awards[0].value == Decimal("1234.56")


def test_partial_and_keyword(database: Engine) -> None:
    outcome = run(
        database,
        purchases=[
            procurement(),
            procurement(numeroControlePNCP="other", objetoCompra="hardware"),
            procurement(numeroControlePNCP="invalid", objetoCompra=None),
        ],
        results=[result(), result(sequencialResultado=2, valorTotalHomologado="invalid")],
    )
    assert (outcome.status, outcome.fetched, outcome.inserted) == ("partial", 3, 1)
    assert outcome.error == "2 parse errors (objetoCompra: 1, valorTotalHomologado: 1)"
    with Session(database) as session:
        assert len(session.scalars(select(Award)).all()) == 1


def test_partial_result_reconciliation(database: Engine) -> None:
    run(database, results=[result(), result(sequencialResultado=2)])
    outcome = run(
        database,
        results=[
            result(situacaoCompraItemResultadoId=2),
            result(sequencialResultado=None),
        ],
    )
    assert (outcome.status, outcome.updated) == ("partial", 1)
    with Session(database) as session:
        assert session.scalars(select(Award.sequence)).all() == [2]


def test_retry_exhaustion(database: Engine) -> None:
    outcome = run(database, fail=True)
    assert (outcome.status, outcome.inserted, outcome.updated) == ("failed", 0, 0)
    assert outcome.error == "PNCP retry exhausted after 4 attempts"
    with Session(database) as session:
        assert session.scalars(select(Procurement)).all() == []
        assert session.get_one(CollectionRun, outcome.id).status == "failed"


def test_rollback_after_first_write(database: Engine) -> None:
    # The first item and award can be inserted, then the second exceeds INTEGER.
    outcome = run(database, items=[item(), item(numeroItem=2**40)])
    # A mismatched award is skipped, but the oversized item still fails at persistence.
    assert (outcome.status, outcome.inserted, outcome.updated) == ("failed", 0, 0)
    assert outcome.error == "Database error"
    with Session(database) as session:
        for table in ("procurement", "item", "award"):
            assert session.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0
        assert session.get_one(CollectionRun, outcome.id).status == "failed"
