from functools import wraps
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from flask_wtf import FlaskForm
from wtforms import StringField, SelectField, IntegerField, SubmitField
from wtforms.validators import DataRequired, Length, NumberRange, Optional
from sqlalchemy.exc import IntegrityError
from app import db
from app.models import ADMINISTRATIVE_ROLES, READ_ONLY_ROLES
from app.models import (User, SchoolYear, Grade, Section, Course, StudentProfile,
                        TeacherProfile, Enrollment, TeachingAssignment, SchoolYearDirector, SectionHomeroomTeacher)

academic_bp = Blueprint("academic", __name__, url_prefix="/academic")

def managers_only(fn):
    @wraps(fn)
    @login_required
    def wrapped(*args, **kwargs):
        if current_user.role not in ADMINISTRATIVE_ROLES:
            allowed_view = (
                current_user.role in READ_ONLY_ROLES
                and request.method in ("GET", "HEAD")
                and fn.__name__ in ("index", "records", "edit", "report_signatures")
            )
            if not allowed_view:
                abort(403)
        return fn(*args, **kwargs)
    return wrapped

class DirectorSignatoryForm(FlaskForm):
    year_id = SelectField("Año escolar", coerce=int, validators=[DataRequired()])
    director_name = StringField("Nombre completo del director/a",
                                validators=[DataRequired(), Length(min=3, max=160)])
    submit = SubmitField("Guardar director/a")


class HomeroomSignatoryForm(FlaskForm):
    section_id = SelectField("Grado y sección", coerce=int, validators=[DataRequired()])
    teacher_id = SelectField("Maestro/a encargado/a", coerce=int)
    submit = SubmitField("Guardar maestro/a encargado/a")


class YearForm(FlaskForm):
    name = StringField("Año escolar (ej. 2026-2027)", validators=[DataRequired(), Length(max=20)])
    submit = SubmitField("Guardar")

class GradeForm(FlaskForm):
    name = StringField("Grado", validators=[DataRequired(), Length(max=60)])
    submit = SubmitField("Guardar")

class SectionForm(FlaskForm):
    name = StringField("Sección", validators=[DataRequired(), Length(max=60)])
    year_id = SelectField("Año escolar", coerce=int, validators=[DataRequired()])
    grade_id = SelectField("Grado", coerce=int, validators=[DataRequired()])
    submit = SubmitField("Guardar")

class CourseForm(FlaskForm):
    name = StringField("Nombre", validators=[DataRequired(), Length(max=150)])
    code = StringField("Código", validators=[DataRequired(), Length(max=30)])
    kind = SelectField("Tipo", choices=[("academic", "Asignatura académica"), ("technical", "Módulo técnico")])
    submit = SubmitField("Guardar")

class ProfileForm(FlaskForm):
    user_id = SelectField("Cuenta", coerce=int, validators=[DataRequired()])
    code = StringField("Código o matrícula", validators=[DataRequired(), Length(max=40)])
    submit = SubmitField("Guardar")

class EnrollmentForm(FlaskForm):
    student_id = SelectField("Estudiante", coerce=int, validators=[DataRequired()])
    section_id = SelectField("Sección", coerce=int, validators=[DataRequired()])
    numero_orden = IntegerField("Número de orden (manual)", validators=[Optional(), NumberRange(min=1)])
    submit = SubmitField("Matricular")

class PromotionForm(FlaskForm):
    source_section_id = SelectField("Sección de origen", coerce=int, validators=[DataRequired()])
    target_section_id = SelectField("Sección de destino (otro año)", coerce=int, validators=[DataRequired()])
    submit = SubmitField("Promover estudiantes")

class AssignmentForm(FlaskForm):
    teacher_id = SelectField("Docente", coerce=int, validators=[DataRequired()])
    section_id = SelectField("Sección", coerce=int, validators=[DataRequired()])
    course_id = SelectField("Asignatura o módulo", coerce=int, validators=[DataRequired()])
    submit = SubmitField("Asignar")

