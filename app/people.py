
from datetime import date
from uuid import uuid4
from io import BytesIO
from PIL import Image, UnidentifiedImageError
from functools import wraps

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for, current_app, send_file
from flask_login import current_user, login_required
from flask_wtf import FlaskForm
from flask_wtf.file import FileField
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash
from wtforms import DateField, PasswordField, SelectField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Email, Length, Optional

from app import db
from app.models import READ_ONLY_ROLES
from app.models import PersonDetails, StudentProfile, TeacherProfile, User, Enrollment, TeachingAssignment, Section, Grade, SchoolYear, Course
from app.photo_storage import PhotoStorageError, read_photo, store_photo

people_bp = Blueprint("people", __name__, url_prefix="/people")

def admin_only(fn):
    @wraps(fn)
    @login_required
    def wrapped(*args, **kwargs):
        if current_user.role not in ("admin", "director", "academic_secretary"):
            allowed_view = (
                current_user.role in READ_ONLY_ROLES
                and request.method in ("GET", "HEAD")
                and fn.__name__ in ("list_people", "edit_person", "photo")
            )
            if not allowed_view:
                abort(403)
        return fn(*args, **kwargs)
    return wrapped

class PersonForm(FlaskForm):
    existing_user_id = SelectField("Cuenta existente (opcional)", coerce=int, choices=[(0, "Crear cuenta nueva")])
    full_name = StringField("Nombre completo", validators=[DataRequired(), Length(max=160)])
    code = StringField("Código / matrícula", validators=[DataRequired(), Length(max=40)])
    document = StringField("Documento (opcional)", validators=[Optional(), Length(max=50)])
    birth_date = DateField("Fecha de nacimiento", validators=[Optional()])
    nationality = StringField("Nacionalidad", validators=[Optional(), Length(max=80)])
    address = StringField("Dirección", validators=[Optional(), Length(max=250)])
    phone = StringField("Teléfono", validators=[Optional(), Length(max=40)])
    email = StringField("Correo electrónico", validators=[DataRequired(), Email(), Length(max=254)])
    occupation = StringField("Ocupación", validators=[Optional(), Length(max=120)])
    notes = TextAreaField("Observaciones", validators=[Optional()])
    specialty = StringField("Especialidad", validators=[Optional(), Length(max=120)])
    qualification = StringField("Título académico", validators=[Optional(), Length(max=120)])
    hire_date = DateField("Fecha de ingreso laboral", validators=[Optional()])
    entry_date = DateField("Fecha de ingreso escolar", validators=[Optional()])
    guardian1_name = StringField("Tutor 1: nombre", validators=[Optional(), Length(max=160)])
    guardian1_relationship = StringField("Tutor 1: parentesco", validators=[Optional(), Length(max=80)])
    guardian1_phone = StringField("Tutor 1: teléfono", validators=[Optional(), Length(max=40)])
    guardian2_name = StringField("Tutor 2: nombre", validators=[Optional(), Length(max=160)])
    guardian2_relationship = StringField("Tutor 2: parentesco", validators=[Optional(), Length(max=80)])
    guardian2_phone = StringField("Tutor 2: teléfono", validators=[Optional(), Length(max=40)])
    username = StringField("Nombre de usuario", validators=[Optional(), Length(max=80)])
    password = PasswordField("Contraseña inicial (mínimo 8 caracteres)", validators=[Optional()])
    photo = FileField("Fotografía JPG, PNG o WebP (máximo 2 MB)")
    submit = SubmitField("Guardar ficha")

DETAIL_FIELDS = (
    "document", "birth_date", "nationality", "address", "phone", "occupation",
    "notes", "specialty", "qualification", "hire_date", "entry_date",
    "guardian1_name", "guardian1_relationship", "guardian1_phone",
    "guardian2_name", "guardian2_relationship", "guardian2_phone"
)

def profile_model(kind):
    if kind == "students":
        return StudentProfile, "student", "Estudiantes"
    if kind == "teachers":
        return TeacherProfile, "teacher", "Docentes"
    abort(404)

def choices_for(form, role, current_id=None):
    model = StudentProfile if role == "student" else TeacherProfile
    assigned = db.session.query(model.user_id).subquery()
    users = db.session.query(User).filter(User.role == role, User.enabled.is_(True),
                 ~User.id.in_(db.session.query(assigned.c.user_id))).order_by(User.full_name).all()
    form.existing_user_id.choices = [(0, "Crear cuenta nueva")] + [(u.id, f"{u.full_name} ({u.username})") for u in users]

