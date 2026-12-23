from dataclasses import asdict, dataclass, field
from typing import Any, cast

from sqlalchemy import Table, delete, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import models
from app.parsers.models import Award, Item, Procurement


@dataclass
class ItemBatch:
    item: Item
    awards: list[Award] = field(default_factory=list)
    skipped_sequences: set[int] = field(default_factory=set)
    discarded_sequences: set[int] = field(default_factory=set)
    complete: bool = True


@dataclass
class ProcurementBatch:
    procurement: Procurement
    items: list[ItemBatch]
    complete: bool = True


def _upsert(
    session: Session, model: type[models.Base], keys: dict[str, Any], values: dict[str, Any]
) -> tuple[int, bool, bool]:
    table = cast(Table, model.__table__)
    statement = insert(table).values(**keys, **values)
    first = statement.on_conflict_do_nothing(index_elements=list(keys)).returning(table.c.id)
    inserted_id = session.execute(first).scalar_one_or_none()
    if inserted_id is not None:
        return int(inserted_id), True, True

    # A conflict update locks the row even if all its fields are unchanged.
    update = statement.on_conflict_do_update(
        index_elements=list(keys),
        set_=values,
        where=or_(*(table.c[name].is_distinct_from(value) for name, value in values.items())),
    ).returning(table.c.id)
    updated_id = session.execute(update).scalar_one_or_none()
    if updated_id is not None:
        return int(updated_id), False, True
    existing_id = session.execute(select(table.c.id).filter_by(**keys)).scalar_one()
    return int(existing_id), False, False


def save_batch(session: Session, batch: list[ProcurementBatch]) -> tuple[int, int]:
    inserted = updated = 0
    # Consistent lock order for overlapping batches.
    for record in sorted(batch, key=lambda record: record.procurement.control_number):
        values = asdict(record.procurement)
        control_number = values.pop("control_number")
        procurement_id, new, changed = _upsert(
            session, models.Procurement, {"control_number": control_number}, values
        )
        for entry in record.items:
            item_id, _, item_changed = _upsert(
                session,
                models.Item,
                {"procurement_id": procurement_id, "number": entry.item.number},
                {"description": entry.item.description},
            )
            changed |= item_changed
            keep = set(entry.skipped_sequences)
            for award in entry.awards:
                award_values = asdict(award)
                award_values.pop("procurement_control_number")
                award_values.pop("item_number")
                sequence = award_values.pop("sequence")
                keep.add(sequence)
                _, _, award_changed = _upsert(
                    session, models.Award, {"item_id": item_id, "sequence": sequence}, award_values
                )
                changed |= award_changed
            obsolete = (
                models.Award.sequence.not_in(keep)
                if entry.complete
                else models.Award.sequence.in_(entry.discarded_sequences - keep)
            )
            removed = session.execute(
                delete(models.Award).where(models.Award.item_id == item_id, obsolete)
            )
            changed |= bool(removed.rowcount)
        if record.complete:
            missing = (
                models.Item.procurement_id == procurement_id,
                models.Item.number.not_in(entry.item.number for entry in record.items),
            )
            missing_ids = select(models.Item.id).where(*missing)
            session.execute(delete(models.Award).where(models.Award.item_id.in_(missing_ids)))
            removed_items = session.execute(delete(models.Item).where(*missing))
            changed |= bool(removed_items.rowcount)
        inserted += int(new)
        updated += int(not new and changed)
    return inserted, updated