MODELS = {
    "years": (SchoolYear, YearForm, "Años escolares", ["name"]),
    "grades": (Grade, GradeForm, "Grados", ["name"]),
    "sections": (Section, SectionForm, "Secciones", ["name", "year_id", "grade_id"]),
    "courses": (Course, CourseForm, "Asignaturas y módulos", ["name", "code", "kind"]),
    "students": (StudentProfile, ProfileForm, "Estudiantes", ["user_id", "code"]),
    "teachers": (TeacherProfile, ProfileForm, "Docentes", ["user_id", "code"]),
    "enrollments": (Enrollment, EnrollmentForm, "Matrículas", ["student_id", "section_id", "numero_orden"]),
    "assignments": (TeachingAssignment, AssignmentForm, "Asignaciones docentes", ["teacher_id", "section_id", "course_id"]),
}

def setup_choices(form, key):
    if key == "sections":
        form.year_id.choices = [(x.id, x.name) for x in db.session.query(SchoolYear).order_by(SchoolYear.name).all()]
        form.grade_id.choices = [(x.id, x.name) for x in db.session.query(Grade).order_by(Grade.name).all()]
    if key in ("students", "teachers"):
        role = "student" if key == "students" else "teacher"
        form.user_id.choices = [(x.id, x.full_name) for x in db.session.query(User).filter_by(role=role, enabled=True).order_by(User.full_name).all()]
    if key in ("enrollments", "assignments"):
        form.section_id.choices = [(x.id, x.display_name) for x in db.session.query(Section).order_by(Section.id.desc()).all()]
    if key == "enrollments":
        form.student_id.choices = [(x.id, x.user.full_name) for x in db.session.query(StudentProfile).all()]
    if key == "assignments":
        form.teacher_id.choices = [(x.id, x.user.full_name) for x in db.session.query(TeacherProfile).all()]
        form.course_id.choices = [(x.id, x.name) for x in db.session.query(Course).all()]

@academic_bp.route("/")
@managers_only
def index():
    return render_template("academic/index.html", sections=MODELS)

@academic_bp.route("/<key>", methods=["GET", "POST"])
@managers_only
def records(key):
    if key not in MODELS:
        abort(404)
    if key in ("students", "teachers"):
        return redirect(url_for("people.new_person" if request.method == "POST" else "people.list_people", kind=key), code=307 if request.method == "POST" else 302)
    model, form_type, heading, fields = MODELS[key]
    form = form_type()
    setup_choices(form, key)
    # Conservar la última sección al volver al formulario después de matricular.
    if key == "enrollments" and request.method == "GET":
        previous_section_id = request.args.get("section_id", type=int)
        if previous_section_id in {sid for sid, _label in form.section_id.choices}:
            form.section_id.data = previous_section_id
    if form.validate_on_submit():
        item = model(**{field: getattr(form, field).data.strip() if isinstance(getattr(form, field).data, str) else getattr(form, field).data for field in fields})
        if key == "enrollments":
            section = db.session.get(Section, item.section_id)
            if section and db.session.query(Enrollment).join(Section).filter(Enrollment.student_id == item.student_id, Section.year_id == section.year_id).first():
                form.student_id.errors.append("El estudiante ya tiene matrícula en este año escolar.")
            elif item.numero_orden is not None and db.session.query(Enrollment).filter_by(
                section_id=item.section_id, numero_orden=item.numero_orden
            ).first():
                form.numero_orden.errors.append("Este número de orden ya está asignado en la sección.")
            else:
                db.session.add(item)
        else:
            db.session.add(item)
        if not any(getattr(form, f).errors for f in fields):
            try:
                db.session.commit()
                flash("Registro creado correctamente.", "success")
                if key == "enrollments":
                    return redirect(url_for("academic.records", key=key, section_id=item.section_id))
                return redirect(url_for("academic.records", key=key))
            except IntegrityError:
                db.session.rollback()
                flash("Registro duplicado o referencia no válida.", "danger")
    rows = db.session.query(model).order_by(model.id.desc()).limit(500).all()
    return render_template("academic/records.html", key=key, heading=heading, form=form, rows=rows, fields=fields)

