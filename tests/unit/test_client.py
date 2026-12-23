import traceback
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.client import (
    ClientConfig,
    PncpClient,
    PncpHttpError,
    PncpPaginationError,
    PncpResponseError,
    PncpRetryExhaustedError,
    RetryPolicy,
)

CNPJ = "11222333000181"
NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
Step = httpx.Response | Exception


class Api:
    """Scripted transport that records requests and waits instead of sleeping."""

    def __init__(self, *steps: Step) -> None:
        self.steps = list(steps)
        self.requests: list[httpx.Request] = []
        self.waits: list[float] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    def client(self, config: ClientConfig | None = None) -> PncpClient:
        return PncpClient(
            config,
            transport=httpx.MockTransport(self.handle),
            sleep=self.waits.append,
            jitter=lambda: 0.5,
            now=lambda: NOW,
        )


def ok(body: Any) -> httpx.Response:
    return httpx.Response(200, json=body)


def page(number: int, keys: list[str], total_pages: int, total_rows: int) -> httpx.Response:
    return ok(
        {
            "data": [{"numeroControlePNCP": key} for key in keys],
            "numeroPagina": number,
            "totalPaginas": total_pages,
            "totalRegistros": total_rows,
        }
    )


def procurements(api: Api, config: ClientConfig | None = None) -> list[str]:
    rows = api.client(config).iter_procurements(date(2026, 1, 1), date(2026, 1, 31), 6)
    return [row["numeroControlePNCP"] for row in rows]


@pytest.mark.parametrize(
    "failure",
    [
        httpx.Response(429),
        httpx.Response(500),
        httpx.Response(503),
        httpx.ConnectError("refused"),
        httpx.ReadTimeout("slow"),
        httpx.RemoteProtocolError("dropped"),
    ],
)
def test_transient_failure_is_retried(failure: Step) -> None:
    api = Api(failure, ok([]))
    assert api.client().get_item_results(CNPJ, 2026, 1, 1) == []
    assert len(api.requests) == 2
    assert api.waits == [0.75]


def test_backoff_grows_and_respects_ceiling() -> None:
    config = ClientConfig(retry=RetryPolicy(max_attempts=5, base_delay=1, max_delay=4))
    api = Api(*[httpx.Response(500)] * 5)
    with pytest.raises(PncpRetryExhaustedError) as caught:
        api.client(config).get_item_results(CNPJ, 2026, 1, 1)
    assert api.waits == [0.75, 1.5, 3.0, 3.0]
    assert (caught.value.attempts, caught.value.status) == (5, 500)
    assert CNPJ not in str(caught.value)
    assert "http" not in str(caught.value)


def test_giving_up_on_connection_failures_hides_details() -> None:
    api = Api(*[httpx.ConnectError(f"cannot reach https://host/{CNPJ}")] * 4)
    with pytest.raises(PncpRetryExhaustedError) as caught:
        api.client().get_item_results(CNPJ, 2026, 1, 1)
    assert caught.value.status is None
    assert CNPJ not in str(caught.value)
    assert caught.value.__cause__ is None


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("7", 7.0),
        ("Thu, 01 Jan 2026 12:00:09 GMT", 9.0),
        ("Thu, 01 Jan 2026 11:00:00 GMT", 0.0),
        ("99999", 120.0),
        ("soon", 0.75),
    ],
)
def test_retry_after_header(header: str, expected: float) -> None:
    api = Api(httpx.Response(429, headers={"Retry-After": header}), ok([]))
    api.client().get_item_results(CNPJ, 2026, 1, 1)
    assert api.waits == [expected]


@pytest.mark.parametrize("status", [301, 400, 401, 404, 422])
def test_permanent_status_fails_at_once(status: int) -> None:
    api = Api(httpx.Response(status, text="private detail"))
    with pytest.raises(PncpHttpError) as caught:
        api.client().get_item_results(CNPJ, 2026, 1, 1)
    assert caught.value.status == status
    assert len(api.requests) == 1
    assert api.waits == []
    assert "private detail" not in str(caught.value)


@pytest.mark.parametrize(
    "call",
    [
        lambda client: client.get_item_results(CNPJ, 2026, 1, 1),
        lambda client: client.get_items(CNPJ, 2026, 1),
    ],
)
@pytest.mark.parametrize("body", [b"<html>", b'{"unexpected": 1}', b"[1]"])
def test_unexpected_body_is_an_error(call: Callable[[PncpClient], object], body: bytes) -> None:
    with pytest.raises(PncpResponseError):
        call(Api(httpx.Response(200, content=body)).client())


