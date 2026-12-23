import os

from sqlalchemy import Engine, create_engine


def database_engine() -> Engine:
    return create_engine(
        os.environ["DATABASE_URL"],
        hide_parameters=True,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )
