import os
from datetime import date

from app.client.pncp import ClientConfig, PncpClient
from app.collector.collect import CollectionConfig, collect
from app.db.engine import database_engine


def main() -> int:
    config = CollectionConfig(
        start=date.fromisoformat(os.environ["COLLECTION_START"]),
        end=date.fromisoformat(os.environ["COLLECTION_END"]),
        modality=int(os.environ["COLLECTION_MODALITY"]),
        keyword=os.environ["COLLECTION_KEYWORD"],
    )
    defaults = ClientConfig()
    client_config = ClientConfig(
        consultation_url=os.getenv("PNCP_CONSULTATION_URL", defaults.consultation_url),
        integration_url=os.getenv("PNCP_INTEGRATION_URL", defaults.integration_url),
    )
    engine = database_engine()
    try:
        with PncpClient(client_config) as client:
            run = collect(engine, client, config)
        print(
            f"Run {run.id}: {run.status}; fetched={run.fetched}, "
            f"inserted={run.inserted}, updated={run.updated}"
        )
        return int(run.status == "failed")
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
