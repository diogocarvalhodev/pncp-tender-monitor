import logging
import os
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, func, make_url, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.api.main import app
from app.api.routes import get_session
from app.db.models import Award, CollectionRun, Item, Procurement
from tests.integration.conftest import migrated_database

UNREACHABLE = "postgresql+psycopg://demo:hidden_word@127.0.0.1:1/pncp"


@pytest.fixture(scope="module")
def module_database() -> Iterator[Engine]:
    with migrated_database() as engine:
        yield engine


@pytest.fixture
def database(module_database: Engine, monkeypatch: pytest.MonkeyPatch) -> Engine:
    """One migrated database for the module, emptied before each test."""
    with module_database.begin() as connection:
        connection.execute(text("TRUNCATE award, item, procurement, collection_run"))
    url = module_database.url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    return module_database


def procurement(number: int, **changes: Any) -> Procurement:
    values: dict[str, Any] = {
        "id": number,
        "control_number": f"11222333000181-1-{number:06}/2026",
        "agency_cnpj": "11222333000181",
        "agency_name": "Example Agency",
        "uf": "RJ",
        "object": "Licença de software",
        "modality": "Pregão",
        "published_at": datetime(2026, 1, 10, 12, tzinfo=UTC),
        "estimated_value": Decimal("1500.10"),
    }
    return Procurement(**values | changes)


def add(database: Engine, *rows: object) -> None:
    with Session(database) as session, session.begin():
        for row in rows:
            session.add(row)
            session.flush()


def award(number: int, item_id: int, **changes: Any) -> Award:
    values: dict[str, Any] = {
        "id": number,
        "item_id": item_id,
        "sequence": number,
        "supplier_cnpj": "11444777000161",
        "supplier_name": "Example Supplier LTDA",
        "value": Decimal("12345678901234567.89"),
        "result_date": date(2026, 2, 1),
        "kind": "homologado",
    }
    return Award(**values | changes)


@pytest.fixture
def client(database: Engine) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def run(number: int, day: int) -> CollectionRun:
    return CollectionRun(
        id=number,
        started_at=datetime(2026, 1, day, tzinfo=UTC),
        window_start=date(2026, 1, 1),
        window_end=date(2026, 1, 31),
        status="running",
    )


def ids(client: TestClient, **params: Any) -> list[int]:
    response = client.get("/procurements", params=params)
    assert response.status_code == 200, response.text
    return [row["id"] for row in response.json()["items"]]


def queries(client: TestClient, path: str) -> int:
    statements: list[str] = []

    def record(*args: Any) -> None:
        statements.append(args[2])

    event.listen(app.state.engine, "before_cursor_execute", record)
    try:
        assert client.get(path).status_code == 200
    finally:
        event.remove(app.state.engine, "before_cursor_execute", record)
    return len(statements)


def test_filters_alone_and_combined(database: Engine, client: TestClient) -> None:
    add(
        database,
        procurement(1, object="Software 100% web"),
        procurement(2, uf="SP", object="Software 1000 web"),
        procurement(3, object="modulo a_b"),
        procurement(4, object="modulo axb"),
        procurement(5, object="pasta c:\\dados", published_at=datetime(2026, 3, 1, tzinfo=UTC)),
    )

    assert ids(client, uf="sp") == [2]
    assert ids(client, q="SOFTWARE") == [2, 1]
    assert ids(client, q="100%") == [1]
    assert ids(client, q="a_b") == [3]
    assert ids(client, q="\\") == [5]
    assert ids(client, **{"from": "2026-02-01"}) == [5]
    assert ids(client, to="2026-02-01") == [4, 3, 2, 1]
    assert ids(client, uf="RJ", q="web", to="2026-01-31", **{"from": "2026-01-01"}) == [1]
    assert ids(client, uf="SP", q="modulo") == []


def test_dates_are_inclusive_brasilia_days(database: Engine, client: TestClient) -> None:
    moments = [
        datetime(2026, 1, 10, 2, 59, 59, tzinfo=UTC),
        datetime(2026, 1, 10, 3, tzinfo=UTC),
        datetime(2026, 1, 11, 2, 59, 59, 999999, tzinfo=UTC),
        datetime(2026, 1, 11, 3, tzinfo=UTC),
    ]
    add(database, *(procurement(n, published_at=moment) for n, moment in enumerate(moments, 1)))

    assert ids(client, to="2026-01-10", **{"from": "2026-01-10"}) == [3, 2]


def test_pagination_and_order(database: Engine, client: TestClient) -> None:
    newest = datetime(2026, 1, 12, tzinfo=UTC)
    add(database, procurement(1, published_at=newest), *(procurement(n) for n in range(2, 23)))

    first = client.get("/procurements").json()
    assert (first["page"], first["size"], first["total"]) == (1, 20, 22)
    assert [row["id"] for row in first["items"]] == [1, *range(22, 3, -1)]
    assert ids(client, page=2) == [3, 2]
    assert ids(client, page=22, size=1) == [2]
    assert len(ids(client, size=100)) == 22
    beyond = client.get("/procurements", params={"page": 3}).json()
    assert beyond == {"items": [], "page": 3, "size": 20, "total": 22}


