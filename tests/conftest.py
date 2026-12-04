import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool
from werkzeug.security import generate_password_hash

from app import create_app, db
from app.config import database_connection_url
from app.models import User


@pytest.fixture
def database_url(tmp_path):
    postgres = os.getenv("PLINIO_TEST_DATABASE_URL")
    if not postgres:
        yield f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
        return

    url = database_connection_url(postgres)
    if url.drivername != "postgresql+psycopg":
        raise ValueError("PLINIO_TEST_DATABASE_URL debe apuntar a PostgreSQL.")
    schema = f"test_{uuid4().hex}"
    engine = create_engine(url, poolclass=NullPool)
    with engine.begin() as connection:
        connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
    try:
        yield url.update_query_dict({"options": f"-csearch_path={schema}"})
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        engine.dispose()


@pytest.fixture
def app(tmp_path, database_url):
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "testing-only-secret-do-not-use-in-production",
        "SQLALCHEMY_DATABASE_URI": database_url,
        "WTF_CSRF_ENABLED": True,
    })
    app.instance_path = str(tmp_path)
    with app.app_context():
        db.create_all()
        db.session.add(User(username="admin", email="admin@example.test",
                            full_name="Administrador de prueba", role="admin",
                            password_hash=generate_password_hash("Prueba12345!", method="scrypt")))
        db.session.add(User(username="student", email="student@example.test",
                            full_name="Estudiante de prueba", role="student",
                            password_hash=generate_password_hash("Prueba12345!", method="scrypt")))
        db.session.commit()
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client()
