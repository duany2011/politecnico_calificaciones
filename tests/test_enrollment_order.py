import pytest
from sqlalchemy.exc import IntegrityError
from app import db
from app.models import Enrollment, StudentProfile, Section, SchoolYear, Grade, User


def test_order_unique_per_section_and_nullable(app):
    with app.app_context():
        year = SchoolYear(name="2030-2031")
        grade = Grade(name="3ro")
        db.session.add_all([year, grade])
        db.session.flush()
        section = Section(name="A", year_id=year.id, grade_id=grade.id)
        db.session.add(section)
        db.session.flush()
        users = [User(username=f"p{i}", email=f"p{i}@example.test", full_name=f"Prueba {i}", role="student", password_hash="x") for i in range(3)]
        db.session.add_all(users)
        db.session.flush()
        students = [StudentProfile(user_id=u.id, code=f"TEST-{i}") for i,u in enumerate(users)]
        db.session.add_all(students)
        db.session.flush()
        db.session.add_all([
            Enrollment(student_id=students[0].id, section_id=section.id, numero_orden=1),
            Enrollment(student_id=students[1].id, section_id=section.id, numero_orden=None),
        ])
        db.session.commit()
        db.session.add(Enrollment(student_id=students[2].id, section_id=section.id, numero_orden=1))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_migration_command_idempotent(app):
    with app.app_context():
        if db.engine.dialect.name != "sqlite":
            pytest.skip("Comando exclusivo de SQLite.")
    runner = app.test_cli_runner()
    result = runner.invoke(args=["migrate-enrollment-order"])
    assert result.exit_code == 0, result.output
    result = runner.invoke(args=["migrate-enrollment-order"])
    assert result.exit_code == 0, result.output