@pytest.mark.parametrize(
    "path",
    [
        "/procurements?page=0",
        "/procurements?page=1000001",
        "/procurements?size=0",
        "/procurements?size=101",
        "/procurements?uf=RIO",
        "/procurements?q=",
        "/procurements?q=%00",
        f"/procurements?q={'x' * 201}",
        "/procurements?from=2026-13-01",
        "/procurements?to=9999-12-31",
        "/procurements?from=2026-01-02&to=2026-01-01",
        "/procurements/abc",
        "/procurements/0",
        "/procurements/2147483648",
        "/awards?size=101",
        "/runs?page=0",
    ],
)
def test_invalid_parameters(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    # Rejected before any query, so no database is needed.
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE)
    with TestClient(app) as client:
        assert client.get(path).status_code == 422


def test_valid_extremes(database: Engine, client: TestClient) -> None:
    add(database, procurement(1, object="x" * 200))

    assert ids(client, q="x") == [1]
    assert ids(client, q="x" * 200) == [1]
    assert ids(client, page=1_000_000, size=100) == []
    assert ids(client, to="9998-12-31") == [1]
    assert ids(client, **{"from": "9998-12-31"}) == []


def test_detail(database: Engine, client: TestClient) -> None:
    add(
        database,
        procurement(1),
        Item(id=1, procurement_id=1, number=2, description="second"),
        Item(id=2, procurement_id=1, number=1, description="first"),
        award(1, 1),
    )

    body = client.get("/procurements/1").json()

    assert body["published_at"] == "2026-01-10T12:00:00Z"
    assert body["estimated_value"] == "1500.10"
    assert [(item["number"], len(item["awards"])) for item in body["items"]] == [(1, 0), (2, 1)]
    assert body["items"][1]["awards"][0]["value"] == "12345678901234567.89"
    missing = client.get("/procurements/999")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Contratação não encontrada."}


def test_awards_and_runs(database: Engine, client: TestClient) -> None:
    # Date order differs from id order, with a tie in each list.
    add(
        database,
        procurement(1),
        Item(id=1, procurement_id=1, number=7, description="example"),
        award(1, 1, result_date=None),
        award(2, 1, result_date=date(2026, 3, 1)),
        award(3, 1),
        award(4, 1),
        run(1, day=3),
        run(2, day=1),
        run(3, day=2),
        run(4, day=2),
    )

    awards = client.get("/awards", params={"size": 3}).json()
    assert awards["total"] == 4
    assert [row["id"] for row in awards["items"]] == [2, 4, 3]
    assert (awards["items"][0]["procurement_id"], awards["items"][0]["item_number"]) == (1, 7)
    last = client.get("/awards", params={"size": 3, "page": 2}).json()
    assert [row["id"] for row in last["items"]] == [1]
    listed = client.get("/runs").json()
    assert listed["total"] == 4
    assert [row["id"] for row in listed["items"]] == [1, 4, 3, 2]
    assert listed["items"][0]["started_at"] == "2026-01-03T00:00:00Z"
    assert listed["items"][0]["finished_at"] is None


def test_query_count_does_not_grow_with_rows(database: Engine, client: TestClient) -> None:
    def seed(number: int) -> None:
        add(
            database,
            procurement(number),
            Item(id=number, procurement_id=number, number=1, description="example"),
            Item(id=number + 100, procurement_id=1, number=number + 100, description="example"),
            award(number, number),
            award(number + 100, number + 100),
            run(number, day=number),
        )

    paths = ["/procurements", "/procurements/1", "/awards", "/runs"]
    seed(1)
    before = [queries(client, path) for path in paths]
    for number in range(2, 6):
        seed(number)

    assert before == [2, 3, 2, 2]
    assert [queries(client, path) for path in paths] == before


def test_session_is_a_read_only_snapshot(database: Engine, client: TestClient) -> None:
    add(database, procurement(1))
    sessions = get_session(SimpleNamespace(app=app))  # type: ignore[arg-type]
    session = next(sessions)
    count = select(func.count()).select_from(Procurement)
    try:
        assert session.scalar(text("SHOW transaction_read_only")) == "on"
        assert session.scalar(count) == 1
        add(database, procurement(2))
        assert session.scalar(count) == 1
        with pytest.raises(DBAPIError, match="read-only transaction"):
            session.execute(text("DELETE FROM procurement"))
    finally:
        sessions.close()
    assert ids(client) == [2, 1]


@pytest.mark.parametrize("path", ["/procurements", "/procurements/1", "/awards", "/runs"])
def test_database_unavailable(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, path: str
) -> None:
    # A missing database fails at once; an unused port waits for the connect timeout.
    url = make_url(os.environ["DATABASE_URL"]).set(database=f"missing_{uuid4().hex}")
    monkeypatch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
    with caplog.at_level(logging.ERROR, logger="app.api.main"), TestClient(app) as client:
        response = client.get(path)

    assert response.status_code == 503
    assert response.json() == {"detail": "Banco de dados indisponível."}
    assert caplog.messages == ["database error: OperationalError"]
