import os

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app import db, models  # Carga los modelos sin arrancar Flask.
from app.config import database_connection_url


def run_migrations():
    database_url = os.environ.get("MIGRATION_DATABASE_URL")
    if not database_url:
        raise SystemExit("Configura MIGRATION_DATABASE_URL para la base de destino.")
    url = database_connection_url(database_url)
    if context.is_offline_mode():
        context.configure(url=url, target_metadata=db.metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=db.metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
