import os
from datetime import timedelta
from pathlib import Path

from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool


def database_connection_url(value):
    url = make_url(value)
    if url.drivername in {"postgres", "postgresql"}:
        return url.set(drivername="postgresql+psycopg")
    return url


def configure(app, test_config):
    hosted = os.getenv("PLINIO_HOSTED") == "1" or (
        os.getenv("VERCEL") == "1" and os.getenv("VERCEL_ENV") != "development"
    )
    app.config.update(
        SECRET_KEY=os.getenv("SECRET_KEY", ""),
        SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=hosted or os.getenv("SESSION_COOKIE_SECURE") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=2),
        WTF_CSRF_TIME_LIMIT=3600,
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        PHOTO_STORAGE="blob" if hosted else "local",
    )
    if test_config:
        app.config.update(test_config)

    secret = app.config["SECRET_KEY"]
    if len(secret) < 32 or secret == "REEMPLAZAR_CON_CLAVE_ALEATORIA":
        raise RuntimeError("Configura SECRET_KEY con al menos 32 caracteres aleatorios.")

    database_url = app.config["SQLALCHEMY_DATABASE_URI"]
    if not database_url:
        if hosted:
            raise RuntimeError("Configura DATABASE_URL para este despliegue.")
        instance = Path(app.instance_path)
        instance.mkdir(parents=True, exist_ok=True)
        database_url = f"sqlite:///{(instance / 'calificaciones.db').as_posix()}"

    url = database_connection_url(database_url)
    if hosted:
        if url.drivername != "postgresql+psycopg":
            raise RuntimeError("El despliegue requiere PostgreSQL con psycopg.")
        if url.query.get("sslmode") not in {"require", "verify-ca", "verify-full"}:
            raise RuntimeError("Configura TLS para la conexión a PostgreSQL con sslmode.")
        root_certificate = url.query.get("sslrootcert")
        if isinstance(root_certificate, str) and root_certificate not in {"", "system"}:
            certificate_path = Path(root_certificate)
            if not certificate_path.is_absolute():
                project_root = Path(__file__).resolve().parent.parent
                url = url.update_query_dict({"sslrootcert": str(project_root / certificate_path)})
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
            "poolclass": NullPool,
            "connect_args": {"prepare_threshold": None},
            "hide_parameters": True,
        }
    app.config["SQLALCHEMY_DATABASE_URI"] = url
