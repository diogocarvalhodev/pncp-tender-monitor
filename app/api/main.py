import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.api.routes import router
from app.api.schemas import Health
from app.db.engine import database_engine

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    engine = database_engine()
    # One snapshot per request, so totals and nested rows agree during a collection.
    app.state.engine = engine.execution_options(
        isolation_level="REPEATABLE READ", postgresql_readonly=True
    )
    try:
        yield
    finally:
        engine.dispose()


app = FastAPI(title="PNCP Tender Monitor", lifespan=lifespan)
app.include_router(router)


@app.exception_handler(SQLAlchemyError)
def database_unavailable(request: Request, error: SQLAlchemyError) -> JSONResponse:
    # Only the exception type: messages may carry SQL or connection details.
    logger.error("database error: %s", type(error).__name__)
    return JSONResponse({"detail": "Banco de dados indisponível."}, status_code=503)


@app.get("/health")
def health() -> Health:
    return Health(status="ok")
