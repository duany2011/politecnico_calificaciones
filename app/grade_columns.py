"""Permisos de edición de las columnas académicas por año escolar."""

import re
import unicodedata

from sqlalchemy import select

from app import db
from app.models import GradeColumnLock, SchoolYear


GRADE_COLUMNS = {
    code: label
    for period in range(1, 5)
    for code, label in (
        (f"P{period}", f"P{period} · Período {period}"),
        (f"RP{period}", f"RP{period} · Recuperación P{period}"),
    )
}
GRADE_COLUMNS.update(CEC="Completiva", CEX="Extraordinaria", ESP="Especial")


def grade_column_code(period, kind):
    return f"{kind}{period}" if period else kind


def legacy_column_code(name):
    """Identificar períodos de la hoja anterior sin adivinar por su posición."""
    name = unicodedata.normalize("NFKD", name.casefold())
    name = re.sub(r"[^a-z0-9]", "", name)
    period = re.fullmatch(r"(p|periodo|rp|recuperacion(?:pedagogica)?p?)([1-4])", name)
    if period:
        prefix, number = period.groups()
        return f"{'P' if prefix in ('p', 'periodo') else 'RP'}{number}"
    finals = {"completiva": "CEC", "extraordinaria": "CEX", "especial": "ESP",
              "evaluacionespecial": "ESP", "cec": "CEC", "cex": "CEX", "esp": "ESP"}
    return finals.get(name)


def synchronize_grade_changes(year_id, *, policy_update=False):
    # El guardado de notas y el cambio de permisos deben observar un orden común,
    # incluso al bloquear la primera columna del año.
    connection = db.session.connection()
    if connection.dialect.name == "sqlite":
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    else:
        db.session.execute(
            select(SchoolYear.id).where(SchoolYear.id == year_id)
            .with_for_update(read=not policy_update)
        ).scalar_one()


def locked_grade_columns(year_id):
    return {
        row.column_code: row
        for row in db.session.scalars(select(GradeColumnLock).filter_by(year_id=year_id))
    }
