"""Read-only client for the public PNCP APIs (consultation and integration)."""

import json
import random
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, TypeGuard

import httpx

from app.client.errors import (
    PncpHttpError,
    PncpPaginationError,
    PncpResponseError,
    PncpRetryExhaustedError,
)
from app.client.retry import TRANSIENT_EXCEPTIONS, RetryPolicy

Row = dict[str, Any]

PROCUREMENTS = "/v1/contratacoes/publicacao"
ITEMS = "/v1/orgaos/{cnpj}/compras/{ano}/{sequencial}/itens"
RESULTS = "/v1/orgaos/{cnpj}/compras/{ano}/{sequencial}/itens/{numeroItem}/resultados"


def _is_http_url(value: str) -> bool:
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL:
        return False
    return url.scheme in ("http", "https") and bool(url.host)


@dataclass(frozen=True)
class ClientConfig:
    consultation_url: str = "https://pncp.gov.br/api/consulta"
    integration_url: str = "https://pncp.gov.br/api/pncp"
    timeout: float = 30.0
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    max_pages: int = 1000

    def __post_init__(self) -> None:
        for name in ("consultation_url", "integration_url"):
            if not _is_http_url(getattr(self, name)):
                raise ValueError(f"{name} must be an absolute http(s) URL")


class PncpClient:
    def __init__(
        self,
        config: ClientConfig | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = random.random,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._config = config or ClientConfig()
        self._sleep = sleep
        self._jitter = jitter
        self._now = now
        self._http = httpx.Client(
            transport=transport,
            timeout=self._config.timeout,
            headers={"Accept": "application/json"},
        )

    def __enter__(self) -> "PncpClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def iter_procurements(
        self,
        start: date,
        end: date,
        modality: int,
        *,
        uf: str | None = None,
        page_size: int = 50,
    ) -> Iterator[Row]:
        """Yield procurements published in the period.

        Rows are yielded page by page, so a `PncpPaginationError` can be raised after
        some rows were already consumed: the caller must discard the whole batch.
        """
        if not 10 <= page_size <= 50:
            raise ValueError("page_size must be between 10 and 50")
        params: dict[str, str | int] = {
            "dataInicial": start.strftime("%Y%m%d"),
            "dataFinal": end.strftime("%Y%m%d"),
            "codigoModalidadeContratacao": modality,
            "tamanhoPagina": page_size,
        }
        if uf:
            params["uf"] = uf
        url = self._config.consultation_url.rstrip("/") + PROCUREMENTS
        seen: set[str] = set()
        announced: tuple[int, int] | None = None
        for page in range(1, self._config.max_pages + 1):
            payload = self._get(url, PROCUREMENTS, {**params, "pagina": page})
            if payload is None:
                if page == 1:
                    return
                raise PncpPaginationError(f"page {page} of {PROCUREMENTS} is missing")
            rows, total_pages, total_rows = _read_page(payload, page)
            announced = announced or (total_pages, total_rows)
            if announced != (total_pages, total_rows):
                raise PncpPaginationError(f"totals of {PROCUREMENTS} changed at page {page}")
            if not rows:
                if page < total_pages or len(seen) < total_rows:
                    raise PncpPaginationError(f"page {page} of {PROCUREMENTS} is missing")
                return
            for row in rows:
                key = row.get("numeroControlePNCP")
                if not isinstance(key, str) or not key:
                    raise PncpResponseError("procurement without numeroControlePNCP")
                if key in seen:
                    raise PncpPaginationError(f"page {page} of {PROCUREMENTS} repeats records")
                seen.add(key)
                yield row
            if page >= total_pages:
                if len(seen) != total_rows:
                    raise PncpPaginationError(
                        f"{PROCUREMENTS} announced {total_rows} records and sent {len(seen)}"
                    )
                return
        raise PncpPaginationError(f"{PROCUREMENTS} exceeds {self._config.max_pages} pages")

    def get_items(self, cnpj: str, year: int, sequence: int, *, page_size: int = 100) -> list[Row]:
        """Return every item of a procurement.

        This endpoint reports no totals, so pages are read until an empty one: stopping
        at a short page would lose data if the server capped the page size.
        """
        if not 1 <= page_size <= 500:
            raise ValueError("page_size must be between 1 and 500")
        url = self._purchase_url(cnpj, year, sequence) + "/itens"
        items: list[Row] = []
        seen: set[int] = set()
        for page in range(1, self._config.max_pages + 1):
            payload = self._get(url, ITEMS, {"pagina": page, "tamanhoPagina": page_size})
            rows = [] if payload is None else _read_rows(payload, ITEMS)
            if not rows:
                return items
            for row in rows:
                number = row.get("numeroItem")
                if not isinstance(number, int):
                    raise PncpResponseError("item without numeroItem")
                if number in seen:
                    raise PncpPaginationError(f"page {page} of {ITEMS} repeats records")
                seen.add(number)
                items.append(row)
        raise PncpPaginationError(f"{ITEMS} exceeds {self._config.max_pages} pages")

    def get_item_results(self, cnpj: str, year: int, sequence: int, item: int) -> list[Row]:
        url = f"{self._purchase_url(cnpj, year, sequence)}/itens/{int(item)}/resultados"
        payload = self._get(url, RESULTS)
        return [] if payload is None else _read_rows(payload, RESULTS)

    def _purchase_url(self, cnpj: str, year: int, sequence: int) -> str:
        # Path segments come from API data, so reject anything that could change the route.
        if not (len(cnpj) == 14 and cnpj.isascii() and cnpj.isalnum()):
            raise ValueError("cnpj must have 14 letters or digits")
        base = self._config.integration_url.rstrip("/")
        return f"{base}/v1/orgaos/{cnpj}/compras/{int(year)}/{int(sequence)}"

    def _get(
        self, url: str, endpoint: str, params: Mapping[str, str | int] | None = None
    ) -> object | None:
        """GET with retry. Returns None for 204."""
        policy = self._config.retry
        status: int | None = None
        for attempt in range(1, policy.max_attempts + 1):
            wait: float | None = None
            try:
                response = self._http.get(url, params=params)
            except TRANSIENT_EXCEPTIONS:
                status = None
            except (httpx.HTTPError, httpx.InvalidURL):
                # `from None`: httpx exceptions carry the full request URL.
                raise PncpResponseError(f"request to {endpoint} failed") from None
            else:
                status = response.status_code
                if status == 204:
                    return None
                if status == 200:
                    return _decode(response, endpoint)
                if not policy.is_transient_status(status):
                    raise PncpHttpError(endpoint, status)
                wait = policy.retry_after(response.headers.get("Retry-After"), self._now())
            if attempt < policy.max_attempts:
                self._sleep(policy.backoff(attempt, self._jitter()) if wait is None else wait)
        raise PncpRetryExhaustedError(endpoint, policy.max_attempts, status)


