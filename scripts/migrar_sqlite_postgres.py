"""Crear una copia consistente de SQLite e importarla a PostgreSQL."""

import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import click
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from app import db, models
from app.config import database_connection_url


def open_readonly(path):
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def validate_sqlite(connection):
    if connection.exec_driver_sql("PRAGMA integrity_check").all() != [("ok",)]:
        raise click.ClickException("SQLite no superó la comprobación de integridad.")
    if connection.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
        raise click.ClickException("SQLite contiene referencias sin destino.")

    inspector = inspect(connection)
    actual = set(inspector.get_table_names())
    expected = set(db.metadata.tables)
    differences = actual.symmetric_difference(expected)
    # Las copias anteriores a la revisión 0002 parten sin columnas bloqueadas.
    if "grade_column_locks" not in actual:
        differences.discard("grade_column_locks")
    if differences:
        differences = ", ".join(sorted(differences))
        raise click.ClickException(f"El esquema de SQLite difiere en estas tablas: {differences}.")
    for table in db.metadata.sorted_tables:
        if table.name not in actual:
            continue
        columns = {column["name"] for column in inspector.get_columns(table.name)}
        if columns != set(table.c.keys()):
            raise click.ClickException(f"Las columnas de {table.name} no coinciden con el modelo.")
    return actual


def utc_values(row):
    # SQLite pierde la zona al guardar los datetime UTC emitidos por Flask.
    return {
        key: value.replace(tzinfo=timezone.utc)
        if isinstance(value, datetime) and value.tzinfo is None else value
        for key, value in row.items()
    }


def reset_sequence(connection, table, table_name):
    sequence = connection.execute(text("""
        SELECT namespace.nspname, sequence.relname
        FROM pg_class AS sequence
        JOIN pg_namespace AS namespace ON namespace.oid = sequence.relnamespace
        WHERE sequence.oid = CAST(pg_get_serial_sequence(:table_name, 'id') AS regclass)
    """), {"table_name": table_name}).one_or_none()
    if sequence is None:
        raise click.ClickException(f"Falta la secuencia de identificadores de {table.name}.")
    highest_id = connection.scalar(select(func.max(table.c.id)))
    next_id = max(highest_id or 0, 0) + 1
    quote = connection.dialect.identifier_preparer.quote_identifier
    connection.exec_driver_sql(
        f"ALTER SEQUENCE {quote(sequence.nspname)}.{quote(sequence.relname)} RESTART WITH {next_id}"
    )


def copy_tables(source, target, source_tables):
    tables = db.metadata.sorted_tables
    names = {table: target.dialect.identifier_preparer.format_table(table) for table in tables}
    target.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
    target.exec_driver_sql(f"LOCK TABLE {', '.join(names.values())} IN SHARE ROW EXCLUSIVE MODE")
    for table in tables:
        if target.scalar(select(table.c.id).limit(1)) is not None:
            raise click.ClickException(f"El destino ya contiene datos en {table.name}. Usa una base vacía.")

    counts = {}
    for table in tables:
        if table.name not in source_tables:
            counts[table.name] = 0
            continue
        query = select(table).order_by(table.c.id)
        for rows in source.execute(query).mappings().partitions(500):
            target.execute(table.insert(), [utc_values(row) for row in rows])

        source_rows = source.execute(query).mappings()
        target_rows = target.execute(query).mappings()
        count = 0
        while source_batch := source_rows.fetchmany(500):
            if [utc_values(row) for row in source_batch] != target_rows.fetchmany(500):
                raise click.ClickException(f"La comparación de valores falló en {table.name}.")
            count += len(source_batch)
        if target_rows.fetchone() is not None:
            raise click.ClickException(f"El destino contiene filas adicionales en {table.name}.")
        reset_sequence(target, table, names[table])
        counts[table.name] = count
    return counts


@click.group()
def cli():
    """Copiar y verificar las calificaciones sin modificar la base SQLite."""


@cli.command("snapshot")
@click.argument("source", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("destination", type=click.Path(dir_okay=False, path_type=Path))
def snapshot(source, destination):
    """Guardar una copia consistente de SOURCE en un archivo nuevo DESTINATION."""
    try:
        with destination.open("xb"):
            pass
    except FileExistsError as exc:
        raise click.ClickException("La ruta de destino ya existe.") from exc

    try:
        with closing(open_readonly(source)) as original, closing(sqlite3.connect(destination)) as copy:
            original.backup(copy)
            if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise click.ClickException("La copia no superó la comprobación de integridad.")
    except BaseException:
        destination.unlink()
        raise
    click.echo("Copia SQLite creada y verificada.")


@cli.command("importar")
@click.argument("snapshot", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--aplicar", is_flag=True, help="Conservar la importación verificada en PostgreSQL.")
def import_data(snapshot, aplicar):
    """Importar una copia verificada a una base PostgreSQL ya migrada y vacía."""
    database_url = os.getenv("MIGRATION_DATABASE_URL")
    if not database_url:
        raise click.ClickException("Configura MIGRATION_DATABASE_URL para el destino explícito.")
    url = database_connection_url(database_url)
    if url.drivername != "postgresql+psycopg":
        raise click.ClickException("El destino debe ser PostgreSQL con psycopg.")

    source_engine = create_engine(
        "sqlite://", creator=lambda: open_readonly(snapshot), hide_parameters=True,
    )
    target_engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
    try:
        with source_engine.connect() as source, target_engine.connect() as target:
            source.exec_driver_sql("BEGIN")
            source_tables = validate_sqlite(source)
            transaction = target.begin()
            counts = copy_tables(source, target, source_tables)
            if aplicar:
                transaction.commit()
            else:
                transaction.rollback()
    except SQLAlchemyError as exc:
        code = getattr(getattr(exc, "orig", None), "sqlstate", None)
        detail = f" SQLSTATE: {code}." if code else ""
        raise click.ClickException(
            f"No se completó la carga. Verifica la conexión y el esquema del destino.{detail}"
        ) from None
    finally:
        source_engine.dispose()
        target_engine.dispose()

    for table, count in counts.items():
        click.echo(f"{table}: {count}")
    status = "Importación guardada" if aplicar else "Ensayo revertido"
    click.echo(f"{status}. {len(counts)} tablas y {sum(counts.values())} filas verificadas.")


if __name__ == "__main__":
    cli()
