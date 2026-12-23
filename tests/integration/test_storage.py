from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier, get_ident
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, event, inspect, select, text, update
from sqlalchemy.exc import IntegrityError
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
    items_by_purchase: dict[int, list[dict[str, Any]]] | None = None,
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
            if items_by_purchase is not None:
                rows = items_by_purchase[int(request.url.path.split("/")[-2])]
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


def test_zero_homologated_value_is_preserved(database: Engine) -> None:
    outcome = run(database, results=[result(valorTotalHomologado=0)])
    assert (outcome.status, outcome.inserted) == ("succeeded", 1)
    with Session(database) as session:
        award = session.scalars(select(Award)).one()
        assert (award.kind, award.value) == ("homologado", Decimal("0"))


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


@pytest.mark.parametrize("person_type", [None, "UNKNOWN"])
def test_invalid_person_type_preserves_existing_award(
    database: Engine, person_type: str | None
) -> None:
    run(database)
    malformed = result(tipoPessoa=person_type, valorTotalHomologado=99)
    if person_type is None:
        del malformed["tipoPessoa"]
    outcome = run(database, results=[malformed])
    assert (outcome.status, outcome.inserted, outcome.updated) == ("partial", 0, 0)
    assert outcome.error == "1 parse errors (tipoPessoa: 1)"
    with Session(database) as session:
        award = session.scalars(select(Award)).one()
        assert (award.sequence, award.value) == (1, Decimal("1234.56"))


def test_retry_exhaustion(database: Engine) -> None:
    outcome = run(database, fail=True)
    assert (outcome.status, outcome.inserted, outcome.updated) == ("failed", 0, 0)
    assert outcome.error == "PNCP retry exhausted after 4 attempts"
    with Session(database) as session:
        assert session.scalars(select(Procurement)).all() == []
        assert session.get_one(CollectionRun, outcome.id).status == "failed"


def test_rollback_after_first_write(database: Engine) -> None:
    # The first procurement is fully written before the second fails in storage.
    outcome = run(
        database,
        purchases=[procurement(), procurement(numeroControlePNCP="second", sequencialCompra=2)],
        items_by_purchase={1: [item()], 2: [item(numeroItem=2**40)]},
    )
    assert (outcome.status, outcome.inserted, outcome.updated) == ("failed", 0, 0)
    assert outcome.fetched == 2
    assert outcome.error == "Database error"
    with Session(database) as session:
        for table in ("procurement", "item", "award"):
            assert session.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0
        assert session.get_one(CollectionRun, outcome.id).status == "failed"


@pytest.mark.parametrize("error_type", [RuntimeError, KeyboardInterrupt])
def test_unexpected_error_records_failure_and_reraises(
    database: Engine, monkeypatch: pytest.MonkeyPatch, error_type: type[BaseException]
) -> None:
    def fail(*args: Any) -> None:
        raise error_type("sensitive payload")

    monkeypatch.setattr(PncpClient, "get_item_results", fail)
    with pytest.raises(error_type, match="sensitive payload"):
        run(database)
    with Session(database) as session:
        outcome = session.scalars(select(CollectionRun)).one()
        assert (outcome.status, outcome.fetched, outcome.inserted, outcome.updated) == (
            "failed",
            1,
            0,
            0,
        )
        assert outcome.finished_at is not None
        assert outcome.error == "Unexpected collection error"
        assert session.scalars(select(Procurement)).all() == []


@pytest.mark.parametrize("replacement", [False, True])
def test_missing_item_and_its_award_removed(database: Engine, replacement: bool) -> None:
    run(database)
    options = {"items": [item(numeroItem=2)], "results": [result(numeroItem=2)]}
    if not replacement:
        options = {"items": [], "results": []}
    outcome = run(database, **options)
    assert (outcome.status, outcome.inserted, outcome.updated) == ("succeeded", 0, 1)
    with Session(database) as session:
        assert session.scalars(select(Item.number)).all() == ([2] if replacement else [])
        assert session.scalars(select(Item.number).join(Award, Award.item_id == Item.id)).all() == (
            [2] if replacement else []
        )