@academic_bp.route("/<key>/<int:record_id>/edit", methods=["GET", "POST"])
@managers_only
def edit(key, record_id):
    if key not in MODELS:
        abort(404)
    if key in ("students", "teachers"):
        return redirect(url_for("people.edit_person", kind=key, record_id=record_id), code=307 if request.method == "POST" else 302)
    model, form_type, heading, fields = MODELS[key]
    item = db.get_or_404(model, record_id)
    form = form_type(obj=item)
    setup_choices(form, key)
    if form.validate_on_submit():
        if key == "enrollments":
            target = db.session.get(Section, form.section_id.data)
            conflict = db.session.query(Enrollment).join(Section).filter(
                Enrollment.student_id == form.student_id.data,
                Enrollment.id != item.id,
                Section.year_id == target.year_id
            ).first() if target else True
            if conflict:
                form.section_id.errors.append("El estudiante ya está matriculado en ese año escolar.")
        if key == "enrollments" and form.numero_orden.data is not None:
            duplicate_order = db.session.query(Enrollment).filter(
                Enrollment.section_id == form.section_id.data,
                Enrollment.numero_orden == form.numero_orden.data,
                Enrollment.id != item.id
            ).first()
            if duplicate_order:
                form.numero_orden.errors.append("Este número de orden ya está asignado en la sección.")
        if key == "assignments":
            conflict = db.session.query(TeachingAssignment).filter(
                TeachingAssignment.id != item.id,
                TeachingAssignment.teacher_id == form.teacher_id.data,
                TeachingAssignment.section_id == form.section_id.data,
                TeachingAssignment.course_id == form.course_id.data
            ).first()
            if conflict:
                form.course_id.errors.append("Esta asignación docente ya existe.")
        if any(field.errors for field in form):
            return render_template("academic/edit.html", form=form, heading=heading), 400
        for field in fields:
            value = getattr(form, field).data
            setattr(item, field, value.strip() if isinstance(value, str) else value)
        try:
            db.session.commit()
            flash("Registro actualizado.", "success")
            return redirect(url_for("academic.records", key=key))
        except IntegrityError:
            db.session.rollback()
            flash("No se pudo guardar: dato duplicado o inválido.", "danger")
    return render_template("academic/edit.html", form=form, heading=heading)