def save_photo(details, form):
    uploaded = form.photo.data
    if not uploaded or not getattr(uploaded, "filename", ""):
        return True
    content = uploaded.read(2 * 1024 * 1024 + 1)
    if len(content) > 2 * 1024 * 1024:
        form.photo.errors.append("La fotografía supera 2 MB.")
        return False
    try:
        im = Image.open(BytesIO(content))
        im.verify()
        im = Image.open(BytesIO(content))
        if im.format not in ("JPEG", "PNG", "WEBP") or im.width * im.height > 20_000_000:
            raise ValueError()
        im.thumbnail((600, 600))
        im = im.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        form.photo.errors.append("Imagen inválida. Utiliza JPG, PNG o WebP.")
        return False
    filename = uuid4().hex + ".jpg"
    content = BytesIO()
    im.save(content, "JPEG", quality=85)
    try:
        store_photo(filename, content.getvalue())
    except PhotoStorageError:
        current_app.logger.warning("No se pudo guardar una foto de perfil.")
        form.photo.errors.append("No se pudo guardar la fotografía. Inténtalo de nuevo.")
        return False
    details.photo_filename = filename
    return True

@people_bp.route("/photos/<int:user_id>")
@admin_only
def photo(user_id):
    details = db.session.query(PersonDetails).filter_by(user_id=user_id).first_or_404()
    if not details.photo_filename:
        abort(404)
    try:
        content = read_photo(details.photo_filename)
    except FileNotFoundError:
        abort(404)
    except PhotoStorageError:
        current_app.logger.warning("No se pudo leer una foto de perfil.")
        abort(503)
    return send_file(BytesIO(content), mimetype="image/jpeg")

def fill_details(details, form):
    for name in DETAIL_FIELDS:
        value = getattr(form, name).data
        setattr(details, name, value.strip() if isinstance(value, str) else value)

def errors_for(form, creating, role, profile, record=None):
    code = form.code.data.strip()
    duplicate = db.session.query(profile).filter(func.lower(profile.code) == code.lower())
    if record:
        duplicate = duplicate.filter(profile.id != record.id)
    if duplicate.first():
        form.code.errors.append("El código o matrícula ya existe.")
    if form.birth_date.data and form.birth_date.data > date.today():
        form.birth_date.errors.append("La fecha no puede estar en el futuro.")
    if creating and not form.existing_user_id.data:
        username = (form.username.data or "").strip()
        if len(username) < 3:
            form.username.errors.append("El usuario requiere al menos 3 caracteres.")
        if not form.password.data or len(form.password.data) < 8:
            form.password.errors.append("La contraseña debe tener al menos 8 caracteres.")
        if username and db.session.query(User).filter(func.lower(User.username) == username.lower()).first():
            form.username.errors.append("El nombre de usuario ya existe.")
        if db.session.query(User).filter(func.lower(User.email) == form.email.data.strip().lower()).first():
            form.email.errors.append("El correo ya existe.")
    elif creating:
        user = db.session.get(User, form.existing_user_id.data)
        if not user or user.role != role or not user.enabled:
            form.existing_user_id.errors.append("Selecciona una cuenta válida.")
        elif db.session.query(profile).filter_by(user_id=user.id).first():
            form.existing_user_id.errors.append("La cuenta ya tiene ficha.")
    else:
        existing_email = db.session.query(User).filter(
            func.lower(User.email) == form.email.data.strip().lower(), User.id != record.user_id).first()
        if existing_email:
            form.email.errors.append("El correo ya existe.")
        if form.password.data:
            form.password.errors.append("Para cambiar la contraseña utiliza Administración de usuarios.")
    return any(field.errors for field in form)

@people_bp.route("/<kind>", methods=["GET"])
@admin_only
def list_people(kind):
    profile, role, heading = profile_model(kind)
    link = Enrollment if kind == "students" else TeachingAssignment
    person_key = link.student_id if kind == "students" else link.teacher_id

    query = db.session.query(profile).join(User, profile.user_id == User.id)
    search = request.args.get("q", "").strip()[:100]
    status = request.args.get("status", "")
    assignment = request.args.get("assignment", "")
    grade_id = request.args.get("grade", type=int)
    section_id = request.args.get("section", type=int)
    year_id = request.args.get("year", type=int)
    course_id = request.args.get("course", type=int) if kind == "teachers" else None

    if search:
        pattern = f"%{search}%"
        query = query.filter(or_(User.full_name.ilike(pattern), User.username.ilike(pattern),
                                 profile.code.ilike(pattern), User.email.ilike(pattern)))
    if status in ("active", "inactive"):
        query = query.filter(User.enabled.is_(status == "active"))

    # EXISTS avoids duplicated profiles when one person has several assignments.
    linked = db.session.query(link.id).filter(person_key == profile.id)
    if grade_id or section_id or year_id:
        linked = linked.join(Section, link.section_id == Section.id)
        if grade_id:
            linked = linked.filter(Section.grade_id == grade_id)
        if section_id:
            linked = linked.filter(Section.id == section_id)
        if year_id:
            linked = linked.filter(Section.year_id == year_id)
    if course_id:
        linked = linked.filter(TeachingAssignment.course_id == course_id)
    if grade_id or section_id or year_id or course_id:
        query = query.filter(linked.exists())
    elif assignment == "assigned":
        query = query.filter(linked.exists())
    elif assignment == "unassigned":
        query = query.filter(~linked.exists())

    total = db.session.query(func.count(profile.id)).scalar() or 0
    assigned = db.session.query(func.count(func.distinct(person_key))).scalar() or 0
    filtered_total = query.count()
    page = max(1, request.args.get("page", 1, type=int) or 1)
    per_page = 25
    rows = query.order_by(User.full_name.asc(), profile.id.asc()).offset((page - 1) * per_page).limit(per_page).all()
    ids = [r.id for r in rows]
    user_ids = [r.user_id for r in rows]
    details = {d.user_id: d for d in db.session.query(PersonDetails).filter(PersonDetails.user_id.in_(user_ids)).all()} if user_ids else {}
    assignments = {i: [] for i in ids}
    if ids:
        matches = (db.session.query(link).filter(person_key.in_(ids)).all())
        for item in matches:
            if kind == "students":
                label = item.section.display_name
            else:
                label = f"{item.course.name} · {item.section.display_name}"
            assignments[getattr(item, "student_id" if kind == "students" else "teacher_id")].append(label)

    return render_template("people/list.html", kind=kind, heading=heading, rows=rows,
        total=total, assigned=assigned, filtered_total=filtered_total,
        page=page, per_page=per_page, details=details, assignments=assignments,
        grades=Grade.query.order_by(Grade.name).all(),
        sections=Section.query.order_by(Section.name).all(),
        years=SchoolYear.query.order_by(SchoolYear.name.desc()).all(),
        courses=Course.query.order_by(Course.name).all() if kind == "teachers" else [],
        filters={"q": search, "status": status, "assignment": assignment,
                 "grade": grade_id, "section": section_id, "year": year_id, "course": course_id})

