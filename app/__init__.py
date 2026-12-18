from pathlib import Path

import click
from dotenv import load_dotenv
from flask import Flask, request, abort
from flask_login import LoginManager, current_user
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import inspect
from werkzeug.security import generate_password_hash

from app.config import configure

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()


def create_app(test_config=None):
    load_dotenv()
    app = Flask(
        __name__,
        instance_relative_config=True,
        static_folder=Path(__file__).resolve().parent.parent / "public" / "static",
        static_url_path="/static",
    )
    configure(app, test_config)
    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Inicia sesión para continuar."

    from app.models import ADMINISTRATIVE_ROLES, User, READ_ONLY_ROLES
    from app.auth import auth_bp
    from app.main import main_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    from app.admin import admin_bp
    app.register_blueprint(admin_bp)
    from app.academic import academic_bp
    app.register_blueprint(academic_bp)
    from app.people import people_bp
    app.register_blueprint(people_bp)
    from app.grading import grading_bp
    app.register_blueprint(grading_bp)
    from app.final_reports import final_reports_bp
    app.register_blueprint(final_reports_bp)
    from app.actas import actas_bp
    app.register_blueprint(actas_bp)
    from app.student_portal import student_bp
    app.register_blueprint(student_bp)
    from app.guardians import guardian_bp
    app.register_blueprint(guardian_bp)
    from app.audit import audit_bp
    app.register_blueprint(audit_bp)
    from app import audit_tracking  # Registrar auditoría de modificaciones futuras.
    from app.pwa import pwa_bp
    app.register_blueprint(pwa_bp)


    @app.after_request
    def no_guardar_datos_privados(response):
        # No guardar HTML, respuestas JSON ni archivos de usuarios en cachés del móvil.
        # Los recursos públicos en /static/ sí se pueden guardar (según lista del SW).
        if not request.path.startswith("/static/") and request.endpoint not in (
            "pwa.service_worker", "pwa.manifest"
        ):
            response.headers["Cache-Control"] = "private, no-store, max-age=0"
            response.headers["Pragma"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @login_manager.user_loader
    def load_user(user_id):
        try:
            user = db.session.get(User, int(user_id))
            return user if user and user.is_active else None
        except (TypeError, ValueError):
            return None


    # ROL_CONSULTA_V1: bloquear operaciones de escritura en el servidor.
    @app.before_request
    def readonly_write_guard():
        if current_user.is_authenticated and current_user.role in READ_ONLY_ROLES:
            # Es necesario permitir que estos usuarios cierren sesión.
            if request.method not in ("GET", "HEAD", "OPTIONS") and request.endpoint != "auth.logout":
                abort(403)

    # TUTORES: solo las rutas expresamente autorizadas; el resto se deniega.
    # Este control independiente evita heredar los permisos globales de consulta.
    @app.before_request
    def guardian_access_guard():
        if current_user.is_authenticated and current_user.role == "guardian":
            if request.endpoint == "auth.logout" and request.method == "POST":
                return
            allowed = {
                "main.index", "main.dashboard", "auth.login", "static",
                "guardian.index", "guardian.grades",
                "pwa.instalar", "pwa.manifest", "pwa.service_worker",
            }
            if request.method not in ("GET", "HEAD", "OPTIONS") or request.endpoint not in allowed:
                abort(403)

    # Visibilidad del enlace de boletines: permiso independiente del registro de notas.
    @app.context_processor
    def expose_teacher_bulletin_permission():
        if current_user.is_authenticated and current_user.role == "teacher":
            from app.grading import teacher_official_section_ids
            return {"teacher_has_official_section": bool(teacher_official_section_ids())}
        return {"teacher_has_official_section": False}

    @app.context_processor
    def expose_role_modes():
        role = current_user.role if current_user.is_authenticated else None
        return {
            "readonly_mode": role in READ_ONLY_ROLES,
            "administrative_view": role in ADMINISTRATIVE_ROLES,
        }

    @app.cli.command("init-audit-log")
    def init_audit_log():
        """Crear solamente la tabla nueva de bitácora, sin tocar tablas existentes."""
        from app.models import ChangeLog
        with app.app_context():
            ChangeLog.__table__.create(bind=db.engine, checkfirst=True)
        click.echo("Tabla de bitácora verificada/creada. No se han borrado datos.")

    @app.cli.command("init-guardian-links")
    def init_guardian_links():
        """Crear únicamente la tabla de autorización familiar, sin modificar notas."""
        from app.models import GuardianStudentLink
        with app.app_context():
            existing = set(inspect(db.engine).get_table_names())
            required = {"users", "student_profiles"}
            if not required.issubset(existing):
                raise click.ClickException(
                    "Primero deben existir users y student_profiles en la base de datos."
                )
            GuardianStudentLink.__table__.create(bind=db.engine, checkfirst=True)
        click.echo("Tabla guardian_student_links verificada/creada. Datos existentes conservados.")

    @app.cli.command("init-db")
    def init_db():
        """Crear tablas faltantes sin borrar registros existentes."""
        with app.app_context():
            db.create_all()
        click.echo("Tablas verificadas/creadas. No se han borrado datos.")

    @app.cli.command("migrate-enrollment-order")
    def migrate_enrollment_order():
        """Añadir número de orden a matrículas SQLite existentes sin borrar registros."""
        from sqlalchemy import text
        with app.app_context():
            if db.engine.dialect.name != "sqlite":
                raise click.ClickException("Esta migración está diseñada para SQLite.")
            inspector = inspect(db.engine)
            if "enrollments" not in inspector.get_table_names():
                raise click.ClickException("No existe la tabla enrollments. Revisa la base de datos.")
            columns = {c["name"] for c in inspector.get_columns("enrollments")}
            with db.engine.begin() as connection:
                if "numero_orden" not in columns:
                    connection.execute(text("ALTER TABLE enrollments ADD COLUMN numero_orden INTEGER"))
                connection.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_enrollment_section_order "
                    "ON enrollments (section_id, numero_orden)"
                ))
            click.echo("Campo numero_orden verificado. Matrículas existentes conservadas.")

    @app.cli.command("create-admin")
    @click.option("--username", prompt="Usuario administrador")
    @click.option("--name", prompt="Nombre completo")
    @click.option("--email", prompt="Correo electrónico")
    @click.password_option("--password", confirmation_prompt=True)
    def create_admin(username, name, email, password):
        """Crear primer administrador sin credenciales incrustadas."""
        from app.models import User
        from sqlalchemy import func
        username = username.strip()
        email = email.strip().lower()
        name = name.strip()
        if not username or not name or "@" not in email or len(password) < 8:
            raise click.ClickException("Datos inválidos: contraseña mínimo 8 caracteres.")
        with app.app_context():
            if not inspect(db.engine).has_table("users"):
                raise click.ClickException("Ejecuta primero: flask --app run.py init-db")
            if User.query.filter((func.lower(User.username) == username.lower()) |
                                 (func.lower(User.email) == email)).first():
                raise click.ClickException("Ya existe ese usuario o correo.")
            user = User(username=username, full_name=name, email=email, role="admin",
                        password_hash=generate_password_hash(password, method="scrypt"))
            db.session.add(user)
            db.session.commit()
        click.echo("Administrador creado correctamente. No se muestra la contraseña.")

    return app