@academic_bp.route("/report-signatures", methods=["GET", "POST"])
@managers_only
def report_signatures():
    """Configura firmas por año y sección, sin alterar tablas antiguas."""
    years = db.session.query(SchoolYear).order_by(SchoolYear.name.desc()).all()
    sections = db.session.query(Section).order_by(
        Section.year_id.desc(), Section.grade_id, Section.name).all()
    teachers = (db.session.query(TeacherProfile)
                .join(User, TeacherProfile.user_id == User.id)
                .filter(User.enabled.is_(True))
                .order_by(User.full_name).all())

    director_form = DirectorSignatoryForm(prefix="director")
    homeroom_form = HomeroomSignatoryForm(prefix="homeroom")
    director_form.year_id.choices = [(year.id, year.name) for year in years]
    homeroom_form.section_id.choices = [(section.id, section.display_name) for section in sections]
    homeroom_form.teacher_id.choices = [(0, "— Sin maestro/a asignado/a —")] + [
        (teacher.id, teacher.user.full_name) for teacher in teachers
    ]

    if request.method == "POST" and request.form.get("signatory_type") == "director":
        if director_form.validate_on_submit():
            year_id = director_form.year_id.data
            signatory = db.session.query(SchoolYearDirector).filter_by(year_id=year_id).first()
            if signatory is None:
                signatory = SchoolYearDirector(year_id=year_id)
                db.session.add(signatory)
            signatory.name = director_form.director_name.data.strip()
            try:
                db.session.commit()
                flash("Director/a guardado para el año escolar seleccionado.", "success")
                return redirect(url_for("academic.report_signatures"))
            except IntegrityError:
                db.session.rollback()
                flash("No se pudo guardar el director/a.", "danger")

    elif request.method == "POST" and request.form.get("signatory_type") == "homeroom":
        if homeroom_form.validate_on_submit():
            section_id = homeroom_form.section_id.data
            teacher_id = homeroom_form.teacher_id.data
            signatory = db.session.query(SectionHomeroomTeacher).filter_by(
                section_id=section_id).first()
            if teacher_id == 0:
                if signatory is not None:
                    db.session.delete(signatory)
            else:
                teacher = db.session.get(TeacherProfile, teacher_id)
                if teacher is None or not teacher.user.enabled:
                    homeroom_form.teacher_id.errors.append("Selecciona un docente activo.")
                else:
                    if signatory is None:
                        signatory = SectionHomeroomTeacher(section_id=section_id)
                        db.session.add(signatory)
                    signatory.teacher_id = teacher.id
                    # Se guarda el nombre de este año, incluso si luego cambia el perfil del docente.
                    signatory.teacher_name = teacher.user.full_name.strip()
            if not homeroom_form.teacher_id.errors:
                try:
                    db.session.commit()
                    flash("Maestro/a encargado/a actualizado para la sección.", "success")
                    return redirect(url_for("academic.report_signatures"))
                except IntegrityError:
                    db.session.rollback()
                    flash("No se pudo guardar el maestro/a encargado/a.", "danger")

    director_configs = {row.year_id: row.name for row in db.session.query(SchoolYearDirector).all()}
    homeroom_configs = {row.section_id: row.teacher_name
                        for row in db.session.query(SectionHomeroomTeacher).all()}
    return render_template(
        "academic/report_signatures.html",
        director_form=director_form, homeroom_form=homeroom_form,
        years=years, sections=sections,
        director_configs=director_configs, homeroom_configs=homeroom_configs,
    )


@academic_bp.route("/promotions", methods=["GET", "POST"])
@managers_only
def promotions():
    """Promoción transaccional: conserva intactas las matrículas anteriores."""
    form = PromotionForm()
    sections = db.session.query(Section).order_by(Section.id.desc()).all()
    choices = [(section.id, section.display_name) for section in sections]
    form.source_section_id.choices = choices
    form.target_section_id.choices = choices
    if form.validate_on_submit():
        source = db.session.get(Section, form.source_section_id.data)
        target = db.session.get(Section, form.target_section_id.data)
        if not source or not target or source.year_id == target.year_id:
            form.target_section_id.errors.append("Selecciona una sección de otro año escolar.")
        else:
            source_ids = [e.student_id for e in db.session.query(Enrollment).filter_by(section_id=source.id).all()]
            existing = set(row[0] for row in db.session.query(Enrollment.student_id).join(Section).filter(
                Section.year_id == target.year_id, Enrollment.student_id.in_(source_ids)
            ).all()) if source_ids else set()
            if existing:
                form.target_section_id.errors.append(
                    f"Hay {len(existing)} estudiante(s) con matrícula en el año de destino. No se cambió nada."
                )
            elif not source_ids:
                form.source_section_id.errors.append("La sección de origen no tiene estudiantes.")
            else:
                try:
                    db.session.add_all([Enrollment(student_id=sid, section_id=target.id, numero_orden=None) for sid in source_ids])
                    db.session.commit()
                    flash(f"Se promovieron {len(source_ids)} estudiantes; el historial anterior se conserva.", "success")
                    return redirect(url_for("academic.records", key="enrollments"))
                except IntegrityError:
                    db.session.rollback()
                    flash("No se pudo completar la promoción. No se modificaron matrículas.", "danger")
    return render_template("academic/promotions.html", form=form)
