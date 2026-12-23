from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.client.errors import PncpError, PncpRetryExhaustedError
from app.client.pncp import PncpClient
from app.db.models import CollectionRun
from app.parsers.errors import ParseError
from app.parsers.keywords import matches_keyword
from app.parsers.pncp import parse_award, parse_item, parse_procurement, parse_purchase_ref
from app.repository.storage import ItemBatch, ProcurementBatch, save_batch


@dataclass(frozen=True)
class CollectionConfig:
    start: date
    end: date
    modality: int
    keyword: str

    def __post_init__(self) -> None:
        if self.start > self.end or self.modality < 1 or not self.keyword.strip():
            raise ValueError("invalid collection window, modality or keyword")


@dataclass
class FetchState:
    fetched: int = 0
    errors: Counter[str] = field(default_factory=Counter)

    def partial_error(self) -> str | None:
        if not self.errors:
            return None
        fields = ", ".join(f"{name}: {count}" for name, count in sorted(self.errors.items()))
        return f"{sum(self.errors.values())} parse errors ({fields})"


def fetch_batch(
    client: PncpClient, config: CollectionConfig, state: FetchState
) -> list[ProcurementBatch]:
    batch: list[ProcurementBatch] = []
    for row in client.iter_procurements(config.start, config.end, config.modality):
        state.fetched += 1
        try:
            procurement = parse_procurement(row)
            if not matches_keyword(procurement.object, config.keyword):
                continue
            ref = parse_purchase_ref(row)
        except ParseError as error:
            state.errors[error.field] += 1
            continue
        record = ProcurementBatch(procurement, [])
        batch.append(record)
        for raw_item in client.get_items(ref.cnpj, ref.year, ref.sequence):
            try:
                item = parse_item(raw_item, procurement.control_number)
            except ParseError as error:
                state.errors[error.field] += 1
                record.complete = False
                continue
            entry = ItemBatch(item)
            record.items.append(entry)
            raw_awards = client.get_item_results(ref.cnpj, ref.year, ref.sequence, item.number)
            occurrences = Counter(
                row["sequencialResultado"]
                for row in raw_awards
                if type(row.get("sequencialResultado")) is int
            )
            for raw_award in raw_awards:
                raw_sequence = raw_award.get("sequencialResultado")
                sequence = (
                    raw_sequence
                    if isinstance(raw_sequence, int) and not isinstance(raw_sequence, bool)
                    else None
                )
                if sequence is not None and occurrences[sequence] > 1:
                    state.errors["sequencialResultado"] += 1
                    entry.skipped_sequences.add(sequence)
                    continue
                try:
                    award = parse_award(raw_award, procurement.control_number)
                    if award is not None:
                        if award.item_number != item.number:
                            raise ParseError("numeroItem")
                        entry.awards.append(award)
                    elif sequence is not None:
                        entry.discarded_sequences.add(sequence)
                except ParseError as error:
                    state.errors[error.field] += 1
                    if sequence is not None:
                        entry.skipped_sequences.add(sequence)
                    else:
                        entry.complete = False
    return batch


def collect(engine: Engine, client: PncpClient, config: CollectionConfig) -> CollectionRun:
    with Session(engine, expire_on_commit=False) as session, session.begin():
        run = CollectionRun(
            started_at=datetime.now(UTC),
            window_start=config.start,
            window_end=config.end,
            status="running",
        )
        session.add(run)
        session.flush()
        run_id = run.id

    state = FetchState()
    try:
        batch = fetch_batch(client, config, state)
        with Session(engine, expire_on_commit=False) as session, session.begin():
            run = session.get_one(CollectionRun, run_id)
            run.inserted, run.updated = save_batch(session, batch)
            run.fetched = state.fetched
            run.error = state.partial_error()
            run.status = "partial" if run.error else "succeeded"
            run.finished_at = datetime.now(UTC)
        return run
    except BaseException as error:
        # Only controlled metadata reaches the database, never driver or HTTP payloads.
        if isinstance(error, PncpRetryExhaustedError):
            reason = f"PNCP retry exhausted after {error.attempts} attempts"
        elif isinstance(error, PncpError):
            reason = "PNCP client error"
        elif isinstance(error, SQLAlchemyError):
            reason = "Database error"
        else:
            reason = "Unexpected collection error"
        with Session(engine, expire_on_commit=False) as session, session.begin():
            run = session.get_one(CollectionRun, run_id)
            run.status = "failed"
            run.error = reason
            run.fetched = state.fetched
            run.finished_at = datetime.now(UTC)
        if not isinstance(error, PncpError | SQLAlchemyError):
            raise
        return run