def test_requests_are_gets_on_configured_urls() -> None:
    config = ClientConfig(consultation_url="http://a.test/c/", integration_url="http://b.test/i")
    api = Api(page(1, ["a"], 1, 1), ok([]), ok([]))
    procurements(api, config)
    client = api.client(config)
    client.get_items(CNPJ, 2026, 5)
    client.get_item_results(CNPJ, 2026, 5, 2)
    assert {request.method for request in api.requests} == {"GET"}
    first, items, results = (request.url for request in api.requests)
    assert (first.host, first.path) == ("a.test", "/c/v1/contratacoes/publicacao")
    assert dict(first.params) == {
        "dataInicial": "20260101",
        "dataFinal": "20260131",
        "codigoModalidadeContratacao": "6",
        "tamanhoPagina": "50",
        "pagina": "1",
    }
    assert items.path == f"/i/v1/orgaos/{CNPJ}/compras/2026/5/itens"
    assert results.path == f"/i/v1/orgaos/{CNPJ}/compras/2026/5/itens/2/resultados"
    assert api.requests[0].extensions["timeout"]["read"] == 30.0


def test_unsafe_path_segment_is_rejected() -> None:
    api = Api()
    with pytest.raises(ValueError):
        api.client().get_items("../../secret/x", 2026, 1)
    assert api.requests == []


def test_every_procurement_page_is_read() -> None:
    api = Api(page(1, ["a", "b"], 2, 3), page(2, ["c"], 2, 3))
    assert procurements(api) == ["a", "b", "c"]


@pytest.mark.parametrize("response", [httpx.Response(204), page(1, [], 0, 0), page(1, [], 1, 0)])
def test_empty_first_page_ends(response: httpx.Response) -> None:
    api = Api(response)
    assert procurements(api) == []
    assert len(api.requests) == 1


@pytest.mark.parametrize(
    "steps",
    [
        [page(1, ["a"], 2, 2), page(1, ["a"], 2, 2)],
        [page(1, ["a"], 2, 2), page(2, ["a"], 2, 2)],
        [page(1, ["a"], 3, 3), page(3, ["c"], 3, 3)],
        [page(1, ["a"], 2, 2), page(2, [], 2, 2)],
        [page(1, ["a"], 2, 2), httpx.Response(204)],
        [page(1, ["a"], 1, 2)],
    ],
    ids=["same-page", "same-records", "skipped", "empty-middle", "no-content", "short-total"],
)
def test_broken_procurement_pagination_is_an_error(steps: list[httpx.Response]) -> None:
    with pytest.raises(PncpPaginationError):
        procurements(Api(*steps))


def test_page_limit_stops_endless_pagination() -> None:
    api = Api(page(1, ["a"], 99, 99), page(2, ["b"], 99, 99))
    with pytest.raises(PncpPaginationError):
        procurements(api, ClientConfig(max_pages=2))


def test_items_are_read_until_an_empty_page() -> None:
    api = Api(ok([{"numeroItem": 1}]), ok([{"numeroItem": 2}]), ok([]))
    rows = api.client().get_items(CNPJ, 2026, 1, page_size=500)
    assert [row["numeroItem"] for row in rows] == [1, 2]


def test_repeated_item_page_is_an_error() -> None:
    api = Api(ok([{"numeroItem": 1}]), ok([{"numeroItem": 1}]))
    with pytest.raises(PncpPaginationError):
        api.client().get_items(CNPJ, 2026, 1)


def test_endless_item_pagination_is_bounded() -> None:
    api = Api(ok([{"numeroItem": 1}]), ok([{"numeroItem": 2}]))
    with pytest.raises(PncpPaginationError):
        api.client(ClientConfig(max_pages=2)).get_items(CNPJ, 2026, 1)


def test_decimal_values_are_not_rounded_through_float() -> None:
    api = Api(httpx.Response(200, content=b'[{"valorTotalHomologado": 0.10000000000000000001}]'))
    row = api.client().get_item_results(CNPJ, 2026, 1, 1)[0]
    assert row["valorTotalHomologado"] == Decimal("0.10000000000000000001")


@pytest.mark.parametrize(
    "second",
    [
        page(2, ["b"], 2, 2),
        page(2, [], 1, 1),
        page(2, ["b"], 4, 3),
        page(2, ["b"], 3, 4),
    ],
    ids=["shrunk", "shrunk-empty", "more-pages", "more-rows"],
)
def test_totals_changing_between_pages_is_an_error(second: httpx.Response) -> None:
    api = Api(page(1, ["a"], 3, 3), second, page(3, ["c"], 3, 3))
    with pytest.raises(PncpPaginationError):
        procurements(api)
    assert len(api.requests) == 2


