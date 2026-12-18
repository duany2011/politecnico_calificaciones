from pathlib import Path

from app import create_app, db


def test_hosted_supabase_ca_resolves_from_project_root(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PLINIO_HOSTED", "1")
    app = create_app({
        "SECRET_KEY": "testing-only-secret-do-not-use-in-production",
        "SQLALCHEMY_DATABASE_URI": (
            "postgresql://postgres@localhost/postgres"
            "?sslmode=verify-full&sslrootcert=app/data/prod-ca-2021.crt"
        ),
    })
    with app.app_context():
        ca = Path(db.engine.url.query["sslrootcert"])
        assert ca == Path(__file__).resolve().parents[1] / "app" / "data" / "prod-ca-2021.crt"
        assert ca.is_file()
        assert db.engine.url.query["sslmode"] == "verify-full"
