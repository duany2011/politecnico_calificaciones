"""Portal de consulta: la cuenta de estudiante solo ve sus propias matrículas."""
from flask import Blueprint, abort, render_template
from flask_login import current_user, login_required
from app import db
from app.models import (
    StudentProfile, Enrollment, TeachingAssignment, OfficialGrade,
    GradeEntry, EvaluationComponent, TechnicalRA, TechnicalRAMark,
)
from app.grading import official_calculate, ra_visible, technical_total

student_bp = Blueprint("student_portal", __name__, url_prefix="/student")


def build_grades_for_profile(profile):
    """Construye la consulta de notas para una ficha YA autorizada por la ruta.

    No realiza selección de estudiantes desde parámetros del navegador.
    """
    courses_by_year = []
    if profile is not None:
        enrollments = (db.session.query(Enrollment)
                       .filter_by(student_id=profile.id)
                       .join(Enrollment.section)
                       .order_by(Enrollment.id.desc()).all())
        for enrollment in enrollments:
            assignments = (db.session.query(TeachingAssignment)
                           .filter_by(section_id=enrollment.section_id)
                           .order_by(TeachingAssignment.course_id,
                                     TeachingAssignment.id).all())
            course_rows = []
            for assignment in assignments:
                if assignment.course.kind == "academic":
                    rows = (db.session.query(OfficialGrade)
                            .filter_by(enrollment_id=enrollment.id,
                                       assignment_id=assignment.id).all())
                    values = {(r.group_number, r.period_number, r.kind): r.score
                              for r in rows}
                    summary = official_calculate(values)
                    legacy = (db.session.query(GradeEntry)
                              .filter_by(enrollment_id=enrollment.id,
                                         assignment_id=assignment.id).all())
                    legacy_rows = sorted(
                        [(row.component.name, row.score) for row in legacy],
                        key=lambda item: item[0])
                    course_rows.append({
                        "type": "academic",
                        "name": assignment.course.name,
                        "groups": [
                            {"number": group,
                             "periods": [
                                 {"period": period,
                                  "grade": values.get((group, period, "P")),
                                  "recovery": values.get((group, period, "RP"))}
                                 for period in range(1, 5)]}
                            for group in range(1, 5)],
                        "averages": summary["pcs"],
                        "final": summary["cf"],
                        "status": summary["status"],
                        "legacy": legacy_rows,
                    })
                elif assignment.course.kind == "technical":
                    ras = (db.session.query(TechnicalRA)
                           .filter_by(assignment_id=assignment.id)
                           .order_by(TechnicalRA.number).all())
                    ra_ids = [ra.id for ra in ras]
                    marks = (db.session.query(TechnicalRAMark)
                             .filter_by(enrollment_id=enrollment.id)
                             .filter(TechnicalRAMark.ra_id.in_(ra_ids)).all()
                             if ra_ids else [])
                    by_ra = {ra.id: [mark for mark in marks if mark.ra_id == ra.id]
                             for ra in ras}
                    total, complete, status = technical_total(ras, by_ra)
                    course_rows.append({
                        "type": "technical",
                        "name": assignment.course.name,
                        "ras": [{"number": ra.number, "maximum": ra.maximum,
                                 "result": ra_visible(ra, by_ra[ra.id])}
                                for ra in ras],
                        "total": total,
                        "complete": complete,
                        "status": status,
                    })
            courses_by_year.append({
                "enrollment": enrollment,
                "academics": [row for row in course_rows if row["type"] == "academic"],
                "technical": [row for row in course_rows if row["type"] == "technical"],
            })
    return courses_by_year


@student_bp.route("/mis-calificaciones")
@login_required
def my_grades():
    if current_user.role != "student":
        abort(403)

    # La cuenta del estudiante nunca recibe identificadores externos para la búsqueda.
    profile = db.session.query(StudentProfile).filter_by(user_id=current_user.id).first()
    return render_template("student/my_grades.html",
                           profile=profile, years=build_grades_for_profile(profile))