def test_unreadable_item_preserves_absent_items(database: Engine) -> None:
    run(database)
    outcome = run(database, items=[item(numeroItem=2, descricao=None)])
    assert (outcome.status, outcome.inserted, outcome.updated) == ("partial", 0, 0)
    assert outcome.error == "1 parse errors (descricao: 1)"
    with Session(database) as session:
        assert session.scalars(select(Item.number)).all() == [1]
        assert session.scalars(select(Award.sequence)).all() == [1]


@pytest.mark.parametrize("existing", [False, True])
def test_duplicate_result_sequence_is_skipped(database: Engine, existing: bool) -> None:
    if existing:
        run(database)
    duplicates = [
        result(valorTotalHomologado="10"),
        result(valorTotalHomologado="20"),
        result(sequencialResultado=2),
    ]
    first = run(database, results=duplicates)
    repeated = run(database, results=duplicates)
    assert (first.status, first.inserted, first.updated) == (
        "partial",
        int(not existing),
        int(existing),
    )
    assert (repeated.status, repeated.inserted, repeated.updated) == ("partial", 0, 0)
    assert first.error == repeated.error == "2 parse errors (sequencialResultado: 2)"
    with Session(database) as session:
        awards = session.scalars(select(Award).order_by(Award.sequence)).all()
        assert [(award.sequence, award.value) for award in awards] == (
            [(1, Decimal("1234.56")), (2, Decimal("1234.56"))]
            if existing
            else [(2, Decimal("1234.56"))]
        )


def test_procurement_and_item_changes_count_as_updates(database: Engine) -> None:
    run(database)
    changed_purchase = procurement(valorTotalEstimado=1600)
    changed_item = item(descricao="Revised item")
    parent = run(database, purchases=[changed_purchase])
    child = run(database, purchases=[changed_purchase], items=[changed_item])
    same = run(database, purchases=[changed_purchase], items=[changed_item])
    assert [(r.inserted, r.updated) for r in (parent, child, same)] == [(0, 1), (0, 1), (0, 0)]
    with Session(database) as session:
        assert session.scalars(select(Procurement.estimated_value)).one() == Decimal("1600")
        assert session.scalars(select(Item.description)).one() == "Revised item"


def test_overlapping_collections(database: Engine) -> None:
    purchases = [procurement(), procurement(numeroControlePNCP="second", sequencialCompra=2)]
    barrier = Barrier(2, timeout=10)
    first_keys: dict[int, str] = {}

    def synchronize(*args: Any) -> None:
        _, _, statement, parameters, _, _ = args
        thread_id = get_ident()
        if statement.startswith("INSERT INTO procurement ") and thread_id not in first_keys:
            first_keys[thread_id] = parameters["control_number"]
            barrier.wait()

    event.listen(database, "before_cursor_execute", synchronize)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            forward = pool.submit(run, database, purchases=purchases)
            backward = pool.submit(run, database, purchases=list(reversed(purchases)))
            outcomes = [forward.result(timeout=15), backward.result(timeout=15)]
    finally:
        event.remove(database, "before_cursor_execute", synchronize)
    assert list(first_keys.values()) == [purchases[0]["numeroControlePNCP"]] * 2
    assert sorted((r.status, r.inserted, r.updated) for r in outcomes) == [
        ("succeeded", 0, 0),
        ("succeeded", 2, 0),
    ]
    with Session(database) as session:
        assert len(session.scalars(select(Procurement)).all()) == 2
        assert len(session.scalars(select(Item)).all()) == 2
        assert len(session.scalars(select(Award)).all()) == 2


def test_award_kind_constraint(database: Engine) -> None:
    run(database)
    with Session(database) as session, session.begin():
        session.execute(update(Award).values(kind="contratado"))
    with pytest.raises(IntegrityError, match="ck_award_kind"):
        with Session(database) as session, session.begin():
            session.execute(update(Award).values(kind="other"))