@pytest.mark.parametrize(
    ("total_pages", "total_rows"), [(-1, 0), (0, -1), (True, 1), (1, True), (0, 1), (2, 0)]
)
def test_incoherent_totals_are_an_error(total_pages: int, total_rows: int) -> None:
    with pytest.raises((PncpResponseError, PncpPaginationError)):
        procurements(Api(page(1, [], total_pages, total_rows)))


def test_more_pages_than_rows_is_an_error() -> None:
    api = Api(page(1, ["a"], 2, 1), page(2, [], 2, 1))
    with pytest.raises(PncpPaginationError):
        procurements(api)
    assert len(api.requests) == 1


@pytest.mark.parametrize("number", [True, 1.0, "1", None])
def test_invalid_page_number_is_an_error(number: object) -> None:
    response = ok(
        {
            "data": [{"numeroControlePNCP": "a"}],
            "numeroPagina": number,
            "totalPaginas": 1,
            "totalRegistros": 1,
        }
    )
    with pytest.raises(PncpPaginationError):
        procurements(Api(response))


def test_boolean_page_number_on_empty_page_is_an_error() -> None:
    with pytest.raises(PncpPaginationError):
        procurements(Api(page(True, [], 0, 0)))


def null() -> httpx.Response:
    return httpx.Response(200, content=b"null")


@pytest.mark.parametrize(
    ("steps", "call"),
    [
        ([null()], lambda c: list(c.iter_procurements(date(2026, 1, 1), date(2026, 1, 2), 6))),
        ([null()], lambda c: c.get_items(CNPJ, 2026, 1)),
        ([ok([{"numeroItem": 1}]), null()], lambda c: c.get_items(CNPJ, 2026, 1)),
        ([null()], lambda c: c.get_item_results(CNPJ, 2026, 1, 1)),
    ],
    ids=["procurements", "items", "items-second-page", "results"],
)
def test_json_null_is_not_an_empty_answer(
    steps: list[httpx.Response], call: Callable[[PncpClient], object]
) -> None:
    with pytest.raises(PncpResponseError):
        call(Api(*steps).client())


SECRET = "111.444.777-35 https://secret.test/path"


def rendered(error: BaseException) -> str:
    return "".join(traceback.format_exception(error))


@pytest.mark.parametrize(
    "step",
    [
        httpx.UnsupportedProtocol(SECRET),
        httpx.InvalidURL(SECRET),
        httpx.Response(200, content=SECRET.encode()),
    ],
    ids=["http-error", "invalid-url", "invalid-json"],
)
def test_traceback_never_shows_private_values(step: Step) -> None:
    api = Api(step)
    with pytest.raises(PncpResponseError) as caught:
        api.client().get_item_results(CNPJ, 2026, 1, 1)
    text = rendered(caught.value)
    assert "111.444" not in text and "secret.test" not in text and CNPJ not in text
    assert len(api.requests) == 1


@pytest.mark.parametrize("url", ["", "secret.test/api", "ftp://secret.test", "http://secret:abc"])
@pytest.mark.parametrize("name", ["consultation_url", "integration_url"])
def test_invalid_base_url_is_rejected_without_echo(name: str, url: str) -> None:
    with pytest.raises(ValueError) as caught:
        ClientConfig(**{name: url})
    assert "secret" not in rendered(caught.value)


def test_each_page_is_requested_in_order() -> None:
    api = Api(page(1, ["a"], 3, 3), page(2, ["b"], 3, 3), page(3, ["c"], 3, 3))
    assert procurements(api) == ["a", "b", "c"]
    assert [request.url.params["pagina"] for request in api.requests] == ["1", "2", "3"]


def test_item_pages_advance_and_repeated_identifiers_are_rejected() -> None:
    api = Api(ok([{"numeroItem": 1}, {"numeroItem": 2}]), ok([{"numeroItem": 3}]), ok([]))
    assert len(api.client().get_items(CNPJ, 2026, 1, page_size=2)) == 3
    assert [request.url.params["pagina"] for request in api.requests] == ["1", "2", "3"]
    assert {request.url.params["tamanhoPagina"] for request in api.requests} == {"2"}
    overlapping = Api(ok([{"numeroItem": 1}, {"numeroItem": 2}]), ok([{"numeroItem": 2}]))
    with pytest.raises(PncpPaginationError):
        overlapping.client().get_items(CNPJ, 2026, 1, page_size=2)


def test_retry_after_date_is_capped() -> None:
    later = {"Retry-After": "Thu, 01 Jan 2026 13:00:00 GMT"}
    api = Api(httpx.Response(429, headers=later), ok([]))
    api.client().get_item_results(CNPJ, 2026, 1, 1)
    assert api.waits == [120.0]
