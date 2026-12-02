import logging
import sys
import time
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlalchemy.exc import OperationalError

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.base import Base  # noqa: E402
from app.db import models  # noqa: F401, E402
from app.db.session import get_database_url  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_url() -> str:
    return config.get_main_option("sqlalchemy.url") or get_database_url()


def run_migrations_offline() -> None:
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=url.startswith("sqlite"),
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    url = get_url()
    configuration["sqlalchemy.url"] = url

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    logger = logging.getLogger("alembic.env")
    for attempt in range(1, 6):
        try:
            with connectable.connect() as connection:
                context.configure(
                    connection=connection,
                    target_metadata=target_metadata,
                    render_as_batch=url.startswith("sqlite"),
                )

                with context.begin_transaction():
                    context.run_migrations()
            break
        except OperationalError as exc:
            if attempt >= 5:
                raise
            wait_s = 3 * attempt
            logger.warning(
                "Alembic falhou ao conectar ao banco (tentativa %s/5): %s — aguardando %ss...",
                attempt,
                exc,
                wait_s,
            )
            time.sleep(wait_s)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