@people_bp.route("/<kind>/new", methods=["GET", "POST"])
@admin_only
def new_person(kind):
    profile, role, heading = profile_model(kind)
    form = PersonForm()
    choices_for(form, role)
    if form.validate_on_submit():
        if not errors_for(form, True, role, profile):
            try:
                if form.existing_user_id.data:
                    user = db.session.get(User, form.existing_user_id.data)
                    user.full_name = form.full_name.data.strip()
                    # Correo de cuenta existente se conserva para evitar cambios involuntarios.
                else:
                    user = User(
                        username=form.username.data.strip(),
                        full_name=form.full_name.data.strip(),
                        email=form.email.data.strip().lower(),
                        role=role, enabled=True,
                        password_hash=generate_password_hash(form.password.data, method="scrypt"))
                    db.session.add(user)
                    db.session.flush()
                db.session.add(profile(user_id=user.id, code=form.code.data.strip()))
                details = PersonDetails(user_id=user.id)
                fill_details(details, form)
                if not save_photo(details, form):
                    db.session.rollback()
                    return render_template("people/form.html", kind=kind, heading="Registrar " + heading, form=form, creating=True)
                db.session.add(details)
                db.session.commit()
                flash("Ficha y cuenta guardadas correctamente.", "success")
                return redirect(url_for("people.list_people", kind=kind))
            except IntegrityError:
                db.session.rollback()
                flash("Registro duplicado o inválido. Comprueba el usuario, correo y código.", "danger")
    return render_template("people/form.html", kind=kind, heading="Registrar " + heading, form=form, creating=True)

@people_bp.route("/<kind>/<int:record_id>/edit", methods=["GET", "POST"])
@admin_only
def edit_person(kind, record_id):
    profile, role, heading = profile_model(kind)
    record = db.get_or_404(profile, record_id)
    details = db.session.query(PersonDetails).filter_by(user_id=record.user_id).first()
    form = PersonForm()
    choices_for(form, role)
    # En edicion, el selector de cuenta existente no se muestra ni se envia.
    # WTForms SelectField rechazaria una eleccion ausente aun cuando sea irrelevante.
    form.existing_user_id.validate_choice = False
    # Mostrar siempre el usuario asociado, tambien despues de un POST invalido.
    form.username.data = record.user.username
    if request.method == "GET":
        form.full_name.data = record.user.full_name
        form.email.data = record.user.email
        form.username.data = record.user.username
        form.code.data = record.code
        if details:
            for field in DETAIL_FIELDS:
                getattr(form, field).data = getattr(details, field)
    if form.validate_on_submit():
        if not errors_for(form, False, role, profile, record):
            record.code = form.code.data.strip()
            record.user.full_name = form.full_name.data.strip()
            record.user.email = form.email.data.strip().lower()
            if not details:
                details = PersonDetails(user_id=record.user_id)
                db.session.add(details)
            fill_details(details, form)
            if not save_photo(details, form):
                db.session.rollback()
                return render_template("people/form.html", form=form, heading=("Consultar " if current_user.role in READ_ONLY_ROLES else "Editar ") + heading, kind=kind, creating=False, record=record)
            try:
                db.session.commit()
                flash("Ficha actualizada.", "success")
                return redirect(url_for("people.list_people", kind=kind))
            except IntegrityError:
                db.session.rollback()
                flash("No se pudo actualizar: datos duplicados.", "danger")
    return render_template("people/form.html", form=form, heading=("Consultar " if current_user.role in READ_ONLY_ROLES else "Editar ") + heading, kind=kind, creating=False, record=record)