def _decode(response: httpx.Response, endpoint: str) -> object:
    try:
        payload: object = json.loads(response.content, parse_float=Decimal)
    except ValueError:
        raise PncpResponseError(f"invalid JSON from {endpoint}") from None
    if payload is None:  # None means 204; a literal null is a broken answer
        raise PncpResponseError(f"null body from {endpoint}")
    return payload


def _read_rows(payload: object, endpoint: str) -> list[Row]:
    if not isinstance(payload, list) or not all(isinstance(row, dict) for row in payload):
        raise PncpResponseError(f"expected a list of objects from {endpoint}")
    return payload


def _is_count(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _read_page(payload: object, page: int) -> tuple[list[Row], int, int]:
    if not isinstance(payload, dict):
        raise PncpResponseError(f"expected an object from {PROCUREMENTS}")
    total_pages = payload.get("totalPaginas")
    total_rows = payload.get("totalRegistros")
    if not _is_count(total_pages) or not _is_count(total_rows):
        raise PncpResponseError(f"missing or invalid totals from {PROCUREMENTS}")
    if (total_rows > 0 and total_pages == 0) or total_pages > max(1, total_rows):
        raise PncpPaginationError(f"incoherent totals from {PROCUREMENTS}")
    rows = _read_rows(payload.get("data"), PROCUREMENTS)
    number = payload.get("numeroPagina")
    if (number is not None and not _is_count(number)) or (rows and number != page):
        raise PncpPaginationError(f"asked for page {page} of {PROCUREMENTS}, got another one")
    return rows, total_pages, total_rows
